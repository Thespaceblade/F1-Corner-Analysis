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

    python -m scripts.tracks.build_track_geometry --all   # every track in track_sources.json

Writes public/Tracks/<svg>, updates public/data/tracks.json and saves the raw
inputs to reports/track-geometry/<track-id>.raw.json for review.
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
SECTOR_COLOURS = ("#EF4444", "#3B82F6", "#FBBF24")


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


def timing_lines(lap: dict, car_t: np.ndarray, car_d: np.ndarray) -> list[float] | None:
    """Lap distance of the start, the two sector lines and the finish, or None
    without sector times. The pipeline pins every lap to these."""
    s1, s2 = lap.get("duration_sector_1"), lap.get("duration_sector_2")
    if not s1 or not s2:
        return None
    return [round(float(np.interp(t, car_t, car_d)), 1) for t in (0.0, s1, s1 + s2, float(lap["lap_duration"]))]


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


SPECS = Path(__file__).with_name("corner_specs.json")


def heading_change(xs: np.ndarray, ys: np.ndarray, ds: np.ndarray, step: float = 2.0, half_window: float = 15.0):
    """Resample the line every `step` m and return (distance, x, y, heading change over +-half_window m)."""
    seg = np.hypot(np.diff(xs), np.diff(ys))
    geo = np.concatenate([[0.0], np.cumsum(seg)])
    s = np.arange(0.0, geo[-1], step * geo[-1] / max(ds[-1], 1.0))
    X, Y, D = np.interp(s, geo, xs), np.interp(s, geo, ys), np.interp(s, geo, ds)
    theta = np.unwrap(np.arctan2(np.gradient(Y), np.gradient(X)))
    w = int(half_window / step)
    idx = np.arange(len(s))
    k = theta[np.minimum(idx + w, len(s) - 1)] - theta[np.maximum(idx - w, 0)]
    return D, X, Y, k


def corners_from_spec(track_id: str, xs: np.ndarray, ys: np.ndarray, ds: np.ndarray) -> list[dict]:
    """
    Corners read off the circuit's official map. Each spec entry gives the
    official number and roughly where on the lap it is; unless snap is false
    the position moves to the sharpest point of the driven line, turning the
    same way, within 25 m.
    """
    specs = json.loads(SPECS.read_text()).get(track_id)
    if not specs:
        raise SystemExit(f"No official corner data and no entry for {track_id} in {SPECS.name}")
    D, X, Y, k = heading_change(xs, ys, ds)
    out = []
    for spec in specs["corners"]:
        at = float(spec["at"])
        i = int(np.argmin(np.abs(D - at)))
        if spec.get("snap", True):
            window = np.where(np.abs(D - at) <= 25)[0]
            sign = np.sign(k[i]) or 1.0
            turn = k[window] * sign
            # middle of the sharpest stretch, so a plateau doesn't pull it to one end
            i = int(round(window[turn >= 0.97 * turn.max()].mean()))
        out.append({"number": spec["number"], "distance": float(D[i]), "trackPosition": {"x": float(X[i]), "y": float(Y[i])}})
    return out


def corner_type(min_speed: float) -> str:
    if min_speed < 130:
        return "slow"
    if min_speed < 210:
        return "medium"
    return "fast"


SOURCES = Path(__file__).with_name("track_sources.json")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--year", type=int, help="season of the reference session (default: track_sources.json)")
    ap.add_argument("--match", help="text in the OpenF1 location/circuit/country name, e.g. madrid")
    ap.add_argument("--track-id", help="key in tracks.json")
    ap.add_argument("--all", action="store_true", help="rebuild every track listed in track_sources.json")
    ap.add_argument("--name", help="display name in tracks.json (default: the current one)")
    ap.add_argument("--svg", help="file name in public/Tracks (default: the current one)")
    ap.add_argument("--session", default="Qualifying")
    ap.add_argument("--rotation", type=float, default=None, help="override map rotation in degrees")
    ap.add_argument("--from-report", action="store_true", help="reuse the saved raw inputs instead of fetching")
    args = ap.parse_args()

    if not args.all and not args.track_id:
        ap.error("give --track-id or --all")
    sources = {k: v for k, v in json.loads(SOURCES.read_text()).items() if not k.startswith("_")}
    track_ids = list(sources) if args.all else [args.track_id]
    failed = []
    for track_id in track_ids:
        try:
            build_one(args, track_id, sources.get(track_id, {}))
        except (RuntimeError, SystemExit, KeyError, ValueError) as exc:
            if not args.all:
                raise
            print(f"!! {track_id}: {exc}")
            failed.append(track_id)
    if failed:
        print(f"Failed: {', '.join(failed)}")
    return 1 if failed else 0


