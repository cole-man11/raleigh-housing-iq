# Raleigh Housing IQ — Scoring Guide
**Version:** 1.0  
**Date:** 2026-05-01  
**Audience:** Product owner — technical depth, plain language

---

## Why This Document Exists

The scoring model went through several significant architectural decisions during build. This guide captures not just what the model does, but why each decision was made — the tradeoffs considered, the paths rejected, and the reasoning that led to the current design. It is intended to be the reference when tuning thresholds, explaining the product to others, or deciding what to build next.

---

## The Core Question the Model Answers

For any active listing in the Raleigh market: **"Is this worth paying attention to, and why?"**

That question has two independent dimensions:
- **Value** — Is this priced below what the market would actually pay?
- **Urgency** — Is the seller under pressure to move?

Every alert is the product of those two dimensions. Understanding the score means understanding how each dimension is measured and combined.

---

## Part 1 — The Foundation: Zip-Level Benchmarks

Before any signal can fire, the system needs to understand what "normal" looks like for each neighbourhood. Every signal compares an individual listing against its zip code peers.

Two benchmark tables are computed after every pipeline run:

**For signal serving (`features.zip_aggregates_active`):**
Built from all currently active listings in each zip. Captures:
- Median price per square foot
- Median days on market

**For model training (`features.zip_aggregates_sold`):**
Built from sold listings only, lagged 30 days. Captures:
- Median sold price per square foot

**Why two separate views?**
Using active listing data to train the price model would create circular logic — a listing's own neighbourhood context would influence its own predicted price. The sold-only, 30-day-lagged view ensures the model learns from historical transactions only, not from the listings it's actively scoring.

*Decision documented in ADR-002 of the technical spec.*

---

## Part 2 — The Three Raw Signals

These are the raw measurements computed for each listing. They feed into the composite score but are not themselves the final output.

---

### Signal A: Stale Listing

**Question it answers:** Has this listing been sitting significantly longer than comparable homes in its zip?

**Why this matters:** A listing that lingers well beyond its zip median suggests the seller has been unable to find a buyer at the current price. That's negotiating leverage — you're not competing with other buyers, and the seller is likely more motivated than when they first listed.

**The math:**
```
stale_score = (days_on_market - zip_median_dom) / zip_median_dom

Fires when: days_on_market > zip_median_dom × 1.75
```

**Example:**
- Zip 27608 median DOM: 49 days
- Listing DOM: 91 days
- Threshold to fire: 49 × 1.75 = 85.75 days → fires ✓
- Score: (91 - 49) / 49 = 0.857 = 86%

**Why 1.75x and not 2x or 1.5x?**
1.75x was chosen to balance signal quality against noise. At 1.5x too many borderline listings surface (a 25-day listing in a 16-day median zip is marginally stale, not meaningfully so). At 2x too few listings qualify. 1.75x was calibrated against the test dataset and represents a listing that has been on market roughly 75% longer than typical — a meaningful gap.

**Score cap:** 1.0 (100%). No listing can be "more than maximally stale."

**Data dependency:** Requires DOM to be populated on active listings. Redfin's active listing export includes DOM. Redfin's sold listing export does not — this is why DOM was excluded from model training features.

---

### Signal B: Price Drop Momentum

**Question it answers:** Has the seller been cutting their price repeatedly in a short window?

**Why this matters:** A single price cut is common. Multiple cuts in quick succession signals a seller who is increasingly anxious to transact. This is one of the strongest behavioural indicators of seller motivation — they're revealing their hand.

**The math:**
```
momentum_score = min(price_drop_count / 5, 1.0)

Fires when ALL of:
  - price_drop_count >= 2
  - days since last drop <= 30
  - total reduction from original ask > 3%
```

**Example:**
- Listing originally listed at $450,000
- Cut to $435,000 (week 2)
- Cut to $419,000 (week 4)
- Total reduction: 6.9% — exceeds 3% threshold ✓
- Days since last drop: 14 — within 30 days ✓
- Drop count: 2 → score = 2/5 = 0.40 = 40%

**Why this signal is currently silent:**
Price drop detection requires comparing a listing's price across multiple weekly snapshots. With a single Redfin file load, there is no history to compare against. The signal activates automatically after 2–3 weekly file drops as the pipeline accumulates price change history. No code change required.

**Why require 2+ drops and not 1?**
A single price reduction is routine seller behaviour — repricing after a few weeks of no offers is standard. Two drops in 30 days with a meaningful total reduction reveals a pattern of escalating urgency, not normal market adjustment.

---

### Signal C: Undervalued (Model-Based)

**Question it answers:** Does a trained model predict this home is worth meaningfully more than the seller is asking?

**Why this matters:** The market often misprices homes — poor photos, bad listing agent, inconvenient showing windows, or a seller who needs a quick transaction. If a home's characteristics (size, age, location, lot) match the profile of homes that sold for significantly more, there may be a real pricing gap worth investigating.

