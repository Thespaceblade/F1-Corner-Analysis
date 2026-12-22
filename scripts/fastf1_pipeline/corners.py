"""
Corner detection and metrics calculation for F1 telemetry analysis.

This module provides functions to detect corners from speed/distance telemetry
and calculate corner-level metrics for analysis.
"""

from __future__ import annotations

from typing import Any, Dict, List, Sequence

try:
    import numpy as np  # type: ignore
except ImportError:
    np = None  # type: ignore

try:
    import pandas as pd  # type: ignore
except ImportError:
    pd = None  # type: ignore

# Import pandas API types separately
try:
    if pd is not None:
        from pandas.api.types import (
            is_numeric_dtype,
            is_datetime64_any_dtype,
            is_timedelta64_dtype,
        )
    else:
        raise ImportError("pandas not available")
except ImportError:
    # Fallback functions if pandas API types can't be imported
    def is_numeric_dtype(dtype):  # type: ignore
        if pd is None:
            return False
        try:
            return pd.api.types.is_numeric_dtype(dtype)
        except (AttributeError, ImportError):
            return False
    
    def is_datetime64_any_dtype(dtype):  # type: ignore
        if pd is None:
            return False
        try:
            return pd.api.types.is_datetime64_any_dtype(dtype)
        except (AttributeError, ImportError):
            return False
    
    def is_timedelta64_dtype(dtype):  # type: ignore
        if pd is None:
            return False
        try:
            return pd.api.types.is_timedelta64_dtype(dtype)
        except (AttributeError, ImportError):
            return False


def resample_to_common_distance(
    tel_df: pd.DataFrame,
    step: float = 2.0,
) -> pd.DataFrame:
    """
    Resample telemetry to uniform distance grid.

    Args:
        tel_df: Telemetry DataFrame with Distance column
        step: Distance step in meters (default: 2.0m)

    Returns:
        Resampled DataFrame with uniform distance grid
    """
    if pd is None or tel_df is None or tel_df.empty:
        return tel_df

    # Clean and sort
    tel_df = tel_df.dropna(subset=["Distance"]).sort_values("Distance")
    tel_df = tel_df[~tel_df["Distance"].duplicated(keep="first")]

    if tel_df.empty:
        return tel_df

    max_d = float(tel_df["Distance"].max())
    grid = np.arange(0.0, max_d, step)
    out = pd.DataFrame({"Distance": grid})

    # Interpolate numeric columns only, skipping datetime/timedelta
    for col in tel_df.columns:
        if col == "Distance" or col == "Time":
            continue
        if is_datetime64_any_dtype(tel_df[col]) or is_timedelta64_dtype(tel_df[col]):
            continue
        if not is_numeric_dtype(tel_df[col]):
            continue
        vals = tel_df[col].to_numpy(dtype=float, copy=False)
        out[col] = np.interp(grid, tel_df["Distance"].to_numpy(), vals)

    # Handle Time separately as seconds
    if "Time" in tel_df.columns:
        # Ensure timedelta64[ns]
        t = pd.to_timedelta(tel_df["Time"])
        t_sec = t.dt.total_seconds().to_numpy()
        out["Time_s"] = np.interp(grid, tel_df["Distance"].to_numpy(), t_sec)

    return out


# Car data normally updates about 4 times a second. A stretch this long without a
# new reading (s) is a dropout: nothing measured inside it can be trusted.
MIN_DROPOUT_S = 1.0
# Dropouts adding up to this much (s) distort the lap's measured distance.
LONG_DROPOUT_S = 2.0


def find_dropouts(telemetry: pd.DataFrame, min_seconds: float = MIN_DROPOUT_S) -> List[tuple[int, int]]:
    """
    Stretches of a lap's raw telemetry where the car sent no new reading, as
    ``(first_idx, last_idx)`` sample positions.

    The feed either skips samples or keeps repeating the last one. A moving car
    never holds speed, RPM, throttle and gear all exactly still for a second, so
    a run of identical samples is a frozen feed. The last index is the first new
    reading after the dropout.
    """
    if pd is None or telemetry is None or len(telemetry) < 2 or "Time" not in telemetry.columns:
        return []
    channels = [c for c in ("Speed", "RPM", "Throttle", "nGear") if c in telemetry.columns]
    if "Speed" not in channels or "RPM" not in channels:
        return []
    values = telemetry[channels].to_numpy(dtype=float)
    t = pd.to_timedelta(telemetry["Time"]).dt.total_seconds().to_numpy()
    changed = np.nonzero((np.diff(values, axis=0) != 0).any(axis=1))[0] + 1
    fresh = np.concatenate([[0], changed])
    if fresh[-1] != len(t) - 1:
        fresh = np.append(fresh, len(t) - 1)
    return [(int(a), int(b)) for a, b in zip(fresh[:-1], fresh[1:]) if t[b] - t[a] >= min_seconds]


