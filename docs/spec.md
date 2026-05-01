# Raleigh Housing IQ — Technical Product Spec
**Version:** 1.2  
**Date:** 2026-04-30  
**Status:** Active

---

## 1. Problem & Goal

Homebuyers in Raleigh rely on listing platforms (Zillow, Redfin) that optimize for browsing, not decisions. There is no system that converts listing data into clear, actionable alerts with justification.

**Product goal:** Ingest housing data, compute signals, and surface prioritized alerts with explanations. Support feedback and iteration over time.

**Primary uses:**
- Personal: evaluate Triangle-area listings during an active home search
- Portfolio: demonstrate end-to-end data product architecture and judgment

**Goal tiebreaker:** When a design choice conflicts between personal utility and portfolio presentation, personal utility wins. Signal accuracy and data quality are non-negotiable; architectural elegance is documented, not performed. See ADR-004.

---

## 2. Technical Decisions

| Decision | Choice | Rationale |
|---|---|---|
| Data source | Redfin Data Center CSV + Kaggle NC supplement | Free, real Triangle market data; Kaggle NC pads training volume for regression model |
| Price history | Snapshot diffing (build-your-own) | Redfin bulk CSV has no per-listing price change events. Weekly ETL compares current price to stored value; decreases written to `raw.price_history`. `price_drop_momentum` is a week-2+ signal by design. |
| Application architecture | Modular monolith | One FastAPI app, internal modules with clean boundaries. No inter-service network hops. Justified by weekly data cadence and solo development. See ADR-001. |
| Event bus | Removed | Redis Streams dropped. Weekly batch data does not justify pub/sub complexity. Internal pipeline is sequential function calls. See ADR-001. |
| Pipeline trigger | File-drop watcher (watchdog) | Ingestion fires when a new CSV lands in `data/raw/` — honest about actual data cadence. See ADR-003. |
| Redis | Cache only | Retained for `GET /alerts` response caching (5-min TTL). No Streams, no consumer groups. |
| Primary storage | Postgres 15 | Single DB, four schemas: `raw`, `processed`, `features`, `signals`/`feedback`. |
| ML framework | scikit-learn (GradientBoostingRegressor) | Sufficient for tabular price regression. Interpretable feature importances. |
| Model training split | Time-based, sold-only zip aggregates | Random split leaks future data. Zip aggregates computed from sold comps only, lagged before cutoff. See ADR-002. |
| LLM | claude-haiku-4-5 via Anthropic SDK | Fast, cheap (~$0.006/day at 100 alerts). Prompt caching on system prompt. |
| API framework | FastAPI | Async, auto-docs, Pydantic validation |
| Frontend | React + Vite + TailwindCSS | Sufficient for alert feed UI |
| Deployment | Docker Compose (local), cloud-portable | 4 containers: postgres, redis, app, frontend |
| Phase 5 feedback loop | Metrics + threshold tuning via env vars | Feedback is behavioral, not ground truth. Thresholds tunable without code changes. Outcome-based retraining is Phase 6+. |

---

## 3. System Architecture

Single deployable app with internal module boundaries. Pipeline runs sequentially within the process on file-drop trigger.

```
[data/raw/redfin_*.tsv]          [data/raw/kaggle_nc.csv]
         │                                │
         │ watchdog detects new file      │ one-time load (training only)
         ▼                                ▼
┌──────────────────────────────────────────────────────┐
│  Housing IQ App  (FastAPI + watchdog + APScheduler)  │
│                                                      │
│  ┌─────────────┐                                     │
│  │  Ingestion   │  Reads CSV, deduplicates,          │
│  │  Module      │  writes raw.listings +             │
│  │              │  raw.price_history (on drop)       │
│  └──────┬──────┘                                     │
│         │ internal fn call                           │
│         ▼                                            │
│  ┌─────────────┐                                     │
│  │  ETL Module  │  Validates, normalizes,            │
│  │              │  derives fields, upserts           │
│  │              │  processed.listings                │
│  └──────┬──────┘                                     │
│         │                                            │
│         ▼                                            │
│  ┌─────────────┐                                     │
│  │  Feature     │  Refreshes zip_aggregates          │
│  │  Module      │  mat views, computes               │
│  │              │  listing_features                  │
│  └──────┬──────┘                                     │
│         │                                            │
│         ▼                                            │
│  ┌─────────────┐   [models/price_model.pkl]          │
│  │  Signal      │  Loads GBR model, runs 3 signals   │
│  │  Module      │  → undervalued, drop_momentum,     │
│  │              │    stale_listing                   │
│  └──────┬──────┘                                     │
│         │                                            │
│         ▼                                            │
│  ┌─────────────┐                                     │
│  │  Alert       │  Converts signals → alerts,        │
│  │  Module      │  calls Claude for explanations     │
│  └──────┬──────┘                                     │
│         │                                            │
│  ┌──────▼──────┐   Redis (cache)                     │
│  │  API Layer   │◀──────────────                     │
│  │  (FastAPI)   │  /alerts, /listing/{id}            │
│  │              │  /feedback, /metrics, /health      │
│  └─────────────┘                                     │
└──────────────────────────────────────────────────────┘
         │
         ▼
  [React Frontend]


[notebooks/02_model_training.ipynb]
  → trains GBR offline on sold listings
  → serializes to models/price_model.pkl
  → app loads on startup
```