**The model:**
A Gradient Boosting Regressor (GBR) trained on sold listings. It learns the statistical relationship between a home's measurable features and its actual sale price.

**Why GBR and not linear regression?**
Linear regression assumes the relationship between features and price is strictly proportional — 2× the square footage = 2× the price. Housing doesn't work that way. A 4,000 sqft home in 27605 isn't worth exactly twice a 2,000 sqft home in the same zip — year built, lot size, and local micro-trends all interact non-linearly. GBR captures these interactions. In practice it produces 10–20% lower prediction error than linear regression on housing data.

**Why not logistic regression?**
Logistic regression classifies: "Is this undervalued — yes or no?" That requires pre-labelled training data where someone has already decided which listings were undervalued. We don't have that. What we have is sale prices on sold listings. Regression predicts a continuous value (the fair price); the classification (undervalued or not) is then a rule applied on top of that prediction.

**Training features used:**
| Feature | Why included |
|---|---|
| Square footage | Primary size driver |
| Beds | Household capacity |
| Baths | Quality/finish proxy |
| Lot size | Land value component |
| Year built | Age and condition proxy |
| Zip code (encoded) | Location context |
| Zip median sold $/sqft | Neighbourhood price level |

**Deliberately excluded:**
| Feature | Why excluded |
|---|---|
| Days on market | Zero for new listings; circular with stale signal |
| Price per sqft | Directly encodes the target — pure leakage |
| Status | All training rows are 'sold' by definition |

**The math:**
```
undervalued_score = (predicted_price - list_price) / predicted_price
[capped at 0.30]

Raw fires when: gap > 7%
Effective fires when: gap > MAPE × 1.5 (dynamic threshold, see Part 3)
```

**Score cap at 30%:** A predicted discount above 30% almost certainly indicates a model error rather than a genuine bargain. Luxury homes with insufficient sold comps regularly produce extreme predictions. The cap prevents those outliers from dominating the composite score.

**Current model performance:**
- Training set: 192 sold listings
- Test set: 48 sold listings (time-based split — newest 20%)
- MAPE: 17.9%
- Status: suppressed by quality gate (see Part 3)

**Feature importances from current training:**
| Feature | Contribution |
|---|---|
| Square footage | 70.2% |
| Bathrooms | 10.4% |
| Lot size | 9.1% |
| Zip median sold $/sqft | 4.1% |
| Year built | 4.1% |
| Zip code | 1.8% |
| Bedrooms | 0.5% |

Square footage dominating at 70% is expected — it is the single strongest predictor of residential sale price. Bathrooms ranking above bedrooms reflects that bathrooms are a stronger proxy for finish quality and renovation status.

---

## Part 3 — The MAPE Quality Gate and Value Weight

**MAPE (Mean Absolute Percentage Error)** is the model's average prediction error expressed as a percentage. A MAPE of 17.9% means the model's predictions are off by 17.9% on average.

**Why this creates a problem:**
If the model has a 17.9% typical error and a listing shows a 7% predicted discount, that discount is entirely inside the noise band. The signal would be firing on statistical uncertainty, not a real pricing gap.

**The original design (Phase 4): Hard quality gate**
A binary switch — if MAPE > 15%, the undervalued signal is fully suppressed. Below 15%, it fires at any gap above 7%. The problem: the moment MAPE drops to 14.9%, signals start firing at 7% gaps — still inside the noise range for a model with near-15% error.

**The current design (Phase 5): Value weight**
Rather than a binary gate, the value dimension contributes to the composite score proportionally to model quality:

```
value_weight = max(0.0, 1.0 - (MAPE / 15.0))
```

| MAPE | Value weight | Effect |
|---|---|---|
| 17.9% (today) | 0.00 | Value dimension contributes nothing |
| 15.0% | 0.00 | Gate threshold — still suppressed |
| 12.0% | 0.20 | Small contribution |
| 10.0% | 0.33 | Moderate contribution |
| 8.0% | 0.47 | Strong contribution |
| 5.0% | 0.67 | Near-full contribution |

**Why this is better:**
The signal doesn't snap on the moment the gate opens. As more sold comps are loaded and MAPE improves, the value dimension gradually contributes more to the composite. The transition is smooth. A listing with a 25% predicted discount contributes meaningfully even at 12% MAPE; a listing with an 8% discount doesn't surface until the model is significantly more accurate.

**What brings MAPE down:**
1. More sold comps — 240 sold listings produced 17.9%. Approaching 500–700 sold comps with good geographic coverage typically brings Triangle market MAPE to 10–13%.
2. Time — as more weekly file drops accumulate, the sold comp pool deepens naturally.
3. Retraining — after each new sold data load, run `docker compose exec app python scripts/train_model.py` and reload the model.

---

## Part 4 — The Composite Opportunity Score

