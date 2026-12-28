<a href="https://f1.jasonindata.com">
  <picture>
    <source media="(prefers-reduced-motion: reduce)" srcset=".github/images/cover.jpg">
    <source type="image/avif" srcset=".github/images/cover.avif">
    <img src=".github/images/cover.webp" width="100%" alt="F1 Corner Analysis: every lap, taken apart one corner at a time">
  </picture>
</a>

[![CI](https://github.com/Thespaceblade/F1-Corner-Analysis/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/Thespaceblade/F1-Corner-Analysis/actions/workflows/ci.yml)
[![Deploy](https://github.com/Thespaceblade/F1-Corner-Analysis/actions/workflows/deploy-azure.yml/badge.svg?branch=main)](https://github.com/Thespaceblade/F1-Corner-Analysis/actions/workflows/deploy-azure.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

Corner-by-corner analysis of Formula 1 telemetry, from raw API responses to a live
website. It covers every qualifying, sprint and race session from 2024 to 2026: 71 race
weekends and 181 sessions.

**[Open the live site](https://f1.jasonindata.com)**
(it scales to zero when idle, so the first load can take a few seconds)

![Home page with a 3D map of the latest circuit](.github/images/home.jpg)

## What it does

- **Ingests** each race weekend on a schedule from OpenF1 and Jolpica.
- **Stores** the data as Parquet in Azure Blob storage, in bronze, silver and gold layers.
- **Transforms** it with dbt on DuckDB, with 45 data tests that block bad uploads.
- **Analyses** corner speed, braking and tyre wear, and predicts qualifying pace.
- **Serves** it through a Next.js site with 3D track maps and a chatbot.

## The site

| Page | What you can do there |
|---|---|
| [Circuits](app/race) | Pick a race weekend and compare drivers by lap time, corner, stint, sector, tyre and consistency, on a 3D or 2D track map |
| [Season](app/season) | Follow the championship, standings, head-to-heads and results by round and track type |
| [Teams](app/teams) and [Drivers](app/drivers) | See how each team and driver performed at every circuit |
| [Analysis](app/analysis) | Compare corner speed and braking, tyre wear curves, and live qualifying predictions with their scores |

The chatbot, found on most pages, is a Formula 1 expert with access to all of this data. Ask
"Which car was the best this season?" or "Who was fastest through corner 8 at Monaco?". An Azure
OpenAI model picks from 13 data tools (season form, results, lap times, corner telemetry, tyre
wear, the pace model), reads what they return and writes the answer.

![Track map and lap times for the top three at the 2026 Abu Dhabi Grand Prix](.github/images/race.jpg)

## Architecture

```mermaid
flowchart TD
    API["OpenF1 and Jolpica APIs"] -->|"GitHub Actions, Mon and Tue 06:00 UTC"| B
    B["Bronze: raw API responses, gzipped"] -->|"Python: laps, stints, corner detection"| S
    S["Silver: typed Parquet, one file per table per session"] -->|"dbt on DuckDB, 45 tests"| G
    G["Gold: 7 analysis tables"] --> SQL["Ad hoc SQL"]
    S -->|"DuckDB"| WEB["Next.js site on Azure Container Apps"]
    S -->|"scikit-learn, pandas"| AN["Corner, tyre and pace analysis"]
    AN --> WEB
```

| Layer | What it holds | Built by |
|---|---|---|
| Bronze | API responses exactly as received, append only. Silver can be rebuilt from here without calling the APIs again | [`scripts/etl/bronze.py`](scripts/etl/bronze.py) |
| Silver | Sessions, drivers, laps, corners, qualifying results and race results, partitioned by year, round and session | [`scripts/etl/session_parquet.py`](scripts/etl/session_parquet.py) |
| Gold | Standings, tyre degradation, corner rankings, teammate gaps and other tables ready for analysis | [dbt models](transform/README.md) |

The [weekly ingest](.github/workflows/ingest-race-weekend.yml) fetches new sessions, rebuilds
silver and gold, and checks the results against Jolpica's official classification. Silver and
gold are uploaded only if the checks and the dbt tests pass. It then opens a pull request with
the refreshed site caches, and merging that deploys the site.

GitHub Actions and DuckDB do the work that a larger project might give to Airflow, Spark and
Snowflake. The whole dataset is small enough to query on one machine, which keeps running
costs low.

The [live predictions job](.github/workflows/live-predictions.yml) runs outside that weekly
cycle. It predicts each qualifying after final practice, stores the prediction in Blob storage
before the session starts, and scores it afterwards. The site reads it from there, so no deploy
is needed.

## Methods

### Corner detection

Each lap's telemetry is resampled every 2 m. A braking zone starts when speed falls at least
18 km/h from a peak and ends once the car has regained half the speed it lost. Zones are then
matched to the circuit's official turn numbers, giving one record per corner with entry, apex
and exit speed, corner time and braking distance. Corners taken without braking are measured
across the turn's known position on the lap.
Code: [`scripts/fastf1_pipeline/corners.py`](scripts/fastf1_pipeline/corners.py).

### Track maps

The circuit maps are drawn from car position data on the fastest qualifying lap, with corners placed from
official circuit data. Madrid and Sepang have no such feed, so their corners were read off the
official maps. Code: [`scripts/tracks/`](scripts/tracks).

### Tyre wear

Race laps under green flags are corrected for fuel burn at 55 ms per lap, then a line is fitted
to each stint. Its slope is the degradation rate. Teams are compared within the same race and
compound.

### Qualifying pace model

The average of gradient boosted trees and a robust linear model predicts each driver's gap to
pole from that weekend's practice, recent form, last year's result at the track and, on sprint weekends, sprint
qualifying. Every weekend since the start of 2025
is predicted by a model trained only on earlier weekends.

| Method | Mean absolute error | Rank correlation | Top 10 drivers picked |
|---|---|---|---|
| **Model** | **0.46%** (about 0.39 s) | **0.84** | **8.4 of 10** |
| Baseline: team's recent form | 0.56% | 0.75 | 8.0 of 10 |
| Baseline: driver's last event | 0.67% | 0.70 | 8.0 of 10 |

The gain over the team form baseline is about 18%, most of it from practice pace. Past corner and top speeds were tested as extra
inputs and left out, because the gain in 2025 did not carry over to 2026. The model predicts the overall order better
than it predicts pole, where the team form baseline is slightly ahead.
More detail: [scripts/analytics/README.md](scripts/analytics/README.md).

From the 2027 season the model also runs live. A prediction is published after second practice
and again after final practice (after sprint qualifying on sprint weekends). Files are written
once, and only what Azure stored before qualifying started is scored. Replaying the 2026 season
through the same code gave an average error of 0.50%, the same as the backtest for that year.
Code: [`scripts/analytics/live_predictions.py`](scripts/analytics/live_predictions.py).

![Qualifying pace model results on the Analysis page](.github/images/pace-model.jpg)

## Tech stack

| Area | Tools |
|---|---|
| Data | Python, pandas, OpenF1, Jolpica, FastF1, Parquet, DuckDB, dbt |
| Modelling | scikit-learn |
| Web | Next.js 16, React 19, TypeScript, Tailwind CSS, Recharts, three.js |
| Chatbot | Azure OpenAI (gpt-4.1-mini) |
| Hosting | Azure Container Apps, Blob Storage and Container Registry, Docker |
| CI/CD | GitHub Actions, pytest, Ruff, ESLint |

Azure access uses managed identities and OIDC, so no Azure keys or passwords are stored in the
repo or in GitHub.

## Run it locally

You need Node.js 22 and Python 3.12, the versions CI uses.

```bash
git clone https://github.com/Thespaceblade/F1-Corner-Analysis.git
cd F1-Corner-Analysis
npm install
npm run dev
```

Open http://localhost:3000. The Season, Teams, Drivers and Analysis pages work straight away
from caches in the repo. The circuit pages also need session data. To fetch one weekend
(this example is round 23 of 2026, Abu Dhabi) from the public APIs:

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r scripts/requirements/requirements-pipeline.txt
python scripts/data_fetching/backfill_seasons.py --years 2026 --rounds 23 --source openf1
```

If you have access to the project's storage account, you can pull the full dataset with the
Azure CLI instead:

```bash
az login
AZURE_STORAGE_ACCOUNT=f1cornerdata17975 npm run data:pull
echo "DATA_SOURCE=parquet" >> .env.local
```

The chatbot needs `AZURE_OPENAI_ENDPOINT` and `AZURE_OPENAI_DEPLOYMENT` in `.env.local`, plus
an `az login` account with the "Cognitive Services OpenAI User" role on that resource. The rest
of the site works without it. All data settings are listed in
[scripts/etl/README.md](scripts/etl/README.md#app-settings).

### Common commands

| Command | What it does |
|---|---|
| `npm run lint && npm run typecheck && npm run test:js` | Check the web code |
| `python -m pytest tests/python` | Test the pipeline, analytics and dbt models |
| `npm run chat:try -- "Who won Monza?"` | Ask the chatbot from the terminal with the live model |
| `npm run data:gold` | Build and test the gold tables from `data/silver` |
| `python -m scripts.analytics.build_analytics` | Rebuild the Analysis page data |

The dbt commands and tests also need
`pip install -r scripts/requirements/requirements-dbt.txt`.

## Repo layout

```
app/                 Pages and API routes
components/          React components
lib/                 Data loading, chatbot logic and shared utilities
scripts/
  data_fetching/     Season backfill and weekly ingest
  fastf1_pipeline/   Telemetry processing and corner detection
  etl/               Bronze, silver and gold storage
  analytics/         Corner comparisons, tyre wear and pace model
  tracks/            Track map builder
  validation/        Data checks
transform/           dbt project (silver to gold)
infra/               Azure setup scripts
tests/               Pipeline, dbt and web tests
public/              Track maps, images and site caches
reports/             Latest data verification report
```

## More documentation

- [Storage layers and data commands](scripts/etl/README.md)
- [dbt models and tests](transform/README.md)
- [Analytics methods and results](scripts/analytics/README.md)
- [Azure hosting and deploys](infra/README.md)
- [Latest data verification report](reports/data-verification.md)

## Known limits

- Car telemetry is sampled only a few times a second, so gaps under about 2 km/h at a single
  corner are within noise. Season averages are steadier.
- Practice sessions can't be viewed on the site. Each driver's best practice lap on each tyre
  is stored, only as an input to the qualifying pace model.
- OpenF1 no longer returns laps for 2025 Baku qualifying, so that session still uses an older
  version of the corner detection.

## Credits

Data comes from [OpenF1](https://openf1.org), [Jolpica](https://github.com/jolpica/jolpica-f1)
and [FastF1](https://github.com/theOehrly/Fast-F1). Official corner positions come from
MultiViewer. This is an unofficial project with no connection to Formula 1 or the FIA.

Released under the [MIT License](LICENSE).