---

## 4. Data Sources

### Primary: Redfin Data Center
- **URL:** redfin.com/news/data-center → Metro/Zip download, Raleigh-Durham MSA
- **Format:** TSV, ~30 fields per listing
- **Key fields:** address, city, zip, price, sqft, beds, baths, lot_sqft, year_built, days_on_market, status, sold_date, lat, lon
- **Cadence:** Drop new file weekly into `data/raw/`; watchdog triggers pipeline

### Supplement: Kaggle NC Housing Dataset (training only)
- **Source:** "USA Real Estate Dataset" on Kaggle, filtered to NC
- **Use:** Pads GBR training volume — more sold comps = better price model
- **Ingestion:** One-time load, `source = 'kaggle'`; excluded from active signal pipeline via `WHERE source = 'redfin'`

### Price History Strategy
Redfin bulk CSV has no per-listing price change events. Build history organically:

1. On each ingestion run, compare incoming `price` to `processed.listings.price` for matching `id`
2. If price decreased: insert row into `raw.price_history`, increment `price_drop_count`, update `last_price_drop_at`
3. `price_drop_momentum` signal requires ≥2 weeks of snapshot history to fire — documented behavior, not a bug

---

## 5. Database Schema

### `raw` schema

```sql
CREATE TABLE raw.listings (
  id              TEXT PRIMARY KEY,
  source          TEXT NOT NULL,          -- 'redfin' | 'kaggle'
  raw_data        JSONB NOT NULL,
  ingested_at     TIMESTAMPTZ DEFAULT NOW()
);

CREATE TABLE raw.price_history (
  id              SERIAL PRIMARY KEY,
  listing_id      TEXT REFERENCES raw.listings(id),
  price           INTEGER NOT NULL,
  recorded_at     TIMESTAMPTZ NOT NULL,   -- timestamp of the CSV snapshot
  detected_at     TIMESTAMPTZ DEFAULT NOW()
);

-- Pipeline run log (replaces event stream for auditability)
CREATE TABLE raw.pipeline_runs (
  id              SERIAL PRIMARY KEY,
  trigger         TEXT NOT NULL,          -- 'file_drop' | 'manual'
  source_file     TEXT,
  started_at      TIMESTAMPTZ NOT NULL,
  completed_at    TIMESTAMPTZ,
  rows_ingested   INTEGER,
  rows_processed  INTEGER,
  signals_fired   INTEGER,
  alerts_created  INTEGER,
  status          TEXT DEFAULT 'running'  -- 'running' | 'complete' | 'failed'
);
```

### `processed` schema

```sql
CREATE TABLE processed.listings (
  id                      TEXT PRIMARY KEY,
  address                 TEXT,
  city                    TEXT,
  zip_code                TEXT,
  price                   INTEGER,
  sqft                    INTEGER,
  beds                    SMALLINT,
  baths                   NUMERIC(3,1),
  lot_sqft                INTEGER,
  year_built              SMALLINT,
  price_per_sqft          NUMERIC(10,2),
  days_on_market          INTEGER,
  status                  TEXT,           -- 'active' | 'pending' | 'sold'
  sold_price              INTEGER,        -- populated for sold listings (model training)
  lat                     NUMERIC(9,6),
  lon                     NUMERIC(9,6),
  price_drop_count        SMALLINT DEFAULT 0,
  last_price_drop_at      TIMESTAMPTZ,
  source                  TEXT,
  processed_at            TIMESTAMPTZ DEFAULT NOW(),
  updated_at              TIMESTAMPTZ DEFAULT NOW()
);
```

### `features` schema

