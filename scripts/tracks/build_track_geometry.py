"""
Build a track map (SVG) and corner definitions from real car positions.

The outline is the fastest qualifying lap's OpenF1 ``location`` trace, so it is
the line the cars actually drove. Corner numbers and positions come from the
official circuit data MultiViewer serves (the same source FastF1's
``get_circuit_info`` uses). Each corner's lap distance is found by projecting
its position onto that lap, with distance integrated from ``car_data`` speed the
way the pipeline does it, so ``expectedDistanceRange`` lines up with the
``apexDistance`` values in session corner data.

Usage:
    python -m scripts.tracks.build_track_geometry --year 2026 --match madrid \
        --track-id madrid --name "Spanish Grand Prix (Madring)" --svg madrid.svg

Writes public/Tracks/<svg>, updates public/data/tracks.json and saves the raw
inputs to reports/track-geometry/<track-id>.json for review.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
OPENF1 = "https://api.openf1.org/v1"
MULTIVIEWER = "https://api.multiviewer.app/api/v1/circuits/{key}/{year}"

SVG_LONG_SIDE = 700
SVG_PAD = 20
RANGE_HALF_WIDTH_M = 30.0


def get_json(url: str, params: dict | None = None) -> object:
    if params:
        url += "?" + urllib.parse.urlencode(params, safe="<>=")
    for attempt in range(6):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "f1-corner-analysis"})
            with urllib.request.urlopen(req, timeout=120) as resp:
                return json.loads(resp.read())
        except urllib.error.HTTPError as exc:
            if exc.code in (429, 500, 502, 503, 504):
                time.sleep(5 * (attempt + 1))
                continue
            raise RuntimeError(f"{url}: HTTP {exc.code}") from exc
        except (urllib.error.URLError, TimeoutError):
            time.sleep(5 * (attempt + 1))
    raise RuntimeError(f"{url}: gave up")


def ts(text: str) -> float:
    from datetime import datetime

    return datetime.fromisoformat(text.replace("Z", "+00:00")).timestamp()


def find_session(year: int, match: str, session_name: str) -> dict:
    sessions = get_json(f"{OPENF1}/sessions", {"year": year, "session_name": session_name})
    needles = [m.strip().lower() for m in match.split(",") if m.strip()]
    hits = [
        s for s in sessions
        if any(n in str(s.get(k, "")).lower() for n in needles for k in ("location", "circuit_short_name", "country_name"))
    ]
    if not hits:
        names = sorted({f"{s.get('location')} / {s.get('circuit_short_name')}" for s in sessions})
        raise SystemExit(f"No {session_name} session matching '{match}' in {year}. Have: {names}")
    return hits[-1]


def fastest_lap(session_key: int) -> dict:
    laps = get_json(f"{OPENF1}/laps", {"session_key": session_key})
    clean = [lap for lap in laps if lap.get("lap_duration") and lap.get("date_start") and not lap.get("is_pit_out_lap")]
    return min(clean, key=lambda lap: lap["lap_duration"])


def lap_samples(session_key: int, driver: int, start: float, end: float, kind: str) -> list[dict]:
    from datetime import datetime, timezone

    def iso(t: float) -> str:
        return datetime.fromtimestamp(t, tz=timezone.utc).isoformat().replace("+00:00", "")

    rows = get_json(
        f"{OPENF1}/{kind}",
        {"session_key": session_key, "driver_number": driver, "date>": iso(start - 2), "date<": iso(end + 2)},
    )
    return sorted(rows, key=lambda r: r["date"])


def cumulative_distance(car: list[dict], start: float) -> tuple[np.ndarray, np.ndarray]:
    t = np.array([ts(r["date"]) for r in car]) - start
    v = np.array([float(r["speed"]) for r in car]) / 3.6
    dt = np.diff(t, prepend=t[0])
    return t, np.cumsum(v * dt) - np.sum((v * dt)[t < 0])


def project(px: float, py: float, xs: np.ndarray, ys: np.ndarray, ds: np.ndarray) -> tuple[float, int]:
    """Lap distance of the point on the driven line closest to (px, py)."""
    best = (math.inf, 0.0, 0)
    for i in range(len(xs) - 1):
        ax, ay, bx, by = xs[i], ys[i], xs[i + 1], ys[i + 1]
        dx, dy = bx - ax, by - ay
        seg = dx * dx + dy * dy
        u = 0.0 if seg == 0 else max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / seg))
        qx, qy = ax + u * dx, ay + u * dy
        dist2 = (px - qx) ** 2 + (py - qy) ** 2
        if dist2 < best[0]:
            best = (dist2, ds[i] + u * (ds[i + 1] - ds[i]), i)
    return best[1], best[2]


def rotate(x: np.ndarray, y: np.ndarray, degrees: float) -> tuple[np.ndarray, np.ndarray]:
    a = math.radians(degrees)
    return x * math.cos(a) - y * math.sin(a), x * math.sin(a) + y * math.cos(a)


def derive_corners(xs: np.ndarray, ys: np.ndarray, ds: np.ndarray, count: int) -> list[dict]:
    """Placeholder, replaced below."""
    raise NotImplementedError


def corner_type(min_speed: float) -> str:
    if min_speed < 130:
        return "slow"
    if min_speed < 210:
        return "medium"
    return "fast"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--year", type=int, required=True)
    ap.add_argument("--match", required=True, help="text in the OpenF1 location/circuit/country name, e.g. madrid")
    ap.add_argument("--track-id", required=True, help="key in tracks.json")
    ap.add_argument("--name", required=True, help="display name in tracks.json")
    ap.add_argument("--svg", required=True, help="file name in public/Tracks")
    ap.add_argument("--session", default="Qualifying")
    ap.add_argument("--rotation", type=float, default=None, help="override map rotation in degrees")
    ap.add_argument("--expected-corners", type=int, default=None,
                    help="official turn count; used when no official corner data exists and corners are derived from the line")
    ap.add_argument("--from-report", action="store_true", help="reuse the saved raw inputs instead of fetching")
    args = ap.parse_args()

    raw_path = ROOT / "reports" / "track-geometry" / f"{args.track_id}.raw.json"
    if args.from_report:
        raw = json.loads(raw_path.read_text())
    else:
        raw = fetch_raw(args)
        raw_path.parent.mkdir(parents=True, exist_ok=True)
        raw_path.write_text(json.dumps(raw))
    return build(args, raw)


def fetch_raw(args: argparse.Namespace) -> dict:
    session = find_session(args.year, args.match, args.session)
    key = session["session_key"]
    print(f"Session {key}: {session.get('location')} {session.get('session_name')} circuit_key={session.get('circuit_key')}")

    lap = fastest_lap(key)
    start = ts(lap["date_start"])
    end = start + float(lap["lap_duration"])
    driver = int(lap["driver_number"])
    print(f"Fastest lap: car {driver} lap {lap['lap_number']} {lap['lap_duration']:.3f}s")

    car = lap_samples(key, driver, start, end, "car_data")
    loc = lap_samples(key, driver, start, end, "location")
    try:
        circuit = get_json(MULTIVIEWER.format(key=session["circuit_key"], year=args.year))
    except RuntimeError as exc:
        print(f"No official corner data ({exc}); corners will be derived from the driven line")
        circuit = None
    return {"session": session, "lap": lap, "car": car, "location": loc, "circuit": circuit}


def build(args: argparse.Namespace, raw: dict) -> int:
    session, lap, car, loc, circuit = raw["session"], raw["lap"], raw["car"], raw["location"], raw["circuit"]
    start = ts(lap["date_start"])
    end = start + float(lap["lap_duration"])
    car_t, car_d = cumulative_distance(car, start)
    car_v = np.array([float(r["speed"]) for r in car])

    loc = [r for r in loc if start <= ts(r["date"]) <= end and not (r["x"] == 0 and r["y"] == 0)]
    loc_t = np.array([ts(r["date"]) for r in loc]) - start
    xs = np.array([float(r["x"]) for r in loc])
    ys = np.array([float(r["y"]) for r in loc])
    ds = np.interp(loc_t, car_t, car_d)
    lap_length = float(np.interp(end - start, car_t, car_d))
    print(f"{len(loc)} position samples, {len(car)} car samples, lap length {lap_length:.0f} m")

    if circuit:
        rotation = float(args.rotation if args.rotation is not None else circuit.get("rotation", 0.0))
        raw_corners = sorted(circuit["corners"], key=lambda c: (c["number"], c.get("letter") or ""))
        source = "multiviewer"
    else:
        if not args.expected_corners:
            raise SystemExit("No official corner data: pass --expected-corners with the official turn count")
        rotation = float(args.rotation or 0.0)
        raw_corners = derive_corners(xs, ys, ds, args.expected_corners)
        source = "derived"
    print(f"{source}: {len(raw_corners)} corners, rotation {rotation}")

    # Map coordinates: rotate like the official map, flip y for SVG, scale so
    # the long side is SVG_LONG_SIDE.
    rx, ry = rotate(xs, ys, rotation)
    ry = -ry
    min_x, max_x, min_y, max_y = rx.min(), rx.max(), ry.min(), ry.max()
    scale = (SVG_LONG_SIDE - 2 * SVG_PAD) / max(max_x - min_x, max_y - min_y)
    width = round((max_x - min_x) * scale + 2 * SVG_PAD)
    height = round((max_y - min_y) * scale + 2 * SVG_PAD)

    def to_svg(x: np.ndarray, y: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        x2, y2 = rotate(np.asarray(x, float), np.asarray(y, float), rotation)
        return (x2 - min_x) * scale + SVG_PAD, (-y2 - min_y) * scale + SVG_PAD

    sx, sy = to_svg(xs, ys)
    path_d = "M " + " L ".join(f"{a:.1f},{b:.1f}" for a, b in zip(sx, sy)) + " Z"
    svg = (
        f'<svg id="minimap-svg" width="100%" height="100%" viewBox="0 0 {width} {height}" xmlns="http://www.w3.org/2000/svg">'
        f'<path d="{path_d}" stroke="#FBBF24" stroke-width="2" fill="none" '
        f'stroke-linejoin="round" vector-effect="non-scaling-stroke"/>\n'
        f'    <g id="moving-circle-group">\n'
        f'        <circle cx="{sx[0]:.1f}" cy="{sy[0]:.1f}" r="20" fill="#000000" vector-effect="non-scaling-stroke"/>\n'
        f'        <circle cx="{sx[0]:.1f}" cy="{sy[0]:.1f}" r="7" fill="#FFFFFF" vector-effect="non-scaling-stroke"/>\n'
        f"    </g></svg>\n"
    )
    svg_path = ROOT / "public" / "Tracks" / args.svg
    svg_path.write_text(svg)

    corners = []
    for i, c in enumerate(raw_corners, start=1):
        px, py = float(c["trackPosition"]["x"]), float(c["trackPosition"]["y"])
        dist, _ = project(px, py, xs, ys, ds)
        window = (car_d >= dist - 60) & (car_d <= dist + 60)
        min_speed = float(car_v[window].min()) if window.any() else float("nan")
        cx, cy = to_svg(np.array([px]), np.array([py]))
        corners.append({
            "number": i,
            "label": f"{c['number']}{c.get('letter') or ''}",
            "type": corner_type(min_speed),
            "expectedDistanceRange": {
                "min": round(max(0.0, dist - RANGE_HALF_WIDTH_M), 1),
                "max": round(dist + RANGE_HALF_WIDTH_M, 1),
            },
            "x": round(float(cx[0]), 1),
            "y": round(float(cy[0]), 1),
        })
        print(f"  T{corners[-1]['label']:>4}  {dist:7.0f} m  min {min_speed:5.0f} km/h  {corners[-1]['type']}")
    # Official numbers are kept as labels; "number" stays 1..n so it matches the
    # pipeline's matching and the app's lookups. Drop labels that equal the number.
    for c in corners:
        if c["label"] == str(c["number"]):
            del c["label"]

    tracks_path = ROOT / "public" / "data" / "tracks.json"
    tracks = json.loads(tracks_path.read_text())
    tracks["tracks"][args.track_id] = {
        "id": args.track_id,
        "name": args.name,
        "svgFile": args.svg,
        "lengthMeters": round(lap_length),
        "corners": corners,
    }
    tracks_path.write_text(json.dumps(tracks, indent=2, ensure_ascii=False) + "\n")

    print(f"Wrote {svg_path.relative_to(ROOT)} ({width}x{height}) and tracks.json[{args.track_id}] (corners: {source})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