def dropout_seconds(telemetry: pd.DataFrame, dropouts: List[tuple[int, int]]) -> float:
    """Total time covered by ``find_dropouts`` stretches."""
    if not dropouts:
        return 0.0
    t = pd.to_timedelta(telemetry["Time"]).dt.total_seconds().to_numpy()
    return float(sum(t[b] - t[a] for a, b in dropouts))


def correct_dropout_distance(
    telemetry: pd.DataFrame, dropouts: List[tuple[int, int]], lap_length: float
) -> pd.DataFrame:
    """
    Make a lap with dropouts measure ``lap_length``.

    Distance is integrated from speed, so a feed frozen at 189 km/h moves every
    later corner by hundreds of metres. The missing (or extra) distance belongs to
    the dropouts and is shared between them by duration, on top of what the frozen
    speed gave. The rest of the lap keeps its measured distance. Returns the lap
    unchanged when the correction would need the car to stop or go faster than
    400 km/h.
    """
    if not dropouts:
        return telemetry
    t = pd.to_timedelta(telemetry["Time"]).dt.total_seconds().to_numpy()
    step = np.diff(telemetry["Distance"].to_numpy(dtype=float))
    start = float(telemetry["Distance"].iloc[0])
    lost = np.zeros(len(step), dtype=bool)
    for a, b in dropouts:
        lost[a:b] = True
    seconds = np.diff(t)
    extra_speed = (lap_length - start - float(step.sum())) / float(seconds[lost].sum())
    step = np.where(lost, step + seconds * extra_speed, step)
    for a, b in dropouts:
        if not 0 < step[a:b].sum() / (t[b] - t[a]) * 3.6 <= 400:
            return telemetry
    out = telemetry.copy()
    out["Distance"] = start + np.concatenate([[0.0], np.cumsum(step)])
    return out


# A sector without a dropout measures within a few percent of the reference lap.
# A bigger difference means the timing or the track does not match it.
MAX_SECTOR_CORRECTION = 0.08


def anchor_to_timing_lines(
    telemetry: pd.DataFrame,
    dropouts: List[tuple[int, int]],
    line_times: Sequence[float],
    line_distances: Sequence[float],
) -> pd.DataFrame | None:
    """
    Set the lap's distance at the timing lines, where it is known exactly.

    ``line_times`` are seconds from the lap start to the start, both sector lines
    and the finish; ``line_distances`` are where the reference lap behind
    tracks.json crosses them. Between two lines the measured distance is
    stretched to fit. When a sector has ``LONG_DROPOUT_S`` or more of dropout the
    whole correction goes there, because that is where distance was lost. So an
    error cannot build up past the end of its sector.

    Returns None when a time is missing or a sector does not fit the reference.
    """
    times = np.asarray(line_times, dtype=float)
    lines = np.asarray(line_distances, dtype=float)
    if len(times) != len(lines) or np.isnan(times).any() or (np.diff(times) <= 0).any():
        return None
    t = pd.to_timedelta(telemetry["Time"]).dt.total_seconds().to_numpy()
    dist = telemetry["Distance"].to_numpy(dtype=float)
    speed = telemetry["Speed"].to_numpy(dtype=float) / 3.6
    if len(t) < 2:
        return None

    # Cut the lap at every sample and every line, at the first and last speed
    # where the lap runs past the samples.
    cuts = np.unique(np.concatenate([t, times]))
    at_cut = np.interp(cuts, t, dist)
    at_cut = np.where(cuts < t[0], dist[0] - (t[0] - cuts) * speed[0], at_cut)
    at_cut = np.where(cuts > t[-1], dist[-1] + (cuts - t[-1]) * speed[-1], at_cut)
    step, seconds = np.diff(at_cut), np.diff(cuts)
    middle = (cuts[1:] + cuts[:-1]) / 2
    lost = np.zeros(len(step), dtype=bool)
    for a, b in dropouts:
        lost |= (middle > t[a]) & (middle < t[b])

    for k in range(len(times) - 1):
        sector = (middle > times[k]) & (middle < times[k + 1])
        measured = float(step[sector].sum())
        missing = float(lines[k + 1] - lines[k]) - measured
        gap = sector & lost
        if seconds[gap].sum() >= LONG_DROPOUT_S:
            step[gap] += missing * seconds[gap] / seconds[gap].sum()
            if (step[gap] <= 0).any() or (step[gap] / seconds[gap] * 3.6 > 400).any():
                return None
        elif measured <= 0 or abs(missing) > MAX_SECTOR_CORRECTION * measured:
            return None
        else:
            step[sector] *= 1 + missing / measured

    total = np.concatenate([[0.0], np.cumsum(step)])
    total += lines[0] - np.interp(times[0], cuts, total)
    out = telemetry.copy()
    out["Distance"] = np.interp(t, cuts, total)
    return out