Two separate materialized views — one for serving, one for model training — to prevent training data leakage.

```sql
-- SERVING: active listings, used for stale_listing signal and listing_features
CREATE MATERIALIZED VIEW features.zip_aggregates_active AS
SELECT
  zip_code,
  COUNT(*)                                                        AS listing_count,
  AVG(price_per_sqft)                                            AS avg_price_per_sqft,
  PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY price_per_sqft)   AS median_price_per_sqft,
  STDDEV(price_per_sqft)                                         AS stddev_price_per_sqft,
  AVG(days_on_market)                                            AS avg_dom,
  PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY days_on_market)   AS median_dom
FROM processed.listings
WHERE status = 'active'
GROUP BY zip_code;

-- TRAINING: sold comps only, used in model training notebook
-- Lagged: only includes listings sold > 30 days ago to avoid lookahead
CREATE MATERIALIZED VIEW features.zip_aggregates_sold AS
SELECT
  zip_code,
  COUNT(*)                                                        AS sold_count,
  AVG(sold_price / NULLIF(sqft, 0))                             AS avg_sold_ppsf,
  PERCENTILE_CONT(0.5) WITHIN GROUP
    (ORDER BY sold_price / NULLIF(sqft, 0))                     AS median_sold_ppsf,
  STDDEV(sold_price / NULLIF(sqft, 0))                          AS stddev_sold_ppsf
FROM processed.listings
WHERE status = 'sold'
  AND sold_price IS NOT NULL
  AND sqft > 0
  AND updated_at < NOW() - INTERVAL '30 days'
GROUP BY zip_code;

CREATE TABLE features.listing_features (
  listing_id                  TEXT PRIMARY KEY,
  price_per_sqft              NUMERIC(10,2),
  zip_avg_price_per_sqft      NUMERIC(10,2),   -- from zip_aggregates_active
  zip_median_price_per_sqft   NUMERIC(10,2),
  zip_avg_dom                 NUMERIC(10,2),
  zip_median_dom              NUMERIC(10,2),
  price_vs_zip_pct            NUMERIC(6,3),    -- (ppsf - zip_avg) / zip_avg
  dom_vs_zip_pct              NUMERIC(6,3),
  price_drop_count            SMALLINT,
  days_since_last_drop        INTEGER,
  computed_at                 TIMESTAMPTZ DEFAULT NOW()
);
```

### `signals` schema

```sql
CREATE TABLE signals.signals (
  id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  listing_id      TEXT NOT NULL,
  signal_type     TEXT NOT NULL,   -- 'undervalued' | 'price_drop_momentum' | 'stale_listing'
  score           NUMERIC(5,3),    -- 0.0–1.0
  metadata        JSONB,
  created_at      TIMESTAMPTZ DEFAULT NOW()
);

CREATE TABLE signals.alerts (
  id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  listing_id      TEXT NOT NULL,
  signal_id       UUID REFERENCES signals.signals(id),
  headline        TEXT NOT NULL,
  recommendation  TEXT NOT NULL,
  explanation     TEXT,            -- Claude-generated
  is_active       BOOLEAN DEFAULT TRUE,
  created_at      TIMESTAMPTZ DEFAULT NOW()
);
```

### `feedback` schema

```sql
CREATE TABLE feedback.actions (
  id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  alert_id        UUID REFERENCES signals.alerts(id),
  action          TEXT NOT NULL,   -- 'save' | 'dismiss' | 'negative'
  note            TEXT,
  created_at      TIMESTAMPTZ DEFAULT NOW()
);

CREATE VIEW feedback.signal_performance AS
SELECT
  s.signal_type,
  COUNT(*)                                                           AS total_alerts,
  COUNT(*) FILTER (WHERE f.action = 'save')                        AS saves,
  COUNT(*) FILTER (WHERE f.action = 'dismiss')                     AS dismisses,
  COUNT(*) FILTER (WHERE f.action = 'negative')                    AS negatives,
  ROUND(100.0 * COUNT(*) FILTER (WHERE f.action = 'negative')
        / NULLIF(COUNT(*), 0), 1)                                  AS negative_rate_pct
FROM signals.alerts a
JOIN signals.signals s ON s.id = a.signal_id
LEFT JOIN feedback.actions f ON f.alert_id = a.id
GROUP BY s.signal_type;
```

---

## 6. Pipeline Design

### Trigger: File-drop watcher

