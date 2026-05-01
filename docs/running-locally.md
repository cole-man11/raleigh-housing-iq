# Running Raleigh Housing IQ Locally

Step-by-step guide. Every command is copy-pasteable. Every output is shown.

---

## Prerequisites

- Docker Desktop running (check: whale icon in system tray is green)
- A terminal open at the project root: `C:\Users\colew\Raleigh Housing IQ\`

---

## Step 1 — Create your .env file

```powershell
Copy-Item .env.example .env
```

Open `.env` and confirm it looks like this (ANTHROPIC_API_KEY can be blank for Phase 1):

```
POSTGRES_URL=postgresql://housing:housing@postgres:5432/housing_iq
REDIS_URL=redis://redis:6379
ANTHROPIC_API_KEY=
SIGNAL_SCORE_THRESHOLD_UNDERVALUED=0.07
SIGNAL_SCORE_THRESHOLD_STALE_DOM_MULTIPLIER=1.75
```

---

## Step 2 — Build and start

```powershell
docker compose up --build
```

**What you'll see (first run, ~2 minutes to build):**

```
[+] Building ...
 => [app] FROM python:3.11-slim
 => [app] RUN pip install -r requirements.txt
 => [app] COPY . .
...
[+] Running 3/3
 ✔ Container postgres   Started
 ✔ Container redis      Started
 ✔ Container app        Started

app-1       | 2026-04-30 ... INFO main — Starting Raleigh Housing IQ
app-1       | 2026-04-30 ... INFO main — DB pool initialised
app-1       | 2026-04-30 ... INFO db.migrate — Applying migration: 002_raw.sql
app-1       | 2026-04-30 ... INFO db.migrate — Applying migration: 003_processed.sql
app-1       | 2026-04-30 ... INFO db.migrate — Applying migration: 004_features.sql
app-1       | 2026-04-30 ... INFO db.migrate — Applying migration: 005_signals_feedback.sql
app-1       | 2026-04-30 ... INFO main — Migrations complete
app-1       | 2026-04-30 ... INFO scheduler.watcher — File watcher started on: /data/raw
app-1       | 2026-04-30 ... INFO uvicorn — Application startup complete.
app-1       | 2026-04-30 ... INFO uvicorn — Uvicorn running on http://0.0.0.0:8000
```

App is ready when you see `Application startup complete`.

---

## Step 3 — Check health (empty state)

Open a **second terminal** and run:

```powershell
curl.exe http://localhost:8000/health
```

**Expected output:**

```json
{
  "status": "ok",
  "active_listings": 0,
  "listings_with_features": 0,
  "last_pipeline_run": null,
  "timestamp": "2026-04-30T..."
}
```

Zero rows — nothing ingested yet. Good.

---

## Step 4 — Trigger the pipeline with test data

A synthetic test file already exists at `data/raw/test_listings.tsv` (10 active listings + 5 sold comps across Raleigh zip codes).

> **Windows note:** PowerShell's `curl` is an alias for `Invoke-WebRequest` and has different syntax. Use `curl.exe` to call the real curl binary that ships with Windows 11, or just run these from Git Bash.

```powershell
curl.exe -X POST "http://localhost:8000/pipeline/run?source_file=/data/raw/test_listings.tsv"
```

The path `/data/raw/...` is the path *inside* the Docker container — `./data` on your machine maps to `/data` inside the app container.

**Expected output:**

```json
{
  "run_id": 1,
  "status": "complete",
  "rows_ingested": 15,
  "rows_processed": 15
}
```

**In the app logs you'll see:**

```
app-1  | INFO ingestion.loader — Loading file: test_listings.tsv
app-1  | INFO ingestion.loader — Detected source format: redfin (15 rows)
app-1  | INFO ingestion.loader — Ingested 15 rows from test_listings.tsv (0 price drops detected)
app-1  | INFO etl.processor  — Processing 15 raw listings
app-1  | INFO etl.processor  — ETL complete: 15 processed, 0 skipped
app-1  | INFO features.compute — Materialized views refreshed
app-1  | INFO features.compute — Computed features for 10 active listings
app-1  | INFO pipeline      — Pipeline run #1 complete — ingested=15 processed=15
```

---

## Step 5 — Check health again

```powershell
curl.exe http://localhost:8000/health
```

**Expected output:**

```json
{
  "status": "ok",
  "active_listings": 10,
  "listings_with_features": 10,
  "last_pipeline_run": {
    "run_id": 1,
    "status": "complete",
    "started_at": "2026-04-30T...",
    "completed_at": "2026-04-30T...",
    "rows_ingested": 15,
    "rows_processed": 15,
    "source_file": null
  },
  "timestamp": "2026-04-30T..."
}
```

---

## Step 6 — Query the database directly

Open a Postgres shell:

```powershell
docker compose exec postgres psql -U housing -d housing_iq
```

You're now in the `housing_iq=#` prompt. Run these queries:

