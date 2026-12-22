"""
Fallback session source for when F1's own timing server refuses FastF1.

Builds an object that looks enough like a loaded ``fastf1.core.Session`` for
``build_session_payload`` to work unchanged:

  laps, stints, pit stops, race control and car telemetry  -> OpenF1 (api.openf1.org)
  official classification, points, grid, Q1/Q2/Q3 times    -> Jolpica (api.jolpi.ca)
  event names                                              -> FastF1 event schedule

Telemetry is OpenF1 ``car_data`` (about 3.7 Hz, the same feed FastF1 uses), with
distance integrated from speed the same way FastF1's ``add_distance`` does it.
"""

from __future__ import annotations

import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from .fetch import FetchResult, SessionIdentifier

OPENF1 = "https://api.openf1.org/v1"
JOLPICA = "https://api.jolpi.ca/ergast/f1"

# OpenF1 names per session code. Older seasons used "Sprint Shootout".
SESSION_NAMES = {
    "R": ("Race",),
    "Q": ("Qualifying",),
    "S": ("Sprint",),
    "SQ": ("Sprint Qualifying", "Sprint Shootout"),
}

# FastF1 TrackStatus codes.
GREEN, YELLOW, SC, RED, VSC = "1", "2", "4", "5", "6"

_last_call: dict[str, float] = {}


class OpenF1Error(RuntimeError):
    pass


def _get_json(base: str, path: str, params: dict | None, cache_dir: Path, min_gap: float) -> Any:
    query = urllib.parse.urlencode(params or {})
    url = f"{base}/{path}" + (f"?{query}" if query else "")
    key = re.sub(r"[^A-Za-z0-9_.=-]+", "_", f"{path}_{query}")[:200] + ".json"
    cache_file = cache_dir / ("openf1" if base == OPENF1 else "jolpica") / key
    if cache_file.exists():
        return json.loads(cache_file.read_text())

    last_error: Exception | None = None
    for attempt in range(8):
        wait = min_gap - (time.time() - _last_call.get(base, 0.0))
        if wait > 0:
            time.sleep(wait)
        _last_call[base] = time.time()
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "f1-corner-analysis"})
            with urllib.request.urlopen(req, timeout=120) as resp:
                data = json.loads(resp.read())
            cache_file.parent.mkdir(parents=True, exist_ok=True)
            cache_file.write_text(json.dumps(data))
            return data
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                return []
            if exc.code in (429, 500, 502, 503, 504):
                time.sleep(min(120, 10 * (attempt + 1)))
                continue
            raise OpenF1Error(f"{url}: HTTP {exc.code}") from exc
        except (urllib.error.URLError, TimeoutError) as exc:
            last_error = exc
            time.sleep(5 * (attempt + 1))
    raise OpenF1Error(f"{url}: gave up after retries ({last_error})")


def openf1(path: str, cache_dir: Path, **params: Any) -> list[dict]:
    # Free tier allows a few requests per second; stay well under it.
    data = _get_json(OPENF1, path, params, cache_dir, min_gap=0.6)
    if isinstance(data, dict):  # error payloads come back as objects
        raise OpenF1Error(f"OpenF1 {path}: {data.get('detail') or data}")
    return data


def jolpica(path: str, cache_dir: Path) -> dict:
    return _get_json(JOLPICA, path, {"limit": 100}, cache_dir, min_gap=0.3)["MRData"]


def _dt(text: str | None) -> pd.Timestamp | None:
    if not text:
        return None
    try:
        return pd.Timestamp(text).tz_convert("UTC") if pd.Timestamp(text).tzinfo else pd.Timestamp(text).tz_localize("UTC")
    except Exception:
        return None


def _td(seconds: Any) -> pd.Timedelta:
    try:
        if seconds is None or (isinstance(seconds, float) and np.isnan(seconds)):
            return pd.NaT
        return pd.Timedelta(seconds=float(seconds))
    except (TypeError, ValueError):
        return pd.NaT