def detect_corners(
    speed_series: pd.Series,
    distance_series: pd.Series,
    min_drop_kmh: float = 18.0,
    min_recovery_kmh: float = 10.0,
    min_len_pts: int = 4,
    throttle_series: pd.Series | None = None,
    brake_series: pd.Series | None = None,
    use_throttle_brake: bool = False,
) -> List[Dict[str, int]]:
    """
    Find braking zones in one lap's speed trace.

    The trace is walked once, alternating between looking for a speed peak and
    looking for a speed valley (a zigzag with two thresholds):

    - a peak is confirmed once speed falls ``min_drop_kmh`` below it, so a lift
      that costs less than that is not a corner;
    - a valley is confirmed once speed climbs ``min_recovery_kmh`` above it, so
      a brief easing of the brakes inside one braking zone does not split it.
      Two dips with less recovery than that between them are one zone, and the
      lower of the two is the apex.

    Each zone runs from the peak where braking starts (``start_idx``) through the
    true speed minimum (``apex_idx``) to the point where the car has regained
    half the speed it lost (``end_idx``), or the next zone's braking point if
    that comes first.

    Fast corners taken without a real speed drop are not braking zones and are
    not returned here; ``assign_track_corners`` measures them from the track's
    corner list instead.

    ``throttle_series``, ``brake_series`` and ``use_throttle_brake`` are accepted
    for backward compatibility and ignored.

    Returns:
        List of dicts with start_idx, apex_idx, end_idx, ordered along the lap.
    """
    if np is None or pd is None:
        return []

    sp = np.asarray(speed_series, dtype=float)
    n = len(sp)
    if n < min_len_pts:
        return []

    zones: List[tuple[int, int]] = []  # (peak_idx, valley_idx)
    seeking_valley = False
    peak = 0
    valley = 0
    for i in range(1, n):
        v = sp[i]
        if not seeking_valley:
            if v >= sp[peak]:
                peak = i
            elif sp[peak] - v >= min_drop_kmh:
                seeking_valley = True
                valley = i
        else:
            if v < sp[valley]:
                valley = i
            elif v - sp[valley] >= min_recovery_kmh:
                zones.append((peak, valley))
                seeking_valley = False
                peak = i

    corners: List[Dict[str, int]] = []
    for k, (start, apex) in enumerate(zones):
        # Middle of a flat bottom, not its first sample.
        flat = apex
        while flat + 1 < n and sp[flat + 1] == sp[apex]:
            flat += 1
        apex = (apex + flat) // 2
        limit = zones[k + 1][0] if k + 1 < len(zones) else n - 1
        target = sp[apex] + max(min_recovery_kmh, 0.5 * (sp[start] - sp[apex]))
        after = np.nonzero(sp[apex:limit + 1] >= target)[0]
        end = apex + int(after[0]) if after.size else limit
        if end - start >= min_len_pts and start < apex < end:
            corners.append({"start_idx": int(start), "apex_idx": int(apex), "end_idx": int(end)})
    return corners


def official_corner_windows(
    track_corners: List[Dict[str, Any]] | None,
    half_width_m: float = 30.0,
) -> List[Dict[str, Any]]:
    """
    Normalise a track's corner list to ``{number, type, min, max}`` distance
    windows. Accepts tracks.json entries (``expectedDistanceRange``) and FastF1
    CircuitInfo entries (a single ``distance``, widened by ``half_width_m``).
    """
    out = []
    for c in track_corners or []:
        if "expectedDistanceRange" in c:
            lo = float(c["expectedDistanceRange"]["min"])
            hi = float(c["expectedDistanceRange"]["max"])
        elif c.get("distance") is not None:
            lo = float(c["distance"]) - half_width_m
            hi = float(c["distance"]) + half_width_m
        else:
            continue
        out.append({"number": int(c["number"]), "type": c.get("type", "medium"), "min": lo, "max": hi})
    out.sort(key=lambda c: (c["min"] + c["max"]) / 2)
    return out


