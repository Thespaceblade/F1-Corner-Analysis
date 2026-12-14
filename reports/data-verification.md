# Data verification

Run at 2026-12-14 20:42 UTC against the Jolpica F1 API.

| Season | Errors | Warnings |
|---|---|---|
| 2024 | 2 | 3 |
| 2025 | 6 | 3 |
| 2026 | 61 | 2 |

## 2024

### calendar

| Severity | Where | Detail |
|---|---|---|
| warning | round 8 monaco | location 'Monaco', Jolpica says 'Monte Carlo' |
| warning | round 9 canada | location 'Montréal', Jolpica says 'Montreal' |
| warning | round 24 abu-dhabi | location 'Yas Island', Jolpica says 'Abu Dhabi' |

### stats

| Severity | Where | Detail |
|---|---|---|
| error | team ferrari | points 653 vs 652 |
| error | team haas | points 64 vs 58 |


## 2025

### calendar

| Severity | Where | Detail |
|---|---|---|
| warning | round 8 monaco | location 'Monaco', Jolpica says 'Monte Carlo' |
| warning | round 10 canada | location 'Montréal', Jolpica says 'Montreal' |
| warning | round 24 abu-dhabi | location 'Yas Island', Jolpica says 'Abu Dhabi' |

### quali

| Severity | Where | Detail |
|---|---|---|
| error | R7 emilia-romagna Q BEA | position 19 vs 16 |

### stats

| Severity | Where | Detail |
|---|---|---|
| error | driver BOR | averageQualifyingPosition = 55 is impossible (placeholder value leaking into stats) |
| error | driver BOR | worstQualifyingPosition = 999 is impossible (placeholder value leaking into stats) |
| error | team mercedes | constructorPosition 3 vs 2 |
| error | team red-bull | points 492 vs 451; constructorPosition 2 vs 3 |
| error | team visa-rb | points 122 vs 92 |


## 2026

### calendar

| Severity | Where | Detail |
|---|---|---|
| warning | round 5 canada | location 'Montréal', Jolpica says 'Montreal' |
| error | round 16 | name 'Bahrain Grand Prix', expected 'Bahrain Grand Prix in Malaysia' |
| error | round 20 | name 'São Paulo Grand Prix', expected 'Brazilian Grand Prix' |
| warning | round 23 abu-dhabi | location 'Yas Marina', Jolpica says 'Abu Dhabi' |

### coverage

| Severity | Where | Detail |
|---|---|---|
| error | R16 bahrain Q | file is for 'Bahrain Grand Prix', expected 'Bahrain Grand Prix in Malaysia' |
| error | R16 bahrain R | file is for 'Bahrain Grand Prix', expected 'Bahrain Grand Prix in Malaysia' |
| error | R20 brazil Q | file is for 'São Paulo Grand Prix', expected 'Brazilian Grand Prix' |
| error | R20 brazil R | file is for 'São Paulo Grand Prix', expected 'Brazilian Grand Prix' |

### results

| Severity | Where | Detail |
|---|---|---|
| error | R6 monaco race HAD | position 4 vs 3; points 12.0 vs 15 |
| error | R6 monaco race PIA | position 5 vs 4; points 10.0 vs 12 |
| error | R6 monaco race LAW | position 6 vs 5; points 8.0 vs 10 |
| error | R6 monaco race LIN | position 7 vs 6; points 6.0 vs 8 |
| error | R6 monaco race GAS | position 3 vs 7; points 15.0 vs 6 |
| error | R13 italy race ANT | grid None vs 19 |
| error | R13 italy race RUS | grid None vs 2 |
| error | R13 italy race VER | grid None vs 5 |
| error | R13 italy race NOR | grid None vs 8 |
| error | R13 italy race PIA | grid None vs 6 |
| error | R13 italy race HAM | grid None vs 4 |
| error | R13 italy race GAS | grid None vs 1 |
| error | R13 italy race LIN | grid None vs 9 |
| error | R13 italy race COL | grid None vs 7 |
| error | R13 italy race TSU | grid None vs 15 |
| error | R13 italy race BOR | grid None vs 10 |
| error | R13 italy race HUL | grid None vs 12 |
| error | R13 italy race SAI | grid None vs 13 |
| error | R13 italy race LAW | grid None vs 22 |
| error | R13 italy race BEA | grid None vs 11 |
| error | R13 italy race OCO | grid None vs 14 |
| error | R13 italy race ALB | grid None vs 20 |
| error | R13 italy race PER | grid None vs 17 |
| error | R13 italy race BOT | grid None vs 16 |
| error | R13 italy race STR | grid None vs 18 |
| error | R13 italy race ALO | grid None vs 21 |
| error | R13 italy race LEC | grid None vs 3 |

### standings

| Severity | Where | Detail |
|---|---|---|
| error | driver PIA | rebuilt 198 pts vs official 200 (P7) |
| error | driver HAD | rebuilt 127 pts vs official 130 (P8) |
| error | driver LAW | rebuilt 89 pts vs official 91 (P9) |
| error | driver GAS | rebuilt 63 pts vs official 54 (P10) |
| error | driver LIN | rebuilt 36 pts vs official 38 (P11) |
| error | team red-bull | rebuilt 482 pts vs official 485 (P3) |
| error | team mclaren | rebuilt 482 pts vs official 484 (P4) |
| error | team racing-bulls | rebuilt 112 pts vs official 116 (P5) |
| error | team alpine | rebuilt 98 pts vs official 89 (P6) |

### stats

| Severity | Where | Detail |
|---|---|---|
| error | driver VER | averageQualifyingPosition = 48.391304347826086 is impossible (placeholder value leaking into stats) |
| error | driver VER | worstQualifyingPosition = 999 is impossible (placeholder value leaking into stats) |
| error | driver PIA | points 198 vs 200 |
| error | driver HAD | points 127 vs 130; podiums 2 vs 3 |
| error | driver LAW | points 89 vs 91 |
| error | driver GAS | points 63 vs 54; podiums 1 vs 0 |
| error | driver LIN | points 36 vs 38 |
| error | driver SAI | averageQualifyingPosition = 57.95652173913044 is impossible (placeholder value leaking into stats) |
| error | driver SAI | worstQualifyingPosition = 999 is impossible (placeholder value leaking into stats) |
| error | driver TSU | missing from season cache |
| error | driver HIR | missing from season cache |
| error | driver STR | averageQualifyingPosition = 64.54545454545455 is impossible (placeholder value leaking into stats) |
| error | driver STR | worstQualifyingPosition = 999 is impossible (placeholder value leaking into stats) |
| error | driver CAM | missing from season cache |
| error | team red-bull | points 468 vs 485; constructorPosition 4 vs 3 |
| error | team mclaren | points 482 vs 484; constructorPosition 3 vs 4 |
| error | team racing-bulls | points 125 vs 116 |
| error | team alpine | points 98 vs 89 |
| error | team haas | points 31 vs 32 |