def _laptime(text: str | None) -> pd.Timedelta:
    """'1:29.708' or '89.708' -> Timedelta."""
    if not text:
        return pd.NaT
    text = text.strip().lstrip("+")
    parts = text.split(":")
    try:
        seconds = 0.0
        for part in parts:
            seconds = seconds * 60 + float(part)
        return pd.Timedelta(seconds=seconds)
    except ValueError:
        return pd.NaT


def _quali_times(result: dict) -> dict[str, pd.Timedelta]:
    """Q1/Q2/Q3 from an OpenF1 session_result row, whose duration is a list in qualifying."""
    duration = result.get("duration")
    parts = duration if isinstance(duration, list) else [duration]
    return {q: _td(parts[i] if i < len(parts) else None) for i, q in enumerate(("Q1", "Q2", "Q3"))}


# --------------------------------------------------------------- telemetry shim


class TelemetryFrame(pd.DataFrame):
    @property
    def _constructor(self):
        return TelemetryFrame

    def add_distance(self) -> "TelemetryFrame":
        out = self.copy()
        if out.empty:
            out["Distance"] = []
            return out
        t = out["Time"].dt.total_seconds().to_numpy()
        v = out["Speed"].to_numpy(dtype=float) / 3.6
        # Time is measured from the lap start, and the first sample can come a
        # second after it (car_data is ~4 Hz with gaps). Count that stretch at
        # the first sample's speed, so distance 0 is the timing line and not the
        # first sample, as in the reference lap behind tracks.json.
        dt = np.diff(t, prepend=min(0.0, t[0]))
        out["Distance"] = np.cumsum(v * dt)
        return out


_ACTIVE: "OpenF1Session | None" = None


class OpenF1Lap(pd.Series):
    @property
    def _constructor(self):
        return OpenF1Lap

    @property
    def _constructor_expanddim(self):
        return OpenF1Laps

    def get_car_data(self) -> TelemetryFrame:
        if _ACTIVE is None:
            raise OpenF1Error("no active OpenF1 session")
        return _ACTIVE.car_data_for_lap(self)


class OpenF1Laps(pd.DataFrame):
    @property
    def _constructor(self):
        return OpenF1Laps

    @property
    def _constructor_sliced(self):
        return OpenF1Lap


class _Event(dict):
    def __getattr__(self, name: str) -> Any:
        return self.get(name)


# ------------------------------------------------------------------ the session


