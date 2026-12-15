import json
from pathlib import Path

import numpy as np

from scripts.fastf1_pipeline.transforms import resolve_track_key
from scripts.tracks.build_track_geometry import corners_from_spec

ROOT = Path(__file__).resolve().parents[2]
TRACKS = json.loads((ROOT / "public" / "data" / "tracks.json").read_text())


def test_bahrain_2026_resolves_to_sepang_only_that_year():
    assert resolve_track_key(TRACKS, "bahrain", 2026) == "sepang"
    assert resolve_track_key(TRACKS, "bahrain", 2025) == "bahrain"
    assert resolve_track_key(TRACKS, "bahrain", None) == "bahrain"
    assert resolve_track_key(TRACKS, "madrid", 2026) == "madrid"


def test_new_circuits_have_official_corner_counts_in_lap_order():
    for key, count in (("madrid", 22), ("sepang", 15)):
        corners = TRACKS["tracks"][key]["corners"]
        assert [c["number"] for c in corners] == list(range(1, count + 1))
        mids = [(c["expectedDistanceRange"]["min"] + c["expectedDistanceRange"]["max"]) / 2 for c in corners]
        assert mids == sorted(mids)
        assert (ROOT / "public" / "Tracks" / TRACKS["tracks"][key]["svgFile"]).exists()


def test_spec_corners_snap_to_the_turn_in_the_right_direction():
    # A square lap with 100 m sides: four left turns at 100, 200, 300, 400 m.
    side = np.linspace(0, 100, 51)[:-1]
    xs = np.concatenate([side, np.full(50, 100.0), 100 - side, np.zeros(50)])
    ys = np.concatenate([np.zeros(50), side, np.full(50, 100.0), 100 - side])
    ds = np.arange(len(xs)) * 2.0
    specs = {"square": {"corners": [{"number": 1, "at": 110}, {"number": 2, "at": 190}]}}
    path = Path(__file__).parent / "_specs.json"
    try:
        import scripts.tracks.build_track_geometry as mod

        original = mod.SPECS
        path.write_text(json.dumps(specs))
        mod.SPECS = path
        corners = corners_from_spec("square", xs, ys, ds)
    finally:
        mod.SPECS = original
        path.unlink(missing_ok=True)
    assert abs(corners[0]["distance"] - 100) <= 6
    assert abs(corners[1]["distance"] - 200) <= 6