```python
from watchdog.observers import Observer
from watchdog.events import FileSystemEventHandler

class DataDropHandler(FileSystemEventHandler):
    def on_created(self, event):
        if event.src_path.endswith(('.tsv', '.csv')):
            run_pipeline(source_file=event.src_path, trigger='file_drop')

# Watches data/raw/ — pipeline fires when new Redfin TSV is dropped
```

Manual re-run: `POST /pipeline/run` (dev convenience, never called from UI).

### Pipeline steps (sequential, single process)

1. **Ingest** — read CSV/TSV, deduplicate on `id`, write new rows to `raw.listings`, record run in `raw.pipeline_runs`
2. **Price change detection** — compare incoming price to `processed.listings.price`; on decrease write `raw.price_history`, increment `price_drop_count`
3. **ETL** — validate schema (Pydantic), normalize fields, compute `price_per_sqft`, upsert `processed.listings`
4. **Feature refresh** — `REFRESH MATERIALIZED VIEW features.zip_aggregates_active`, then compute `features.listing_features` for all active listings
5. **Signal run** — load `models/price_model.pkl`, evaluate all 3 signals against active listings
6. **Alert generation** — for each new signal, generate alert + call Claude for explanation, write `signals.alerts`
7. **Cache invalidation** — flush Redis cache key for `/alerts`
8. **Pipeline log** — update `raw.pipeline_runs` with counts and `status = 'complete'`

---

## 7. Signal Definitions

### Signal 1: Undervalued

**Model:** GradientBoostingRegressor. Trained offline in `notebooks/02_model_training.ipynb`, serialized to `models/price_model.pkl`, loaded at app startup.

```
Training features (no leakage — see ADR-002):
  sqft, beds, baths, lot_sqft, year_built,
  zip_code (OrdinalEncoder),
  zip_median_sold_ppsf     ← from features.zip_aggregates_sold (sold comps, lagged)

Explicitly excluded:
  days_on_market           ← zero for new listings; correlated with sale price in training data
  price_per_sqft           ← directly encodes the target
  status                   ← all training rows are 'sold' by definition

Target: sold_price

Train/test split: time-based
  Train: sold_date < (max_date - 90 days)
  Test:  sold_date >= (max_date - 90 days)

Signal fires when:
  (predicted_price - list_price) / predicted_price > UNDERVALUED_THRESHOLD (default 0.07)

Score: (predicted - list_price) / predicted  [capped at 0.30]
```

**Headline:** `"Likely undervalued by {low}–{high}%"` (score ± 3%)
**Recommendation:** `"Schedule a showing — comparable sales suggest room before price corrects"`
**Retrain trigger:** MAPE > 12% on monthly held-out eval

---

### Signal 2: Price Drop Momentum

**Method:** Rule-based on `raw.price_history`.

```
Fires when ALL:
  price_drop_count >= 2
  last two drops within 30 days
  total reduction > 3% vs first price_history row for this listing

Score: min(price_drop_count / 5, 1.0)
```

**Headline:** `"{n} price drops in {days} days — seller showing urgency"`
**Recommendation:** `"Strong negotiating position — consider offering below current ask"`
**Note:** Requires ≥2 weekly snapshots to fire. Expected behavior.

---

### Signal 3: Stale Listing

**Method:** Rule-based on DOM vs zip median (from `features.zip_aggregates_active`).

```
Fires when ALL:
  status = 'active'
  days_on_market > (zip_median_dom * STALE_DOM_MULTIPLIER)  (default 1.75)

Score: min((dom - zip_median_dom) / zip_median_dom, 1.0)
```

**Headline:** `"{dom} days on market vs. {zip_median:.0f} median for {zip} — leverage opportunity"`
**Recommendation:** `"Seller likely motivated — test with an offer at or below ask"`

---

## 8. Alert Service & LLM Integration