def assign_track_corners(
    telemetry: pd.DataFrame,
    zones: List[Dict[str, int]],
    track_corners: List[Dict[str, Any]],
    lap_number: int,
    dropouts: List[tuple[float, float]] | None = None,
) -> List[Dict[str, Any]]:
    """
    One corner record per official corner of the track, in the same shape as
    ``calculate_corner_metrics`` plus ``cornerNumber`` and ``cornerType``.

    The apex is the slowest point inside the corner's distance window. When that
    apex sits in a braking zone from ``detect_corners``, entry and exit follow the
    zone (braking point and recovery point); when the zone covers several
    official corners, such as a chicane, the boundary between two of them is the
    fastest point between their apexes. A corner taken without braking is
    measured across its window. Braking zones that match no official corner are
    dropped, so a lap never has more corners than the track.

    ``dropouts`` are ``(from, to)`` distances where the car sent no data. A corner
    that touches one was not measured, so it gets no record.
    """
    windows = official_corner_windows(track_corners)
    if pd is None or telemetry is None or telemetry.empty or not windows:
        return []

    dist = telemetry["Distance"].to_numpy(dtype=float)
    sp = telemetry["Speed"].to_numpy(dtype=float)
    n = len(dist)

    def zone_of(i: int) -> Dict[str, int] | None:
        for z in zones:
            if z["start_idx"] <= i <= z["end_idx"]:
                return z
        return None

    # Windows of neighbouring corners overlap in tight complexes, so each apex
    # is searched only after the previous one: corners stay in lap order and
    # two corners never share an apex.
    apexes = []
    last_apex = -1
    for w in windows:
        idx = np.nonzero((dist >= w["min"]) & (dist <= w["max"]))[0]
        idx = idx[idx > last_apex]
        if idx.size == 0:
            apexes.append(None)
            continue
        apex = int(idx[np.argmin(sp[idx])])
        # A flat-out corner can have the braking for the next one start inside its
        # window. Its own part of the window ends at that braking point.
        zone = zone_of(apex)
        if apex == idx[-1] and zone and zone["apex_idx"] > apex:
            before = idx[idx <= zone["start_idx"]]
            if before.size:
                apex = int(before[np.argmin(sp[before])])
        apexes.append((int(idx[0]), apex, int(idx[-1])))
        last_apex = apex

    triples = []
    for k, found in enumerate(apexes):
        if found is None:
            triples.append(None)
            continue
        w_lo, apex, w_hi = found
        zone = zone_of(apex)
        if zone is None:
            start, end = w_lo, w_hi
        else:
            start, end = zone["start_idx"], zone["end_idx"]
        prev = next((a for a in reversed(apexes[:k]) if a is not None), None)
        nxt = next((a for a in apexes[k + 1:] if a is not None), None)
        if prev is not None and start < prev[1] < apex:
            start = prev[1] + int(np.argmax(sp[prev[1]:apex + 1]))
        if nxt is not None and apex < nxt[1] < end:
            end = apex + int(np.argmax(sp[apex:nxt[1] + 1]))
        start = min(start, apex)
        end = max(end, apex)
        if start == apex:
            start = max(0, apex - 1)
        if end == apex:
            end = min(n - 1, apex + 1)
        triples.append({"start_idx": start, "apex_idx": apex, "end_idx": end})

    out = []
    for w, tri in zip(windows, triples):
        if tri is None:
            continue
        lo = min(w["min"], dist[tri["start_idx"]])
        hi = max(w["max"], dist[tri["end_idx"]])
        if any(a < hi and b > lo for a, b in dropouts or []):
            continue
        m = calculate_corner_metrics(telemetry, [tri], lap_number)
        if not m:
            continue
        rec = m[0]
        rec["detectedCornerIndex"] = w["number"]
        rec["cornerNumber"] = w["number"]
        rec["cornerType"] = w["type"]
        out.append(rec)
    out.sort(key=lambda r: r["cornerNumber"])
    return out