def build_one(args: argparse.Namespace, track_id: str, source: dict) -> None:
    current = json.loads((ROOT / "public" / "data" / "tracks.json").read_text())["tracks"].get(track_id, {})
    one = argparse.Namespace(**vars(args))
    one.track_id = track_id
    one.year = args.year if (args.year and not args.all) else source.get("year")
    one.match = args.match if (args.match and not args.all) else source.get("match")
    one.name = args.name if (args.name and not args.all) else current.get("name") or track_id
    one.svg = args.svg if (args.svg and not args.all) else current.get("svgFile") or f"{track_id}.svg"
    if one.rotation is None or args.all:
        one.rotation = source.get("rotation")
    print(f"\n=== {track_id} ({one.year}, '{one.match}') ===")
    raw_path = ROOT / "reports" / "track-geometry" / f"{track_id}.raw.json"
    if args.from_report:
        raw = json.loads(raw_path.read_text())
    else:
        if not one.year or not one.match:
            raise SystemExit(f"{track_id}: no year/match given and none in {SOURCES.name}")
        raw = fetch_raw(one)
        raw_path.parent.mkdir(parents=True, exist_ok=True)
        raw_path.write_text(json.dumps(raw))
    build(one, raw)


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
        print(f"No official corner data ({exc}); using corner_specs.json")
        circuit = None
    return {"session": session, "lap": lap, "car": car, "location": loc, "circuit": circuit}


def build(args: argparse.Namespace, raw: dict) -> int:
    lap, car, loc, circuit = raw["lap"], raw["car"], raw["location"], raw["circuit"]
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
        spec_rotation = json.loads(SPECS.read_text()).get(args.track_id, {}).get("rotation", 0.0)
        rotation = float(args.rotation if args.rotation is not None else spec_rotation)
        raw_corners = corners_from_spec(args.track_id, xs, ys, ds)
        source = "official map (corner_specs.json)"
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
    # Same layout as the other maps: per sector, a grey asphalt path (the 3D
    # stage reads stroke #374151) under a thin sector-coloured line.
    s1, s2 = lap.get("duration_sector_1"), lap.get("duration_sector_2")
    cuts = [0, len(sx)]
    if s1 and s2:
        cuts = [0, int(np.searchsorted(loc_t, s1)), int(np.searchsorted(loc_t, s1 + s2)), len(sx)]
    pts = [f"{a:.1f},{b:.1f}" for a, b in zip(sx, sy)] + [f"{sx[0]:.1f},{sy[0]:.1f}"]
    layers = []
    for n, (lo, hi) in enumerate(zip(cuts[:-1], cuts[1:])):
        seg = pts[lo:hi + 1]  # overlap one point so sectors join
        if n == len(cuts) - 2:
            seg = pts[lo:]
        d = "M " + " L ".join(seg)
        colour = SECTOR_COLOURS[n] if len(cuts) == 4 else SECTOR_COLOURS[2]
        layers.append(f'<path d="{d}" stroke="#374151" stroke-width="8" fill="none" stroke-linejoin="round" vector-effect="non-scaling-stroke"/>')
        layers.append(f'<path d="{d}" stroke="{colour}" stroke-width="2" fill="none" stroke-linejoin="round" vector-effect="non-scaling-stroke"/>')
    svg = (
        f'<svg id="minimap-svg" width="100%" height="100%" viewBox="0 0 {width} {height}" xmlns="http://www.w3.org/2000/svg">'
        + "".join(layers)
        + "\n    <g id=\"moving-circle-group\">\n"
        f'        <circle cx="{sx[0]:.1f}" cy="{sy[0]:.1f}" r="20" fill="#000000" vector-effect="non-scaling-stroke"/>\n'
        f'        <circle cx="{sx[0]:.1f}" cy="{sy[0]:.1f}" r="7" fill="#FFFFFF" vector-effect="non-scaling-stroke"/>\n'
        "    </g></svg>\n"
    )
    svg_path = ROOT / "public" / "Tracks" / args.svg
    svg_path.write_text(svg)

    corners = []
    for i, c in enumerate(raw_corners, start=1):
        px, py = float(c["trackPosition"]["x"]), float(c["trackPosition"]["y"])
        dist = c["distance"] if "distance" in c else project(px, py, xs, ys, ds)[0]
        window = (car_d >= dist - 40) & (car_d <= dist + 30)
        min_speed = float(car_v[window].min()) if window.any() else float("nan")
        # Session corner data marks a corner where speed bottoms out, which for
        # slow corners is often a little before the geometric apex: cover both.
        slowest = float(car_d[window][np.argmin(car_v[window])]) if window.any() else dist
        cx, cy = to_svg(np.array([px]), np.array([py]))
        corners.append({
            "number": i,
            "label": f"{c['number']}{c.get('letter') or ''}",
            "type": corner_type(min_speed),
            "expectedDistanceRange": {
                "min": round(max(0.0, min(dist, slowest) - RANGE_HALF_WIDTH_M), 1),
                "max": round(max(dist, slowest) + RANGE_HALF_WIDTH_M, 1),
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
        "timingLineMeters": timing_lines(lap, car_t, car_d),
        "corners": corners,
    }
    tracks_path.write_text(json.dumps(tracks, indent=2, ensure_ascii=False) + "\n")

    print(f"Wrote {svg_path.relative_to(ROOT)} ({width}x{height}) and tracks.json[{args.track_id}] (corners: {source})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