```python
import anthropic

client = anthropic.Anthropic()

SYSTEM_PROMPT = """You write brief, factual explanations for real estate alerts.
Output exactly 2-3 sentences. Be specific and use the numbers provided.
Do not give financial advice. Do not invent facts not in the input."""

def generate_explanation(signal_type: str, features: dict) -> str:
    response = client.messages.create(
        model="claude-haiku-4-5-20251001",
        max_tokens=150,
        system=[{
            "type": "text",
            "text": SYSTEM_PROMPT,
            "cache_control": {"type": "ephemeral"}
        }],
        messages=[{"role": "user", "content": _build_prompt(signal_type, features)}]
    )
    return response.content[0].text

def _build_prompt(signal_type: str, f: dict) -> str:
    if signal_type == "undervalued":
        return (
            f"Signal: undervalued listing\n"
            f"List price: ${f['price']:,}\n"
            f"Model fair value estimate: ${f['predicted_price']:,}\n"
            f"Discount vs fair value: {f['score']*100:.1f}%\n"
            f"ZIP {f['zip_code']} median sold $/sqft: ${f['zip_median_sold_ppsf']:.0f}\n"
            f"This listing: ${f['price_per_sqft']:.0f}/sqft\n"
            f"Beds/baths/sqft: {f['beds']}bd/{f['baths']}ba/{f['sqft']:,}sqft\n"
            f"Explain in 2-3 sentences why this listing warrants attention."
        )
    if signal_type == "price_drop_momentum":
        return (
            f"Signal: price drop momentum\n"
            f"Current price: ${f['price']:,}\n"
            f"Price drops: {f['price_drop_count']} drops over {f['days_since_first_drop']} days\n"
            f"Total reduction: {f['total_drop_pct']:.1f}% from original ask\n"
            f"ZIP {f['zip_code']} median DOM: {f['zip_median_dom']:.0f} days\n"
            f"Explain in 2-3 sentences what this pattern suggests about seller motivation."
        )
    if signal_type == "stale_listing":
        return (
            f"Signal: stale listing\n"
            f"Days on market: {f['days_on_market']}\n"
            f"ZIP {f['zip_code']} median DOM: {f['zip_median_dom']:.0f}\n"
            f"DOM vs median: +{f['dom_vs_zip_pct']*100:.0f}%\n"
            f"List price: ${f['price']:,} at ${f['price_per_sqft']:.0f}/sqft\n"
            f"Explain in 2-3 sentences what this suggests about negotiating position."
        )
```

**Cost:** ~$0.006/day at 100 alerts. System prompt cached across batch — ~90% cache hit rate.

---

## 9. API Contract

### `GET /alerts`
**Query params:** `zip_code`, `signal_type`, `limit` (default 20), `offset`
**Cache:** Redis, 5-min TTL, invalidated on pipeline completion

**Response:**
```json
{
  "alerts": [{
    "alert_id": "uuid",
    "listing": {
      "id": "string",
      "address": "string",
      "zip_code": "string",
      "price": 425000,
      "sqft": 1850,
      "beds": 3,
      "baths": 2.0,
      "days_on_market": 47,
      "price_per_sqft": 229.73
    },
    "signal_type": "undervalued",
    "score": 0.11,
    "headline": "Likely undervalued by 9–13%",
    "recommendation": "Schedule a showing — comparable sales suggest room before price corrects",
    "explanation": "string",
    "created_at": "2026-04-30T12:00:00Z"
  }],
  "total": 142,
  "limit": 20,
  "offset": 0
}
```

### `GET /listing/{id}`
Returns listing detail + all signals and alerts for that listing.

### `POST /feedback`
**Body:** `{ "alert_id": "uuid", "action": "save"|"dismiss"|"negative", "note": "optional" }`
**Response:** `{ "status": "ok" }`

### `GET /metrics`
Returns `feedback.signal_performance` view. Used for Phase 5 threshold review.

### `GET /health`
Returns app status + last pipeline run timestamp + row counts.

### `POST /pipeline/run` *(dev only)*
Manually triggers full pipeline. Accepts optional `source_file` body param.

---

## 10. Frontend (React Alert Feed)

Single-page alert feed. No search, map, or mortgage tools in v1.

**Components:**
- `AlertCard` — headline, address, price, signal badge, score bar, recommendation, explanation (expand/collapse)
- `FeedbackButtons` — Save / Dismiss / Flag
- `FilterBar` — zip_code, signal_type
- `StatsBar` — total active alerts, last pipeline run timestamp

**State:** React Query, auto-refetch every 5 minutes.

---

## 11. Docker Compose

4 containers. Down from 7.

```yaml
services:
  postgres:
    image: postgres:15
    environment:
      POSTGRES_DB: housing_iq
      POSTGRES_USER: housing
      POSTGRES_PASSWORD: housing
    ports: ["5432:5432"]
    volumes: [postgres_data:/var/lib/postgresql/data]

  redis:
    image: redis:7-alpine
    ports: ["6379:6379"]
    # Cache only — no streams, no consumer groups

  app:
    build: ./app
    ports: ["8000:8000"]
    env_file: .env
    depends_on: [postgres, redis]
    volumes:
      - "./data:/data"       # watchdog watches data/raw/
      - "./models:/models"   # price_model.pkl loaded at startup

  frontend:
    build: ./frontend
    ports: ["3000:3000"]
    depends_on: [app]

volumes:
  postgres_data:
```