def calculate_corner_metrics(
    telemetry: pd.DataFrame,
    corners: List[Dict[str, int]],
    lap_number: int,
) -> List[Dict[str, Any]]:
    """
    Calculate metrics for each detected corner.

    Args:
        telemetry: Resampled telemetry DataFrame with Speed, Distance, and optionally Time_s
        corners: List of corner dicts with start_idx, apex_idx, end_idx
        lap_number: Lap number for these corners

    Returns:
        List of corner metric dictionaries
    """
    if pd is None or telemetry is None or telemetry.empty or not corners:
        return []

    metrics = []

    for idx, corner in enumerate(corners, start=1):
        start_idx = corner["start_idx"]
        apex_idx = corner["apex_idx"]
        end_idx = corner["end_idx"]

        # Ensure indices are within bounds
        if start_idx >= len(telemetry) or apex_idx >= len(telemetry) or end_idx >= len(telemetry):
            continue

        entry_speed = float(telemetry["Speed"].iloc[start_idx])
        apex_speed = float(telemetry["Speed"].iloc[apex_idx])
        exit_speed = float(telemetry["Speed"].iloc[end_idx])

        # Calculate times
        corner_time = None
        if "Time_s" in telemetry.columns:
            t_start = float(telemetry["Time_s"].iloc[start_idx])
            t_end = float(telemetry["Time_s"].iloc[end_idx])
            corner_time = t_end - t_start

        # Calculate distances
        entry_dist = float(telemetry["Distance"].iloc[start_idx])
        apex_dist = float(telemetry["Distance"].iloc[apex_idx])
        exit_dist = float(telemetry["Distance"].iloc[end_idx])

        braking_dist = apex_dist - entry_dist
        accel_dist = exit_dist - apex_dist

        # Find minimum speed in corner
        corner_speeds = telemetry["Speed"].iloc[start_idx : end_idx + 1]
        min_speed = float(corner_speeds.min())

        metrics.append({
            "detectedCornerIndex": idx,
            "lapNumber": lap_number,
            "entrySpeed": round(entry_speed, 1),
            "apexSpeed": round(apex_speed, 1),
            "exitSpeed": round(exit_speed, 1),
            "cornerTime": round(corner_time, 3) if corner_time is not None else None,
            "brakingDistance": round(braking_dist, 1),
            "accelerationDistance": round(accel_dist, 1),
            "entryDistance": round(entry_dist, 1),
            "apexDistance": round(apex_dist, 1),
            "exitDistance": round(exit_dist, 1),
            "minSpeed": round(min_speed, 1),
        })

    return metrics


