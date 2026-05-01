# Raleigh Housing IQ — Phase 5 Retro
**Date:** 2026-05-01
**Phase:** 5 of 5 — Feedback Loop & Composite Signals
**Audience:** Non-technical

---

## What Phase 5 Was About

Phase 5 closed the loop. It replaced the three independent signals from Phase 2 with one composite verdict per listing, built the metrics dashboard that tracks whether signals are actually useful, and introduced a production-grade data migration pattern that preserves history rather than destroying it.

At the end of Phase 5, the product is complete: it learns from use, surfaces one clear alert per property, and gives you a dashboard to know when the signals need tuning.

---

## What We Built

### Composite opportunity score
The three signals from Phase 2 — undervalued, stale listing, price drop momentum — were restructured from independent outputs into input dimensions feeding one composite score per listing. Two dimensions combine: value (is this priced below fair market?) and urgency (is the seller motivated?). A single score between 0 and 1 determines whether an alert is generated, and the dominant dimension determines the alert type. One listing, one card, one verdict.

The MAPE quality gate from Phase 4 was also improved. Rather than a hard on/off switch, the value dimension now degrades gracefully as model quality worsens — contributing less to the composite score as prediction error increases, and contributing nothing when the model is too noisy to trust.

### Metrics dashboard
A standalone page at `localhost:3000/metrics` showing signal performance broken down by alert type: total alerts generated, save rate, dismiss rate, and flag rate. When any alert type's flag rate exceeds 15%, the dashboard surfaces a recommendation to raise its threshold. Thresholds remain a manual adjustment via environment variables — the product flags the problem, the operator decides the fix.

### Production data migration pattern
Before implementing the composite architecture, the existing signal data presented a design decision: wipe it or preserve it. A production SaaS company can never wipe — customers have acted on that data and it belongs to their history. We implemented a soft-deprecation pattern instead: old alerts were marked with a timestamp (`deprecated_at`) rather than deleted. The feed filters them out so they're invisible to users, but the data is fully preserved and queryable for historical analysis. New composite alerts carry a version number (`schema_version = 2`) that the metrics view uses to keep v1 and v2 feedback separate and comparable.

---

## What Went Wrong and What We Learned

**Four bugs hit in sequence during Phase 5:**

**PostgreSQL can't rename view columns with CREATE OR REPLACE.** The metrics view had a column called `signal_type`. Renaming it to `alert_type` in a `CREATE OR REPLACE VIEW` statement is rejected by PostgreSQL — you must drop the view first and recreate it. The migration was crashing the app on every startup, causing it to restart in a loop for hours. Fixed by dropping the view explicitly before recreating it, and manually dropping it in the running database to unblock the restart cycle.

**Schema version wasn't passed from signals to alerts.** The composite signal runner correctly wrote `schema_version = 2` on signal rows. But the alert generator didn't read or pass that value when creating alert rows — alerts defaulted to version 1. The metrics view filtering on `schema_version = 2` saw nothing. Fixed by reading schema version from the signal row and passing it through to the alert insert.

**The Vite proxy intercepted the `/metrics` frontend route.** React Router handled `/metrics` as a frontend page, but Vite's proxy configuration also matched `/metrics` and forwarded browser requests directly to the backend API. Hard-refreshing the browser at `/metrics` returned raw JSON instead of the React page. Fixed by moving the backend endpoint to `/api/metrics` and updating the proxy to match `/api` as a prefix, leaving `/metrics` entirely to React Router.

**Feedback was hitting v1 alerts.** After implementing the composite architecture, users clicking Save and Flag were still recording feedback against old v1 alerts. The browser had cached the v1 alert feed from before the composite pipeline ran. A hard refresh resolved the immediate issue; the underlying fix was ensuring the `/alerts` API filtered on `deprecated_at IS NULL` so stale cached data was replaced on next load.

**The pattern across all four bugs:** schema changes that look simple on paper have hidden dependencies — view column names, foreign key version inheritance, proxy routing, and cache state. Each one required understanding the full chain from database to API to frontend before the fix was clear.

---

## The Production Data Migration Discussion

The most intellectually significant moment in Phase 5 was a question about whether to wipe existing signal data before migrating to the composite architecture. The honest answer for a personal project is yes — there's almost nothing worth keeping. But for a B2B SaaS product, the answer is never wipe, always version.

The soft-deprecation pattern we implemented — schema versions, `deprecated_at` timestamps, filtered views — is the same pattern used in production systems at scale. It costs almost nothing to implement on a small codebase and builds the habit of treating data as an asset rather than a disposable artifact. Every migration should be additive and reversible. That principle was applied here and is documented in the decisions log.

---

## Where the Product Stands

The product is feature-complete across all five phases. The feed surfaces real Raleigh listings flagged by the stale listing signal. The composite score architecture is in place. The metrics loop is live. Two signals — undervalued and price drop momentum — will activate automatically as more data accumulates over the coming weeks without any code changes.

The next meaningful improvement is data: more sold comps to bring model prediction error below 15%, and weekly Redfin file drops to build price change history. The product gets more useful with each drop.
