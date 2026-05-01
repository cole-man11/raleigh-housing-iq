# Raleigh Housing IQ — Phase 1 Retro
**Date:** 2026-04-30  
**Phase:** 1 of 5 — Data Foundation  
**Audience:** Non-technical

---

## What Phase 1 Was About

Before this project can tell you "this house is priced 10% below what it should be," it needs to understand the market. Phase 1 was entirely about building that understanding — ingesting real listing data, cleaning it up, and computing the neighborhood-level benchmarks that every signal and alert will compare against.

No alerts yet. No model yet. Just a clean, reliable data foundation that the rest of the product sits on.

---

## What We Built

Think of Phase 1 as building three things in sequence:

### 1. A data loader
We built a system that reads Raleigh-area housing data from a file (downloaded from Redfin's public data center) and stores it in a structured database. Every listing gets a record — address, price, bedrooms, days on market, status (active or sold), and so on.

Every time a new weekly file is dropped into a folder, the system detects it automatically and kicks off the full process. No button to press. No manual step.

### 2. A cleaning pipeline
Raw data from Redfin is messy. Prices come in as "$489,000" instead of a number. Some fields are missing. Some listings are duplicates. The cleaning pipeline (called ETL — Extract, Transform, Load) normalises all of this into consistent, queryable data.

It also tracks price changes over time. If a listing was $450k last week and $430k this week, that drop gets recorded. This is the foundation of the "seller showing urgency" signal that comes in Phase 2.

### 3. A neighbourhood benchmark store
Once listings are cleaned, the system computes averages and medians for each zip code — things like "the typical home in 27605 sells for $247 per square foot" and "listings in 27608 typically sit on the market for 49 days." These benchmarks are what the system will use to judge whether any individual listing looks unusual.

---

## Why It Matters

Every signal in this product is a comparison — a listing compared to its neighbourhood. Without reliable benchmarks, you can't say a listing is undervalued or stale. Phase 1 is what makes those comparisons possible.

---

## How You Can See It Working

The system exposes a simple status page at `http://localhost:8000/health`. After Phase 1 ran successfully with test data, it reported:

- **10 active listings** loaded and processed
- **10 listings with features computed** (each compared against their zip code)
- **Last pipeline run:** complete, 15 rows ingested, 15 processed

That means the data is in, the benchmarks are computed, and the system is ready for the model.

---

## What Went Wrong and What We Learned

We hit four bugs during Phase 1. None were design problems — all were implementation details. They're documented in full in the technical spec. The plain-English version:

**Bug 1 — Database transaction conflict**
The system tried to refresh its neighbourhood benchmarks inside a database "transaction" (a bundle of operations that either all succeed or all fail together). Postgres doesn't allow certain refresh operations inside a transaction. We fixed this by running the refresh step outside the transaction bundle.

**Bug 2 — Number type mismatch**
When calculating how far a listing's price-per-sqft deviates from its zip median, we hit a PostgreSQL quirk: one statistical function returns a slightly different number type than expected, and the rounding function we used only accepts one specific type. Fixed with an explicit type cast.

**Bug 3 — Column misalignment in the data file**
The test data file we created had two extra columns in each row compared to the header. This caused the database to read the wrong values into the wrong fields — the "state" column was receiving price data ($489,000 instead of NC). This took the most debugging time because the pipeline reported "success" with 0 rows ingested rather than throwing an error. Fixed by adding a flag that forces the file reader to respect column order, and rewriting the test file cleanly.

**Bug 4 — Silent failures are the hardest bugs**
The pattern across all four bugs: each one looked like success from the outside. The pipeline ran, returned no errors, and reported zero rows processed. We only found the root cause by adding explicit diagnostic logging — making the system tell us exactly what it was seeing at each step. Going forward, every new module starts with logging before logic.

---

## What Phase 2 Will Do

Phase 2 trains a price prediction model on the sold listings we now have in the database. Once the model is trained, it gets applied to every active listing — and the three signals start firing:

- **Undervalued** — model says the listing is worth more than its asking price
- **Price drop momentum** — listing has dropped in price multiple times in a short window
- **Stale listing** — listing has been sitting significantly longer than comparable homes in its zip

At the end of Phase 2, running `GET /alerts` will return actual alert candidates — no explanations yet, no UI yet, but the signal logic will be live.