**.env.example:**
```
POSTGRES_URL=postgresql://housing:housing@postgres:5432/housing_iq
REDIS_URL=redis://redis:6379
ANTHROPIC_API_KEY=sk-ant-...
SIGNAL_SCORE_THRESHOLD_UNDERVALUED=0.07
SIGNAL_SCORE_THRESHOLD_STALE_DOM_MULTIPLIER=1.75
```

---

## 12. Repo Structure

```
Raleigh Housing IQ/
├── app/
│   ├── modules/
│   │   ├── ingestion/       ← CSV reader, dedup, raw schema writes
│   │   ├── etl/             ← validate, normalize, derive, upsert processed
│   │   ├── features/        ← mat view refresh, listing_features compute
│   │   ├── signal/          ← GBR model + 3 signal rules
│   │   ├── alert/           ← alert generation + Claude LLM
│   │   └── feedback/        ← feedback storage + metrics query
│   ├── api/
│   │   ├── routes/          ← alerts.py, listings.py, feedback.py, metrics.py
│   │   └── main.py          ← FastAPI app init
│   ├── scheduler/
│   │   └── watcher.py       ← watchdog file observer → pipeline trigger
│   ├── db/
│   │   └── migrations/      ← schema SQL files, run on startup
│   └── main.py              ← entrypoint: starts FastAPI + watchdog
├── frontend/                ← React + Vite + Tailwind
├── models/                  ← price_model.pkl (committed post-training)
├── data/
│   ├── raw/                 ← drop Redfin TSV + Kaggle CSV here
│   └── processed/
├── notebooks/
│   ├── 01_eda.ipynb
│   ├── 02_model_training.ipynb   ← time-split, sold-only zip aggregates
│   └── 03_signal_tuning.ipynb
├── docs/
│   └── spec.md
├── docker-compose.yml
├── .env.example
├── .gitignore
└── CLAUDE.md
```

---

## 13. Phase Milestones

| Phase | Deliverable | Done when |
|---|---|---|
| **1** | Data loaded, ETL pipeline, features populated | `features.zip_aggregates_active` queryable for Triangle zips; price history writing on re-ingest |
| **2** | GBR model trained, all 3 signals generating | Signals firing on 10–30% of active listings; MAPE < 12% on time-split held-out set |
| **3** | Alert service + API live | `GET /alerts` returns alerts with headlines + recommendations; pipeline log in `raw.pipeline_runs` |
| **4** | Claude explanations + React feed | End-to-end demo: drop CSV → alert card with explanation renders in browser |
| **5** | Feedback tracking + threshold tuning | `GET /metrics` live; threshold change documented in decisions log when triggered |

---

## 14. Success Metrics

| Layer | Metric | Target |
|---|---|---|
| System | % of active listings generating ≥1 signal | 15–30% |
| System | Pipeline run time (full refresh) | < 60s |
| Model | MAPE on time-split held-out sold listings | < 12% |
| Model | Undervalued precision vs. eventual sale | > 60% (Phase 6 eval) |
| Product | Alert save rate | > 15% |
| Product | Alert dismiss rate | < 40% |
| Product | Negative feedback rate | < 10% |
| Feedback loop | Threshold adjustment rule | Raise threshold by +0.02 if negative rate > 15% for that signal type for 2 consecutive weeks |

---

## 15. Decisions Log

Structured record of non-obvious choices, reversals, and tradeoffs. Updated when a decision changes.

---

### ADR-001: Modular Monolith over Microservices + Redis Streams
**Date:** 2026-04-30  
**Status:** Accepted

**What changed:** Replaced 6-service microservice architecture + Redis Streams event bus with a single FastAPI application with internal module boundaries.

**Why:** The original spec was designed for high-throughput, independently-scalable services. The actual data source updates weekly. Redis Streams solves producer/consumer decoupling under high event velocity — there is no high velocity here. The operational cost of 6 containers (inter-service networking, consumer group management, distributed debugging, 6 health checks) was estimated at 4–6 additional weeks before first working demo. For a solo project with weekly data cadence, the complexity was purely performance, not capability.

**What was kept:** The module names and boundaries are identical to the original service names. The architecture diagram still tells the same portfolio story. The ADR itself is the portfolio artifact — it demonstrates that the choice was deliberate, not that microservices were too hard to build.

