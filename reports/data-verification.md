# Data verification

Run at 2026-12-23 17:13 UTC against the Jolpica F1 API.

| Season | Errors | Warnings |
|---|---|---|
| 2024 | 0 | 5 |
| 2025 | 0 | 6 |
| 2026 | 0 | 6 |

## 2024

### calendar

| Severity | Where | Detail |
|---|---|---|
| warning | round 8 monaco | location 'Monaco', Jolpica says 'Monte Carlo' |
| warning | round 9 canada | location 'Montréal', Jolpica says 'Montreal' |
| warning | round 24 abu-dhabi | location 'Yas Island', Jolpica says 'Abu Dhabi' |

### results

| Severity | Where | Detail |
|---|---|---|
| warning | R3 australia race RUS | status 'Retired' vs 'Finished' (changed by Jolpica since our fetch) |
| warning | R20 mexico race OCO | grid 0 vs 20 (pit lane start) |


## 2025

### calendar

| Severity | Where | Detail |
|---|---|---|
| warning | round 8 monaco | location 'Monaco', Jolpica says 'Monte Carlo' |
| warning | round 10 canada | location 'Montréal', Jolpica says 'Montreal' |
| warning | round 24 abu-dhabi | location 'Yas Island', Jolpica says 'Abu Dhabi' |

### results

| Severity | Where | Detail |
|---|---|---|
| warning | R1 australia race OCO | grid 19 vs 18 (changed by Jolpica since our fetch) |
| warning | R1 australia race LAW | grid 18 vs 19 (changed by Jolpica since our fetch) |
| warning | R10 canada race NOR | status 'Retired' vs 'Finished' (changed by Jolpica since our fetch) |


## 2026

### calendar

| Severity | Where | Detail |
|---|---|---|
| warning | round 5 canada | location 'Montréal', Jolpica says 'Montreal' |
| warning | round 16 | name 'Bahrain Grand Prix', Jolpica calls it 'Bahrain Grand Prix in Malaysia' |
| warning | round 20 | name 'São Paulo Grand Prix', Jolpica calls it 'Brazilian Grand Prix' |
| warning | round 23 abu-dhabi | location 'Yas Marina', Jolpica says 'Abu Dhabi' |

### results

| Severity | Where | Detail |
|---|---|---|
| warning | R6 monaco race BOR | grid 16 vs 23 (changed by Jolpica since our fetch) |
| warning | R9 great-britain race ALO | grid 21 vs 23 (changed by Jolpica since our fetch) |

