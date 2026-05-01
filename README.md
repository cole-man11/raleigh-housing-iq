# Raleigh Housing IQ

A personal real estate intelligence tool for the Triangle market. Ingests Redfin listing data, computes signals, and surfaces one prioritised alert per property — with a composite opportunity score, a feedback loop, and a metrics dashboard.

Built as a full-stack data product across five phases: ingestion pipeline → ML model → alert API → React feed → feedback loop.

---

## What It Does

- **Ingests** weekly Redfin listing exports (active + sold) via a file-drop watchdog
- **Trains** a Gradient Boosting Regressor on sold comps to predict fair market value
- **Fires three signals** per listing: undervalued, stale listing, price drop momentum
- **Combines** them into one composite opportunity score per property
- **Surfaces** alerts in a React feed with Save / Dismiss / Flag feedback
- **Tracks** signal performance on a metrics dashboard — flags when thresholds need tuning

---

## Stack

| Layer | Technology |
|---|---|
| API | Python 3.11 · FastAPI · psycopg2 |
| Storage | PostgreSQL 15 |
| Cache | Redis 7 |
| ML | scikit-learn (GradientBoostingRegressor) |
| LLM (optional) | Claude Haiku via Anthropic SDK |
| Frontend | React 18 · Vite · TailwindCSS · React Query |
| Orchestration | Docker Compose · watchdog |

---

## Quick Start

### 1. Prerequisites
- [Docker Desktop](https://www.docker.com/products/docker-desktop/) running
- A Redfin data export (see below)

### 2. Clone and configure
```bash
git clone https://github.com/YOUR_USERNAME/raleigh-housing-iq.git
cd raleigh-housing-iq
cp .env.example .env
```

Edit `.env` — the defaults work for local Docker. Add your `ANTHROPIC_API_KEY` if you want Claude-generated alert explanations (optional).

### 3. Start the stack
```bash
docker compose up --build
```

Wait for `Application startup complete` in the logs (~2 minutes first run).

### 4. Get Redfin data

**Active listings** (for signal generation):
1. Go to [redfin.com](https://redfin.com) → search Raleigh, NC → For Sale → Houses
2. Switch to list view → click **Download All**
3. Drop the CSV into `data/raw/`
4. The watchdog detects it and runs the pipeline automatically

**Sold listings** (for model training):
1. Same search → filter to **Sold** (last 12 months) → Download All
2. Drop into `data/raw/`
3. Trigger the pipeline manually (see below)

### 5. Train the model
```bash
docker compose exec app python scripts/train_model.py
docker compose exec app curl -X POST http://localhost:8000/model/reload
```

### 6. Open the app
- **Feed:** http://localhost:3000
- **Metrics:** http://localhost:3000/metrics

---

## Manual Pipeline Trigger

The watchdog fires automatically on new file drops. To trigger manually:

```bash
curl -X POST "http://localhost:8000/pipeline/run?source_file=/data/raw/YOUR_FILE.csv"
```

---

## Project Structure

```
├── app/                    # FastAPI application
│   ├── modules/
│   │   ├── ingestion/      # CSV reader, dedup, raw schema
│   │   ├── etl/            # Validate, normalise, derive fields
│   │   ├── features/       # Materialized view refresh, listing features
│   │   ├── signal/         # Composite opportunity score (v2)
│   │   └── alert/          # Alert generation + Claude explanations
│   ├── api/routes/         # /alerts /listing /feedback /metrics /health
│   ├── db/migrations/      # SQL schema files (run on startup)
│   ├── scripts/            # Model training script
│   └── main.py             # Entrypoint: FastAPI + watchdog
├── frontend/               # React + Vite + Tailwind
├── models/                 # Trained model artifacts (.pkl)
├── data/
│   ├── raw/                # Drop Redfin exports here (gitignored)
│   └── processed/
├── docs/
│   ├── spec.md             # Full technical spec with decisions log
│   └── scoring-guide.md    # How the scoring model works and why
├── Retro/                  # Phase-by-phase build retrospectives
└── docker-compose.yml
```

---

## Scoring Model

The product computes a **composite opportunity score** per listing combining two dimensions:

- **Value** — model-predicted fair value vs. list price (MAPE-gated: only contributes when model error < 15%)
- **Urgency** — stale listing DOM vs. zip median, or price drop momentum

See [`docs/scoring-guide.md`](docs/scoring-guide.md) for the full methodology including formulas, threshold rationale, and the MAPE quality gate.

---

## Data & ToS Notes

- **Redfin data** is not included in this repo. Download your own export from [redfin.com](https://redfin.com). Redfin's terms allow personal use; redistribution is restricted.
- **No listing data is committed to this repository.** The `.gitignore` excludes all CSV, TSV, and Parquet files.
- **The trained model** (`models/price_model.pkl`) contains only mathematical weights — no listing data, no PII.
- **Your `.env` file** is gitignored. Never commit it.

---

## Environment Variables

| Variable | Required | Description |
|---|---|---|
| `POSTGRES_URL` | Yes | PostgreSQL connection string |
| `REDIS_URL` | Yes | Redis connection string |
| `ANTHROPIC_API_KEY` | No | Enables Claude alert explanations |
| `SIGNAL_SCORE_THRESHOLD_UNDERVALUED` | No | Undervalued gap minimum (default 0.07) |
| `SIGNAL_SCORE_THRESHOLD_STALE_DOM_MULTIPLIER` | No | Stale listing DOM multiplier (default 1.75) |

---

## Weekly Workflow

1. Download new Redfin active + sold CSVs → drop into `data/raw/`
2. Pipeline fires automatically for active listings
3. If sold data added: retrain model → reload
4. Check `/metrics` after a week of use to review signal quality

---

## Build Phases

| Phase | What was built |
|---|---|
| 1 | Data ingestion, ETL pipeline, zip-level feature store |
| 2 | GBR price model, three raw signals |
| 3 | Alert service, FastAPI endpoints |
| 4 | React feed, real data validation, MAPE quality gate |
| 5 | Composite opportunity score, feedback loop, metrics dashboard |

Full retrospectives in [`Retro/`](Retro/).