**What was rejected:** Redis Streams, per-service Dockerfiles, inter-service HTTP calls, consumer group offset management.

**Reversibility:** High. If data cadence increases (e.g. real-time MLS feed), each module can be extracted into its own service with a message queue between them. The module boundaries are drawn exactly where service boundaries would be.

---

### ADR-002: Time-Based Train/Test Split + Sold-Only Zip Aggregates
**Date:** 2026-04-30  
**Status:** Accepted

**What changed:** Replaced random train/test split with time-based split. Added a separate `features.zip_aggregates_sold` materialized view for training, distinct from `features.zip_aggregates_active` used for signal serving. Removed `days_on_market` from model training features.

**Why:** Three leakage vectors existed in the original design:

1. **Random split leakage.** With a random split, the model trains on some sold listings while their zip-level aggregates are computed using the full dataset including test listings. The model sees future market conditions during training. A time-based split (train on oldest 80% of sold dates, test on most recent 20%) ensures the model never sees data from after its training cutoff.

2. **Zip aggregate leakage.** The original `features.zip_aggregates` was computed from active listings. During training, this means a listing's own neighborhood context includes that listing's price — circular. The `zip_aggregates_sold` view uses only sold comps, lagged by 30 days, so zip-level features during training reflect market conditions prior to each listing's sale.

3. **`days_on_market` leakage.** DOM correlates with sale price in historical data (lingering listings sell at discount). But for a fresh active listing, DOM = 0–7 days. If the model trains on meaningful DOM values and predicts on near-zero DOM, predictions will systematically skew. DOM is excluded from training features; it's used only in the stale_listing rule-based signal where it's the explicit measurement.

**What was rejected:** Random split (inflates MAPE performance, hides real-world degradation), including DOM in model features, using a single mat view for both training and serving.

---

### ADR-003: File-Drop Trigger over APScheduler Timer
**Date:** 2026-04-30  
**Status:** Accepted

**What changed:** Replaced `APScheduler` running ETL every 10 minutes with a `watchdog` file-system observer that fires the pipeline when a new CSV/TSV is dropped into `data/raw/`.

**Why:** A 10-minute timer running against a weekly-updated data source runs ~1,000 no-op ETL cycles per week. Each cycle checks for new rows, finds none, and exits. This creates misleading "last run" timestamps in `/health`, wastes compute, and obscures real pipeline activity in logs. The actual trigger event — a new file arriving — is directly observable. Wiring the trigger to the event is more honest, cheaper, and produces a cleaner pipeline log in `raw.pipeline_runs`.

**What was kept:** APScheduler is still available as a dependency; it can be used for the monthly model retrain check (MAPE eval) on a genuine time-based schedule.

**What was rejected:** Timer-based polling (mismatched cadence), manual-only triggering (too friction-heavy for weekly use).

---

### ADR-004: Personal Utility as Tiebreaker over Portfolio Presentation
**Date:** 2026-04-30  
**Status:** Accepted

**What changed:** Added explicit tiebreaker rule to Section 1 governing design conflicts between the two stated goals (personal home-search tool vs. portfolio demo piece).

**Why:** Both goals are real, but they pull in opposite directions at specific decision points. Portfolio goals reward architectural elaborateness and visual complexity. Personal utility rewards signal accuracy, data quality, and friction-free weekly use. Without an explicit tiebreaker, these tradeoffs get resolved inconsistently turn-by-turn. ADR-001 and ADR-003 are both examples where portfolio presentation would have kept the more impressive-looking architecture while personal utility demanded the simpler one.

**Rule:** When a design choice conflicts, personal utility wins on: signal logic, model training methodology, data quality, and operational simplicity. Portfolio wins on: documentation quality, module naming, ADR depth, and README clarity. The documentation is the portfolio artifact — not the complexity of the running system.

---

### ADR-005: REFRESH MATERIALIZED VIEW Must Run Outside psycopg2 Transaction
**Date:** 2026-04-30  
**Status:** Accepted — discovered during Phase 1 build

**What happened:** First pipeline run returned HTTP 500. Root cause: `REFRESH MATERIALIZED VIEW CONCURRENTLY` cannot execute inside an open transaction block. psycopg2 opens a transaction implicitly on every connection, so the REFRESH statement failed with `ERROR: REFRESH MATERIALIZED VIEW CONCURRENTLY cannot run inside a transaction block`.

