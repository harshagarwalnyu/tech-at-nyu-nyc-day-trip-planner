# Approach — NYC Day Trip Planner

## Architecture

The system is an **LLM-first hybrid pipeline**. Deterministic code owns the things computers are actually better at (coordinate math, TSP optimization, time-window scheduling), while the LLM is treated as a **structured knowledge oracle** for anything that resembles domain knowledge — operating hours, admission costs, visit durations, categories, rainy-day friendliness, wheelchair access, and the single best photo spot at a location.

```
Input .txt → Geocode → LLM Enrichment (parallel) → Transit Matrix → Route Optimizer → Scheduler → LLM Narrator → Aggregator → Output
```

Why this matters: an earlier iteration hardcoded 20 famous NYC landmarks with operating hours and categories. That approach silently broke for the 21st location. The system now enriches **any** NYC location via a strict-JSON LLM call, with the hardcoded dict demoted to an optional in-memory cache that short-circuits when a match is found.

### Resolution order for place details
1. In-memory cache (same session)
2. Hardcoded landmark cache (instant, for famous places)
3. Google Places API (if `GOOGLE_MAPS_API_KEY` set and `place_id` available)
4. **LLM enrichment** — the scalable fallback
5. Safe default (never reached in practice with an LLM key)

Every Location carries an `enrichment_source` tag so downstream code (and the user) can see whether a fact came from cache, Places, or the LLM.

## Optimization Strategy

Route optimization uses a **tiered approach** based on input size:

- **≤8 locations:** Brute-force permutation search (`O(n!)`, guaranteed optimal — 40,320 permutations is instant)
- **9+ locations:** Google OR-Tools VRPTW solver with time windows, guided local search, 5-second time limit
- **Fallback:** Nearest Neighbor + 2-opt

When locations exceed a single day's capacity, the LLM is asked to partition them into thematically coherent geographically clustered days.

## Transit Estimation

Transit times use the **Google Maps Routes API** when available, falling back to **haversine distance** with NYC-calibrated corrections:
- 1.3× Manhattan grid factor (straight-line underestimates grid distance by ~30%)
- Mode-specific overhead: 8 min subway (station access + wait), 5 min rideshare
- Average NYC speeds: 3 mph walking, 17 mph subway, 12 mph rideshare

Mode selection follows configurable thresholds: walk ≤0.5 mi, subway ≤8 mi, rideshare above.

## LLM Strategy

All LLM calls go through **OpenRouter** with `response_format: json_schema` and `strict: true`, plus a retry/correction loop that feeds malformed JSON back for self-correction. Primary model is Claude Sonnet 4.6 with automatic fallback to Llama 3.3 70B (free) on rate-limit or failure.

The LLM is used for:
- **Location enrichment** (new): category, hours per weekday, admission cost, visit duration, rating estimate, photo highlight, wheelchair access, rainy-day friendliness
- **Day narrative:** cohesive 2-3 sentence summary tying the stops together
- **Stop descriptions:** vivid, specific, with a concrete insider tip each
- **Meal suggestions:** real currently-operating restaurants near the route
- **Multi-day triage:** partitions an over-capacity list into thematic days

Enrichment calls fan out in parallel via `asyncio.gather` — N locations take ~1 call's worth of wall clock, not N.

## Features

### Core
- Plain-text input, operating-hours-aware scheduling, real transit modes, triage with reasoning

### User preferences
`UserPreferences` covers start/end time, pace, starting location, transit thresholds, meal prefs (cuisine + budget), interests, trip date, multi-day toggle, **group size**, group notes, and **accessibility needs**.

### Group planning
`group_size > 1` scales visit durations by up to +40% (crowds move slower through museums), multiplies admission and meal costs accordingly, and adjusts rideshare fare estimates for larger parties.

### Cost optimization
Every stop carries an `estimated_cost_usd`. Days aggregate into a `total_estimated_cost_usd` covering admission + meals + transit (subway $2.90/person, rideshare distance-based, walking free). Displayed in the markdown and the JSON, scaled per-group if applicable.

### Accessibility mode
`accessibility_needs=True` surfaces per-stop `wheelchair_accessible` status and attaches a day-level accessibility summary to the plan.

### Multi-day
When the input exceeds `max_locations_per_day`, the LLM is asked to split into days with geographic + thematic coherence. Each day gets its own title ("theme") from the LLM.

### Weather-aware reordering
If the forecast is rain/snow/extreme, locations are reordered to front-load `rainy_day_friendly` stops so outdoor stops get trimmed first if the schedule runs long.

### Photo highlights
Each non-meal stop surfaces its single best photo spot as an enrichment field — a specific location ("The Great Hall staircase"), not a generic "the building."

### PDF export
Playwright + Jinja2 render a print-ready PDF itinerary from the same data model that backs the markdown and JSON.

## Experimentation

- **Prompt engineering:** Character-driven prompts ("you are a witty NYC local") produced substantially more specific descriptions than generic ones.
- **JSON schema strictness:** `strict: true` eliminated the retry-loop in the majority of calls; the remaining failures were caught by a single correction round-trip.
- **Parallel enrichment:** Fanning enrichment calls out with `asyncio.gather` cut end-to-end runtime by ~Nx for large inputs, since LLM latency dominates.
- **Optimization algorithms:** For the sample sizes (3-7 locations), brute-force was both fastest and optimal. OR-Tools remains wired in for larger inputs.

## Future Work

- **Multi-modal legs:** single trip combining walk + subway + walk
- **Real-time integration:** MTA GTFS-RT feed for live delay-aware routing
- **Reservation nudges:** when a restaurant typically requires a booking, surface it in the tip
- **Local event awareness:** cross-reference with street-fair / parade / concert schedules