class OpenF1Session:
    def __init__(self, year: int, round_number: int, code: str, cache_dir: Path) -> None:
        self.year = year
        self.round_number = round_number
        self.session_type = code
        self.cache_dir = cache_dir
        self.session_status = None
        self._car_data: dict[int, pd.DataFrame] = {}

    # Loading -----------------------------------------------------------------

    def load(self) -> "OpenF1Session":
        self._load_event()
        self._find_session()
        self._load_drivers()
        self._load_results()
        self._load_laps()
        return self

    def _load_event(self) -> None:
        name = official = country = location = None
        try:
            import fastf1  # type: ignore

            ev = fastf1.get_event(self.year, self.round_number)
            name, official = ev["EventName"], ev["OfficialEventName"]
            country, location = ev["Country"], ev["Location"]
        except Exception:
            races = jolpica(f"{self.year}/{self.round_number}/races.json", self.cache_dir)["RaceTable"]["Races"]
            if races:
                name = races[0]["raceName"]
                country = races[0]["Circuit"]["Location"]["country"]
                location = races[0]["Circuit"]["Location"]["locality"]
        self.event = _Event(EventName=name, OfficialEventName=official, EventCountry=country, Location=location, Country=country)

    def _find_session(self) -> None:
        races = jolpica(f"{self.year}/{self.round_number}/races.json", self.cache_dir)["RaceTable"]["Races"]
        if not races:
            raise OpenF1Error(f"Jolpica has no round {self.round_number} for {self.year}")
        race_date = pd.Timestamp(races[0]["date"]).date()

        sessions = openf1("sessions", self.cache_dir, year=self.year)
        wanted = SESSION_NAMES[self.session_type]
        meeting_key = None
        for s in sessions:
            if s.get("session_name") == "Race" and _dt(s["date_start"]).date() in (race_date - pd.Timedelta(days=1), race_date, race_date + pd.Timedelta(days=1)):
                meeting_key = s["meeting_key"]
        if meeting_key is None:
            raise OpenF1Error(f"OpenF1 has no race on {race_date} for {self.year} round {self.round_number}")
        matches = [s for s in sessions if s["meeting_key"] == meeting_key and s.get("session_name") in wanted]
        if not matches:
            raise OpenF1Error(f"OpenF1 has no {wanted[0]} session for meeting {meeting_key}")
        self.info = matches[0]
        self.session_key = self.info["session_key"]
        self.t0 = _dt(self.info["date_start"])

    def _load_drivers(self) -> None:
        rows = openf1("drivers", self.cache_dir, session_key=self.session_key)
        self.drivers: dict[int, dict] = {}
        for r in rows:
            num = int(r["driver_number"])
            self.drivers[num] = {"code": r.get("name_acronym"), "team": r.get("team_name")}

    def _load_results(self) -> None:
        code = self.session_type
        rows: list[dict] = []
        if code in ("R", "S"):
            path = "results" if code == "R" else "sprint"
            key = "Results" if code == "R" else "SprintResults"
            races = jolpica(f"{self.year}/{self.round_number}/{path}.json", self.cache_dir)["RaceTable"]["Races"]
            for r in races[0].get(key, []) if races else []:
                num = int(r["number"])
                time_info = r.get("Time") or {}
                if r["position"] == "1" and time_info.get("millis"):
                    race_time = pd.Timedelta(milliseconds=int(time_info["millis"]))
                else:
                    race_time = _laptime(time_info.get("time"))
                rows.append({
                    "DriverNumber": str(num),
                    "Abbreviation": r["Driver"].get("code") or self.drivers.get(num, {}).get("code"),
                    "TeamName": self.drivers.get(num, {}).get("team") or r["Constructor"]["name"],
                    "Position": float(r["position"]),
                    "ClassifiedPosition": r.get("positionText"),
                    "GridPosition": float(r.get("grid") or 0),
                    "Status": r.get("status"),
                    "Points": float(r.get("points") or 0),
                    "Time": race_time,
                    "Laps": float(r.get("laps") or 0),
                })
        elif code == "Q":
            races = jolpica(f"{self.year}/{self.round_number}/qualifying.json", self.cache_dir)["RaceTable"]["Races"]
            for r in races[0].get("QualifyingResults", []) if races else []:
                num = int(r["number"])
                rows.append({
                    "DriverNumber": str(num),
                    "Abbreviation": r["Driver"].get("code") or self.drivers.get(num, {}).get("code"),
                    "TeamName": self.drivers.get(num, {}).get("team") or r["Constructor"]["name"],
                    "Position": float(r["position"]),
                    "Q1": _laptime(r.get("Q1")),
                    "Q2": _laptime(r.get("Q2")),
                    "Q3": _laptime(r.get("Q3")),
                })
            self._fill_missing_quali_times(rows)
        if not rows:
            # Sprint qualifying (and anything Jolpica lacks) comes from OpenF1.
            for r in openf1("session_result", self.cache_dir, session_key=self.session_key):
                num = int(r["driver_number"])
                status = "Disqualified" if r.get("dsq") else "Did not start" if r.get("dns") else "Retired" if r.get("dnf") else "Finished"
                rows.append({
                    "DriverNumber": str(num),
                    "Abbreviation": self.drivers.get(num, {}).get("code"),
                    "TeamName": self.drivers.get(num, {}).get("team"),
                    "Position": float(r["position"]) if r.get("position") else np.nan,
                    "Status": status,
                    "Points": float(r.get("points") or 0),
                    "Laps": float(r.get("number_of_laps") or 0),
                    **_quali_times(r),
                })
        self.results = pd.DataFrame(rows)

    def _fill_missing_quali_times(self, rows: list[dict]) -> None:
        """Jolpica can list drivers with blank times (every driver at Miami 2025).
        Take those times from OpenF1; Jolpica keeps the positions."""
        untimed = [row for row in rows if all(pd.isna(row[q]) for q in ("Q1", "Q2", "Q3"))]
        if not untimed:
            return
        results = openf1("session_result", self.cache_dir, session_key=self.session_key)
        times = {str(int(r["driver_number"])): _quali_times(r) for r in results}
        for row in untimed:
            row.update(times.get(row["DriverNumber"], {}))

    def _track_status_intervals(self) -> list[tuple[pd.Timestamp, pd.Timestamp, str]]:
        msgs = sorted(openf1("race_control", self.cache_dir, session_key=self.session_key), key=lambda m: m["date"])
        end_of_session = _dt(self.info.get("date_end")) or (self.t0 + pd.Timedelta(hours=4))
        intervals: list[tuple[pd.Timestamp, pd.Timestamp, str]] = []
        open_: dict[str, pd.Timestamp] = {}

        def close(kind: str, when: pd.Timestamp) -> None:
            start = open_.pop(kind, None)
            if start is not None:
                intervals.append((start, when, kind[0] if kind[0] in "2456" else kind))

        for m in msgs:
            when = _dt(m["date"])
            text = (m.get("message") or "").upper()
            flag = (m.get("flag") or "").upper()
            scope = (m.get("scope") or "").upper()
            if "VIRTUAL SAFETY CAR DEPLOYED" in text:
                open_.setdefault(VSC, when)
            elif "VIRTUAL SAFETY CAR ENDING" in text:
                close(VSC, when)
            elif "SAFETY CAR DEPLOYED" in text:
                open_.setdefault(SC, when)
            elif flag == "RED":
                open_.setdefault(RED, when)
            elif flag in ("YELLOW", "DOUBLE YELLOW"):
                open_.setdefault(f"{YELLOW}:{m.get('sector') or scope}", when)
            elif flag == "CLEAR" and scope == "SECTOR":
                close(f"{YELLOW}:{m.get('sector')}", when)
            elif flag in ("GREEN", "CLEAR") and scope == "TRACK":
                for kind in list(open_):
                    close(kind, when)
        for kind in list(open_):
            close(kind, end_of_session)
        return [(a, b, k.split(":")[0]) for a, b, k in intervals]

    def _deleted_laps(self) -> set[tuple[int, int]]:
        deleted: set[tuple[int, int]] = set()
        for m in openf1("race_control", self.cache_dir, session_key=self.session_key):
            text = (m.get("message") or "").upper()
            if "DELETED" not in text or "REINSTATED" in text:
                continue
            car = re.search(r"CAR (\d+)", text)
            lap = re.search(r"LAP (\d+)", text)
            if car and lap:
                deleted.add((int(car.group(1)), int(lap.group(1))))
        return deleted

    def _load_laps(self) -> None:
        laps = openf1("laps", self.cache_dir, session_key=self.session_key)
        if not laps:
            raise OpenF1Error(f"OpenF1 returned no laps for session {self.session_key}")
        stints = openf1("stints", self.cache_dir, session_key=self.session_key)
        pits = openf1("pit", self.cache_dir, session_key=self.session_key)
        statuses = self._track_status_intervals()
        deleted = self._deleted_laps()

        pit_in = {(int(p["driver_number"]), int(p["lap_number"])) for p in pits if p.get("lap_number")}
        stint_by_driver: dict[int, list[dict]] = {}
        for s in stints:
            stint_by_driver.setdefault(int(s["driver_number"]), []).append(s)

        rows = []
        best: dict[int, float] = {}
        for lap in sorted(laps, key=lambda r: (r["driver_number"], r["lap_number"])):
            num = int(lap["driver_number"])
            n = int(lap["lap_number"])
            start = _dt(lap.get("date_start"))
            duration = lap.get("lap_duration")
            end = start + pd.Timedelta(seconds=duration) if (start is not None and duration) else None

            stint = next((s for s in stint_by_driver.get(num, []) if (s.get("lap_start") or 0) <= n <= (s.get("lap_end") or 10_000)), None)
            tyre_life = None
            if stint and stint.get("tyre_age_at_start") is not None:
                tyre_life = stint["tyre_age_at_start"] + n - (stint.get("lap_start") or n)

            codes = ""
            if start is not None and end is not None:
                for a, b, code in statuses:
                    if a < end and b > start and code not in codes:
                        codes += code
            track_status = "".join(sorted(codes)) or GREEN

            is_deleted = (num, n) in deleted
            is_out = bool(lap.get("is_pit_out_lap"))
            is_in = (num, n) in pit_in
            accurate = bool(duration) and start is not None and not is_out and not is_in and track_status == GREEN
            if self.session_type in ("R", "S") and n == 1:
                accurate = False

            personal_best = False
            if duration and not is_deleted and (num not in best or duration < best[num]):
                best[num] = duration
                personal_best = True

            rows.append({
                "Driver": self.drivers.get(num, {}).get("code") or str(num),
                "DriverNumber": str(num),
                "Team": self.drivers.get(num, {}).get("team"),
                "LapNumber": float(n),
                "LapTime": _td(duration),
                "LapStartTime": (start - self.t0) if start is not None else pd.NaT,
                "LapStartDate": start,
                "Time": (end - self.t0) if end is not None else pd.NaT,
                "Stint": float(stint["stint_number"]) if stint else np.nan,
                "Compound": (stint or {}).get("compound"),
                "TyreLife": float(tyre_life) if tyre_life is not None else np.nan,
                "Sector1Time": _td(lap.get("duration_sector_1")),
                "Sector2Time": _td(lap.get("duration_sector_2")),
                "Sector3Time": _td(lap.get("duration_sector_3")),
                "IsPersonalBest": personal_best,
                "TrackStatus": track_status,
                "IsAccurate": accurate,
                "Deleted": is_deleted,
                "PitOutTime": (start - self.t0) if is_out and start is not None else pd.NaT,
                "PitInTime": (end - self.t0) if is_in and end is not None else pd.NaT,
            })
        self.laps = OpenF1Laps(pd.DataFrame(rows))

    # Telemetry -----------------------------------------------------------------

    def _driver_car_data(self, num: int) -> pd.DataFrame:
        if num not in self._car_data:
            rows = openf1("car_data", self.cache_dir, session_key=self.session_key, driver_number=num)
            df = pd.DataFrame(rows)
            if not df.empty:
                df["Date"] = pd.to_datetime(df["date"], utc=True, format="ISO8601")
                df = df.sort_values("Date").reset_index(drop=True)
            self._car_data[num] = df
        return self._car_data[num]

    def car_data_for_lap(self, lap: pd.Series) -> TelemetryFrame:
        df = self._driver_car_data(int(lap["DriverNumber"]))
        start = lap.get("LapStartDate")
        if df.empty or start is None or pd.isna(lap.get("LapTime")):
            return TelemetryFrame()
        end = start + lap["LapTime"]
        piece = df[(df["Date"] >= start) & (df["Date"] <= end)]
        out = TelemetryFrame({
            "Time": piece["Date"] - start,
            "Speed": piece["speed"].astype(float),
            "RPM": piece["rpm"].astype(float),
            "nGear": piece["n_gear"].astype(float),
            "Throttle": piece["throttle"].astype(float),
            "Brake": (piece["brake"].astype(float) > 0).astype(float),
            "DRS": piece["drs"].astype(float),
        }).reset_index(drop=True)
        return out


def fetch_session_openf1(identifier: SessionIdentifier, cache_dir: Path, round_number: int) -> FetchResult:
    global _ACTIVE
    try:
        session = OpenF1Session(identifier.year, round_number, identifier.session_code, cache_dir).load()
    except Exception as exc:
        return FetchResult(status="error", identifier=identifier, message=f"OpenF1: {exc.__class__.__name__}: {exc}")
    _ACTIVE = session
    return FetchResult(status="ok", identifier=identifier, session=session, message="OK (via OpenF1 + Jolpica)")
