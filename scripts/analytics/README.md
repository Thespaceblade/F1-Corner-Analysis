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
| `parquet` | `ParquetSessionStore` | `$F1_PARQUET_ROOT/{table}/year=…/round=…/session=…/*.parquet` (default root `data/parquet`) |

Both return the same DataFrames (session.json field names plus `year`, `round`,
`roundNumber`, `session`), so the analysis modules don't care which is used.

## Modules

- `braking_zones.py`: the pipeline's corner detector splits each braking zone into
  many short segments, and the count changes lap to lap. This merges them back into
  whole zones on each driver's fastest valid qualifying lap, matches zones across
  drivers by lap position, and computes minimum speed and braking distance vs the
  field and vs the teammate (same car, so the gap is the driver).
- `tyre_deg.py`: green-flag race laps, fuel corrected at 55 ms per lap of fuel, a
  line fitted per stint to lap time against tyre age. Slope = degradation rate.
  Team rates are compared within the same race and compound.
- `pace_model.py`: predicts each driver's qualifying gap to pole (% of pole time)
  from recent driver and team form, last year's team result at the track and the
  same weekend's sprint qualifying. Gradient boosted trees. Validated walk-forward:
  each weekend from 2025 on is predicted by a model trained only on earlier
  weekends, and compared with two baselines (team recent form, last event gap).

## Results (Dec 2026 data, 47 test weekends)

| Method | Mean abs. error | Rank corr. | Top 10 overlap |
|---|---|---|---|
| Model | 0.54% (about 0.46 s) | 0.79 | 8.1 / 10 |
| Team form baseline | 0.56% | 0.75 | 8.0 / 10 |
| Last event baseline | 0.67% | 0.70 | 8.0 / 10 |

Tests: `python -m pytest tests/python`.