### See processed listings
```sql
SELECT id, address, zip_code, price, sqft, price_per_sqft, days_on_market, status
FROM processed.listings
ORDER BY status, days_on_market DESC
LIMIT 10;
```

**Expected:**
```
     id      |       address        | zip_code |  price  | sqft | price_per_sqft | days_on_market | status
-------------+----------------------+----------+---------+------+----------------+----------------+--------
 rf-NC-10004 | 507 Brookside Dr     | 27608    |  349000 | 1600 |         218.13 |             91 | active
 rf-NC-10002 | 822 Oberlin Rd       | 27605    |  412000 | 1750 |         235.43 |             67 | active
 rf-NC-10009 | 3010 Wake Forest Rd  | 27609    |  465000 | 1900 |         244.74 |             55 | active
 ...
```

### See zip-level aggregates (the feature store)
```sql
SELECT zip_code, listing_count, ROUND(avg_price_per_sqft,2) AS avg_ppsf,
       ROUND(median_price_per_sqft,2) AS median_ppsf,
       ROUND(median_dom,1) AS median_dom
FROM features.zip_aggregates_active
ORDER BY zip_code;
```

**Expected:**
```
 zip_code | listing_count | avg_ppsf | median_ppsf | median_dom
----------+---------------+----------+-------------+------------
 27603    |             1 |   259.09 |      259.09 |       44.0
 27604    |             2 |   243.89 |      243.89 |       12.5
 27605    |             3 |   237.78 |      235.43 |       12.0
 27608    |             2 |   239.27 |      239.27 |       49.5
 27609    |             1 |   244.74 |      244.74 |       55.0
 27610    |             1 |   213.79 |      213.79 |       29.0
```

### See per-listing features
```sql
SELECT listing_id, price_per_sqft, zip_median_price_per_sqft,
       ROUND(price_vs_zip_pct * 100, 1) AS pct_vs_zip_median,
       dom_vs_zip_pct, price_drop_count
FROM features.listing_features
ORDER BY price_vs_zip_pct;
```

This shows which listings are priced below their zip median — the raw material for the undervalued signal in Phase 2.

### See pipeline run log
```sql
SELECT id, trigger, status, rows_ingested, rows_processed,
       ROUND(EXTRACT(EPOCH FROM (completed_at - started_at)), 2) AS duration_sec
FROM raw.pipeline_runs
ORDER BY started_at DESC;
```

### Exit psql
```sql
\q
```

---

## Step 7 — Simulate a price drop (tests price_history)

Drop a second file with lower prices on two listings:

```powershell
# Copy the test file, edit two prices down
Copy-Item data\raw\test_listings.tsv data\raw\test_listings_week2.tsv
```

Open `data\raw\test_listings_week2.tsv` in any editor and lower the price on NC-10002 from `$412,000` to `$399,000` and NC-10004 from `$349,000` to `$335,000`.

Then trigger:

```powershell
curl.exe -X POST "http://localhost:8000/pipeline/run?source_file=/data/raw/test_listings_week2.tsv"
```

Now check price history in psql:

```sql
SELECT listing_id, price, recorded_at
FROM raw.price_history
ORDER BY recorded_at DESC;
```

**Expected:**
```
  listing_id  |  price  |       recorded_at
--------------+---------+------------------------
 rf-NC-10002  |  399000 | 2026-04-30 ...
 rf-NC-10004  |  335000 | 2026-04-30 ...
```

And confirm the drop counter incremented:

```sql
SELECT id, address, price, price_drop_count, last_price_drop_at
FROM processed.listings
WHERE price_drop_count > 0;
```

---

## Step 8 — Drop real Redfin data (when ready)

1. Go to redfin.com/news/data-center
2. Select **Metro** → **Raleigh, NC** → Download (TSV)
3. Drop the file into `data/raw/`
4. The watchdog auto-fires — watch `docker compose logs -f app`

No manual trigger needed. The pipeline runs within seconds of the file landing.

---

## Useful commands

```powershell
# Tail app logs
docker compose logs -f app

# Restart app only (after code change)
docker compose restart app

# Rebuild after code change
docker compose up --build app

# Stop everything
docker compose down

# Wipe DB and start fresh
docker compose down -v   # -v removes the postgres volume
```
