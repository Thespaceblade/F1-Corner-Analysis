# Analytics

Driver comparisons, tyre wear and a qualifying pace model. The site shows the
results on `/analysis`, reading small JSON files from `public/data/analytics/`.

## Rebuild

```bash
pip install -r scripts/requirements/requirements-pipeline.txt
python -m scripts.analytics.build_analytics          # all seasons, about a minute
python -m scripts.analytics.build_analytics --only pace
```

Re-run it after new session data lands so the page stays current.

## Where the data comes from

All reads go through `data_access.py`. `get_store()` returns:

| `F1_DATA_BACKEND` | Store | Reads |
|---|---|---|
| `json` (default) | `JsonSessionStore` | `public/data/sessions/{year}/{round}/{session}/session.json` |
| `parquet` | `ParquetSessionStore` | `$F1_PARQUET_ROOT/{table}/year=…/round=…/session=…/*.parquet` (default root `data/silver`) |

Both return the same DataFrames (session.json field names plus `year`, `round`,
`roundNumber`, `session`), so the analysis modules don't care which is used.

## Modules

- `braking_zones.py`: compares drivers corner by corner on each one's fastest valid
  qualifying lap, using the circuit's official turn numbers. Only corners with real
  braking count. Computes minimum speed and braking distance vs the field and vs the
  teammate (same car, so the gap is the driver).
- `tyre_deg.py`: green-flag race laps, fuel corrected at 55 ms per lap of fuel, a
  line fitted per stint to lap time against tyre age. Slope = degradation rate.
  Team rates are compared within the same race and compound.
- `pace_model.py`: predicts each driver's qualifying gap to pole (% of pole time)
  from the same weekend's practice (`practice.py`), recent driver and team form, last
  year's team result at the track and the same weekend's sprint qualifying. Average of gradient boosted trees and a robust
  (Huber) linear model. Drivers without an official time use their best valid lap.
  Validated walk-forward:
  each weekend from 2025 on is predicted by a model trained only on earlier
  weekends, and compared with two baselines (team recent form, last event gap).

## Live predictions

`live_predictions.py` predicts each qualifying before it starts and scores it afterwards. The
workflow `live-predictions.yml` runs it, and the site shows the result at the top of `/analysis`.

| When | What happens |
|---|---|
| 33 minutes after FP2 ends | `early.json`, trained on past weekends without their FP3 |
| 33 minutes after FP3 (sprint weekends: sprint qualifying) ends | `final.json` |
| 30 minutes before qualifying | Last moment to publish |
| 33 minutes after qualifying ends | `score.json`, from the official classification on OpenF1 |

The 30 minutes come from OpenF1, whose free tier closes from half an hour before a session to
half an hour after it. The schedule also comes from OpenF1, so a new season needs no calendar file.

- Predictions are written once. Azure refuses a second upload of the same name.
- The latest one that Azure stored before qualifying started counts. A late file is ignored.
- GitHub starts this repo's scheduled runs 4 to 8 hours late (seen in December 2026), so a run
  waits for anything due in the next 5 hours. If no run gets in after FP3, the early one counts.
- Rounds the weekly ingest has not delivered yet are read from OpenF1.

Replay past weekends through the same steps. This needs the session data and writes only to
`data/predictions-replay`:

```bash
python -m scripts.analytics.live_predictions replay --year 2026 --rounds japan china
```

All 23 rounds of 2026, replayed: average error 0.50% (team form 0.63%), 7 poles, 8.8 of the top
10. On the 17 normal weekends the early prediction was off by 0.56% and the final one by 0.50%.

## Results (Dec 2026 data, 47 test weekends)

| Method | Mean abs. error | Rank corr. | Top 10 overlap |
|---|---|---|---|
| Model | 0.46% (about 0.39 s) | 0.84 | 8.4 / 10 |
| Without practice pace | 0.52% | 0.81 | 8.3 / 10 |
| Trees alone (previous model) | 0.54% | 0.79 | 8.1 / 10 |
| Team form baseline | 0.56% | 0.75 | 8.0 / 10 |
| Last event baseline | 0.67% | 0.70 | 8.0 / 10 |

### Practice pace

`scripts/data_fetching/fetch_practice.py` stores each driver's best lap per tyre in FP1 to
FP3 (`public/data/practice/{year}.json`, from OpenF1). The weekly ingest adds new rounds.
Error fell from 0.468% to 0.435% in 2025 and from 0.578% to 0.483% in 2026. Every set
of practice inputs tried on top of form beat the model without them in both seasons. Sprint weekends only
have FP1, and practice did not clearly help there.

### Do corner speeds help?

Tested in Dec 2026 on the corrected corner data (one record per official corner), and
left out. Each input is a team's or driver's speed against the field median at past
events, weighted towards recent ones. Mean absolute error, same walk-forward check:

| Inputs added | 2025 | 2026 | Both |
|---|---|---|---|
| None (the model before practice pace) | 0.468% | 0.578% | 0.524% |
| Team minimum speed in slow, medium and fast corners | 0.453% | 0.586% | 0.521% |
| The same, plus speed at the braking point | 0.453% | 0.585% | 0.521% |
| Team minimum speed over all corners, plus speed at the braking point | 0.460% | 0.579% | 0.521% |
| Driver minimum speed by corner type | 0.460% | 0.581% | 0.522% |
| Team and driver speed weighted by this track's corner mix, plus speed at the braking point | 0.460% | 0.579% | 0.521% |

They helped in 2025 and did not in 2026, the first year of the new regulations. Over both
seasons, no gain is distinguishable from zero (95% bootstrap interval over weekends).
Recent qualifying gaps already carry most of what past corner speeds say about a car.

Tests: `python -m pytest tests/python`.