**Why combine signals into one score?**
The original Phase 2 design fired three independent signals per listing. A listing that was both stale AND undervalued generated two separate cards in the feed — which looked like duplicates and created conflicting verdicts ("the market is rejecting this" vs. "this is a bargain"). The two signals are genuinely different dimensions of the same question, not competing answers. Combining them into one composite score produces one verdict per listing.

**The formula:**
```
urgency_score = max(stale_score, momentum_score × 1.2)
value_score   = undervalued_score × value_weight

opportunity_score = (0.45 × value_score) + (0.55 × urgency_score)
```

**Why urgency is weighted higher (0.55 vs 0.45):**
Urgency signals (stale listing, price drops) are based on directly observed facts — days on market and recorded price changes. Value signals are model predictions with known error. Weighting urgency slightly higher reflects the higher reliability of observed data over predicted data. As model quality improves (MAPE decreases), the effective value contribution increases via the value_weight, naturally rebalancing the composite.

**Why momentum gets a 1.2× multiplier inside urgency:**
Between the two urgency signals, price drop momentum is the stronger behavioural indicator. A seller actively cutting their price is demonstrably more motivated than a seller who simply hasn't found a buyer yet. The 1.2× multiplier ensures that when both stale and momentum signals fire for the same listing, momentum takes precedence in the urgency calculation.

**Minimum threshold to generate an alert:**
```
opportunity_score > 0.08
```
Listings below 0.08 produce no alert. This prevents very marginal signals (a listing that's 1.8× the median DOM with no other signal) from cluttering the feed.

**Alert type derivation:**
The composite score determines whether an alert fires. The dominant dimension determines what type of alert it is:

| Condition | Alert type | What it means |
|---|---|---|
| value > 0.07 AND urgency > 0.10 | `undervalued_motivated` | Priced below market with motivated seller — strongest signal |
| value > 0.07 only | `undervalued` | Pricing gap without seller urgency — act before market notices |
| momentum ≥ stale | `price_drop_momentum` | Multiple price cuts — negotiate hard |
| stale only | `stale_listing` | Sitting too long — leverage opportunity |

---

## Part 5 — The Feedback Loop

**What feedback captures:**
Every Save, Dismiss, and Flag action is recorded in `feedback.actions` with a timestamp and the alert ID. The alert ID links back to the signal version, type, and score.

**What it measures:**
The `feedback.signal_performance` view aggregates feedback by alert type and computes:
- **Save rate** — how often users find an alert worth keeping
- **Dismiss rate** — how often alerts are rejected
- **Flag rate** — how often alerts are actively marked as wrong

**The threshold recommendation rule:**
```
If flag_rate > 15% for any alert type → recommend raising that signal's threshold
```

15% is the threshold because it means roughly 1 in 6 alerts of that type is being explicitly marked as misleading. At that rate the signal is generating more noise than signal and the threshold needs tightening.

**What feedback does NOT do (yet):**
Feedback does not automatically retrain the model or adjust thresholds. Threshold changes are manual — the dashboard surfaces the recommendation, the operator edits the `.env` file. Automatic retraining requires matching alerts to eventual sale outcomes (did the listing go under contract quickly? did the seller accept below ask?) — that requires 60+ days of accumulated data and is a Phase 6 consideration.

---

## Part 6 — Where the Scoring Goes From Here

The model gets more useful automatically over time without code changes:

| Trigger | Effect |
|---|---|
| Weekly Redfin active drop | Stale listing signal updates with fresh DOM data |
| Weekly Redfin active drop (2nd+) | Price drop momentum signal begins firing |
| More sold comps loaded + retrain | MAPE decreases, value weight increases, undervalued signal surfaces |
| MAPE crosses below 15% | Value dimension begins contributing to composite |
| MAPE reaches ~10% | Value and urgency dimensions roughly balanced |
| 60+ days of feedback data | Outcome-based threshold calibration becomes viable |

The scoring architecture is designed to improve passively. The only active intervention required is periodic retraining after new sold data is loaded.

---

## Quick Reference — Current Thresholds

| Parameter | Value | Location |
|---|---|---|
| Stale DOM multiplier | 1.75× zip median | `SIGNAL_SCORE_THRESHOLD_STALE_DOM_MULTIPLIER` in `.env` |
| Undervalued gap minimum | 7% (raw) | Composite value_score check in `composite.py` |
| MAPE quality gate | 15% | `value_weight` formula in `composite.py` |
| Momentum drop count | 2+ drops | Hardcoded rule in `composite.py` |
| Momentum window | 30 days | Hardcoded rule in `composite.py` |
| Momentum total reduction | 3% of original ask | Hardcoded rule in `composite.py` |
| Composite minimum score | 0.08 | `MIN_OPPORTUNITY_SCORE` in `composite.py` |
| Flag rate recommendation threshold | 15% | Hardcoded in `008_v2_metrics_view.sql` |
| Value weight at current MAPE (17.9%) | 0.00 | Computed at runtime |