**What changed:** Added `autocommit_cursor()` context manager to `db/connection.py`. This pulls a connection from the pool, sets `autocommit = True`, yields a cursor, then resets `autocommit = False` before returning the connection. The `refresh_zip_aggregates()` function in `features/compute.py` now uses `autocommit_cursor()` instead of the standard `get_cursor()`.

**Why not just remove CONCURRENTLY:** `CONCURRENTLY` was dropped anyway (it requires a pre-existing unique index and is designed for live-query environments with concurrent readers). For a weekly batch pipeline with no concurrent readers, the non-concurrent REFRESH is correct. The autocommit fix was still necessary because even the non-CONCURRENTLY form of REFRESH MATERIALIZED VIEW cannot run inside a transaction.

**What was rejected:** Wrapping each REFRESH in its own `conn.commit()` call (fragile, easy to forget), using a separate DB connection without pooling (wasteful).

---

### ADR-006: PostgreSQL ROUND() Requires NUMERIC — PERCENTILE_CONT Returns double precision
**Date:** 2026-04-30  
**Status:** Accepted — discovered during Phase 1 build

**What happened:** Second pipeline error: `function round(double precision, integer) does not exist`. PostgreSQL's two-argument `ROUND(value, precision)` only accepts `NUMERIC` type, not `double precision`. `PERCENTILE_CONT` always returns `double precision` regardless of the input column type — even when ordering over a `NUMERIC` column. This caused the `dom_vs_zip_pct` calculation to fail because `median_dom` (a `PERCENTILE_CONT` result) is `double precision`, and `INTEGER - double precision` yields `double precision`.

**What changed:** Added explicit `::NUMERIC` casts in `compute_listing_features()` before calling `ROUND()`:
- `ROUND(((l.price_per_sqft - z.avg_price_per_sqft) / z.avg_price_per_sqft)::NUMERIC, 3)`
- `ROUND(((l.days_on_market::NUMERIC - z.median_dom) / z.median_dom)::NUMERIC, 3)`

**Why this matters for Phase 2:** The same pattern will appear anywhere we use `PERCENTILE_CONT` results in arithmetic. All future SQL touching mat view columns should assume `double precision` and cast explicitly.

---

### ADR-007: TSV Column Misalignment — index_col=False Required
**Date:** 2026-04-30  
**Status:** Accepted — discovered during Phase 1 build

**What happened:** Pipeline ran without error but ingested 0 rows across 5 runs. Diagnosis via debug logging revealed the `state` column contained price values (`$489,000`, `$412,000`) instead of `NC`. Root cause: the test TSV had 2 more tab-separated values per data row than the header row. pandas default behavior when data has more columns than the header is to treat the first column(s) as the row index, shifting all remaining values one or more positions to the right relative to the expected column mapping.

**What changed:** Two fixes applied together:
1. `index_col=False` added to `pd.read_csv()` in `ingestion/loader.py` — forces pandas to never treat any column as an index, regardless of column count mismatch.
2. `on_bad_lines='warn'` added — logs malformed rows instead of silently dropping or crashing.
3. Test TSV rewritten with a clean 17-column format, verified to have identical column counts across all rows.

**What was rejected:** Relying on the state filter to catch misaligned data (it caught the symptom, not the cause). Pandas default index inference for TSV files (fragile, silent failures).

**Forward implication:** Real Redfin bulk downloads will have their own column format. The ingestion module detects source format from column names, not column count. Adding `index_col=False` makes the reader robust to any off-by-one misalignment in source files without failing silently.

---

### ADR-008: State Filter Made Defensive with Fallback Logging
**Date:** 2026-04-30  
**Status:** Accepted — discovered during Phase 1 build

**What happened:** The state filter (`STATE OR PROVINCE == "NC"`) was the first line of diagnosis for ADR-007 — it was correctly rejecting all rows because the "state" column was populated with price data. However, a silent filter dropping all rows is worse than no filter: the pipeline logs success with 0 rows, which looks like a configuration issue rather than a data error.

**What changed:** State filter in `_normalise_redfin()` now:
1. Logs a `repr()` sample of actual state values before filtering (visible in app logs on every run)
2. If the filter would drop ALL rows from a non-empty DataFrame, logs a warning and skips the filter rather than proceeding with 0 rows

**Why:** The state filter is defensive programming — all Raleigh-specific Redfin downloads will be NC. If it fires and drops everything, that is always a data alignment bug, not a legitimate filter. Failing loudly and continuing is better than silently ingesting nothing.