def match_corners_to_track(
    detected_corners: List[Dict[str, Any]],
    track_corners: List[Dict[str, Any]],
    tolerance_meters: float = 50.0,
    track_corners_for_types: List[Dict[str, Any]] | None = None,
) -> List[Dict[str, Any]]:
    """
    Match detected corners to track corner definitions.
    Improved to handle corner clusters with overlapping distance ranges.
    Supports both FastF1 CircuitInfo format (distance) and tracks.json format (expectedDistanceRange).

    Args:
        detected_corners: List of corner metrics with apexDistance
        track_corners: List of track corner definitions (FastF1 CircuitInfo or tracks.json)
        tolerance_meters: Maximum distance difference for matching
        track_corners_for_types: Optional tracks.json corners for corner types (if track_corners is FastF1 format)

    Returns:
        List of matched corners with cornerNumber assigned
    """
    if not detected_corners:
        return []

    matched = []
    used_track_corners = set()

    # Sort detected corners by apex distance
    sorted_detected = sorted(detected_corners, key=lambda c: c.get("apexDistance", 0))

    # Detect corner clusters (corners within 100m of each other)
    # For clusters, we use stricter matching and sequential ordering
    track_corner_distances = []
    
    for track_corner in track_corners:
        # Check if this is FastF1 format (has "distance" key) or tracks.json format (has "expectedDistanceRange")
        if "distance" in track_corner:
            # FastF1 CircuitInfo format - single distance value
            track_corner_distances.append(float(track_corner["distance"]))
        elif "expectedDistanceRange" in track_corner:
            # tracks.json format - distance range
            range_center = (
                track_corner["expectedDistanceRange"]["min"] + 
                track_corner["expectedDistanceRange"]["max"]
            ) / 2.0
            track_corner_distances.append(range_center)
        else:
            track_corner_distances.append(0)
    
    # Find clusters in track corners (corners within 100m of each other)
    clusters = []
    current_cluster = []
    for i, dist in enumerate(track_corner_distances):
        if not current_cluster:
            current_cluster = [i]
        elif dist - track_corner_distances[current_cluster[0]] < 100:
            current_cluster.append(i)
        else:
            if len(current_cluster) > 1:
                clusters.append(current_cluster)
            current_cluster = [i]
    if len(current_cluster) > 1:
        clusters.append(current_cluster)

    # Create a map of track corner index to cluster
    track_to_cluster = {}
    for cluster_idx, cluster in enumerate(clusters):
        for track_idx in cluster:
            track_to_cluster[track_idx] = cluster_idx

    # Match detected corners to track corners
    for detected in sorted_detected:
        apex_dist = detected.get("apexDistance", 0)
        best_match = None
        best_diff = float("inf")
        best_is_in_range = False

        # First pass: Find best match considering all track corners
        for track_idx, track_corner in enumerate(track_corners):
            if track_idx in used_track_corners:
                continue

            # Check if track corner has distance data (FastF1 format) or distance range (tracks.json format)
            dist_from_range = None
            is_in_range = False
            
            if "distance" in track_corner:
                # FastF1 CircuitInfo format - single distance value
                corner_distance = float(track_corner["distance"])
                # For FastF1, use a small tolerance window around the distance (e.g., ±25m)
                tolerance_window = 25.0
                expected_min = corner_distance - tolerance_window
                expected_max = corner_distance + tolerance_window
                is_in_range = expected_min <= apex_dist <= expected_max
                dist_from_range = abs(apex_dist - corner_distance)
            elif "expectedDistanceRange" in track_corner:
                # tracks.json format - distance range
                expected_min = track_corner["expectedDistanceRange"]["min"]
                expected_max = track_corner["expectedDistanceRange"]["max"]
                is_in_range = expected_min <= apex_dist <= expected_max

                # Calculate distance from range
                if apex_dist < expected_min:
                    dist_from_range = expected_min - apex_dist
                elif apex_dist > expected_max:
                    dist_from_range = apex_dist - expected_max
                else:
                    # Inside range - use distance from center for ranking
                    range_center = (expected_min + expected_max) / 2.0
                    dist_from_range = abs(apex_dist - range_center)
            else:
                # No distance data - skip this corner
                continue
            
            # For corners in clusters, use stricter tolerance (15m instead of 50m)
            # and prioritize corners that are in range
            is_in_cluster = track_idx in track_to_cluster
            cluster_tolerance = 15.0 if is_in_cluster else tolerance_meters
            
            # Consider this corner if it's within tolerance
            if dist_from_range is not None and dist_from_range <= cluster_tolerance:
                # Prioritize: 1) corners in range, 2) corners in clusters (sequential), 3) closest distance
                score = dist_from_range
                if is_in_range:
                    score -= 1000  # Strongly prefer corners in range
                if is_in_cluster and best_match is not None and best_match in track_to_cluster:
                    # Within same cluster, prefer sequential ordering
                    cluster = track_to_cluster[track_idx]
                    if cluster == track_to_cluster[best_match]:
                        # Same cluster - check if this is the next corner in sequence
                        if track_idx > best_match:
                            score -= 500  # Prefer next corner in sequence
                
                if score < best_diff or (is_in_range and not best_is_in_range):
                    best_match = track_idx
                    best_diff = dist_from_range
                    best_is_in_range = is_in_range
            # Note: Removed else clause for fallback sequential matching as it's not needed with distance-based matching

        # If we found a match, accept it (check tolerance for non-cluster corners)
        if best_match is not None:
            is_in_cluster = best_match in track_to_cluster
            cluster_tolerance = 15.0 if is_in_cluster else tolerance_meters
            
            if best_diff <= cluster_tolerance or best_is_in_range:
                track_corner = track_corners[best_match]
                
                # Get corner type from track_corners_for_types if available (tracks.json has types)
                corner_type = "medium"  # Default
                if track_corners_for_types:
                    # Find matching corner in tracks.json by number
                    corner_number = track_corner.get("number", len(matched) + 1)
                    for tc in track_corners_for_types:
                        if tc.get("number") == corner_number:
                            corner_type = tc.get("type", "medium")
                            break
                else:
                    # Use type from track_corner if available
                    corner_type = track_corner.get("type", "medium")
                
                matched_corner = {
                    **detected,
                    "cornerNumber": track_corner.get("number", len(matched) + 1),
                    "cornerType": corner_type,
                }
                matched.append(matched_corner)
                used_track_corners.add(best_match)
                continue
        
        # No match found - assign sequential number
        matched_corner = {
            **detected,
            "cornerNumber": len(matched) + 1,
            "cornerType": "unknown",
        }
        matched.append(matched_corner)

    return matched
