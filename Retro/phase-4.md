# Raleigh Housing IQ — Phase 4 Retro
**Date:** 2026-05-01
**Phase:** 4 of 5 — Frontend Feed
**Audience:** Non-technical

---

## What Phase 4 Was About

Phase 4 built the interface — the actual product you open in a browser. It reads from the alert API built in Phase 3 and renders a feed of property cards, each with a signal badge, price, headline, recommendation, and feedback buttons. At the end of Phase 4, the product is usable end-to-end: drop a Redfin file, run the pipeline, open a browser, and see flagged listings with reasons attached.

---

## What We Built

### The alert feed
A React application running at `localhost:3000`. Dark-themed, single-page feed of alert cards. Each card shows the property address, price, price-per-sqft, signal type, a score bar, the headline, and the recommendation. Three buttons — Save, Dismiss, Flag — call back to the API and record feedback.

Filtering by zip code and signal type narrows the feed. A stats bar shows how many listings are flagged and when the data was last updated.

### One card per listing
An early design showed separate cards for the same address when multiple signals fired — a stale listing and an undervalued signal for the same property appeared as two different cards, which read as duplicates. Fixed by grouping all signals for the same address into one card with separate signal sections inside it. Each section has its own score bar, headline, recommendation, and feedback buttons.

---

## What We Learned From Real Data

Loading real Redfin data for the first time revealed important truths about the signal architecture that the test data had hidden.

**Price drop momentum needs time.** The signal was designed to detect a seller lowering their price multiple times over several weeks. With a single Redfin download, there's no price history to compare against — zero drops recorded across 326 active listings. This isn't a bug. The signal will activate naturally after 2–3 weekly file drops as the pipeline builds up a price change history. Nothing to fix.

**The undervalued model needs more sold comps.** Training on 240 sold listings produced a MAPE of 17.9% — the model's average prediction error. Some high-value homes (above $1.5M) were significantly mispredicted, pulling the error up. With 17.9% MAPE, a predicted "discount" of 7% is within the model's noise range and can't be trusted as a real signal.

**Stale listing is the most reliable signal right now.** It's based entirely on observed facts — days on market vs. zip code median — with no model involved. It fires today and the logic is sound.

---

## The Quality Gate

A key product decision made during Phase 4: the undervalued signal now has a quality gate. It only fires when the model's prediction error (MAPE) is below 15%. At 17.9%, the signal is currently suppressed. This is intentional — showing an "undervalued" alert when the model is guessing within ±18% would mislead rather than help.

The gate is self-healing. As more sold comps are loaded and the model is retrained, MAPE will drop. When it crosses below 15%, the undervalued signal activates automatically.

---

## What the Feed Looks Like Today

With one Redfin snapshot loaded:
- Stale listing signals fire for properties sitting significantly longer than their zip median
- Undervalued is suppressed until model quality improves
- Price drop momentum is silent until weekly drops accumulate

The feed is honest — it only surfaces signals the data actually supports.

---

## What Phase 5 Will Do

Phase 5 closes the loop. It builds the metrics dashboard that shows save, dismiss, and flag rates per signal type, and uses that feedback to tune signal thresholds over time. It also implements the composite opportunity score discussed in Phase 4 — combining value and urgency signals into one verdict per listing rather than separate independent signals. At the end of Phase 5, the product learns from use.
