# Approach — NYC Day Trip Planner

## Architecture

An **LLM-first hybrid pipeline**. Deterministic code owns what computers are
better at (coordinate math, TSP optimization, time-window scheduling); the LLM
is a **structured knowledge oracle** for anything that resembles domain
knowledge — operating hours, admission costs, visit durations, categories,
rainy-day friendliness, wheelchair access, and one specific photo spot.

```
Input .txt → Geocode → LLM batch enrichment → Transit Matrix → Route Optimizer
  → Scheduler → (Narrative + Meals in parallel) → Validate → Aggregate → Output
```

The pipeline works for any NYC location — there is no hardcoded venue list. An
earlier iteration kept a dict of ~20 famous landmarks as an "offline fallback";
that was deleted after confirming it was tech debt, not a real feature (an LLM
key is required for meaningful output anyway, so there's no "offline mode" to
preserve). Every `Location` carries an `enrichment_source` tag (`google_places`
/ `llm_enrichment` / `default`) so downstream code can see where a fact came from.

### Source directory layout

```
geocoding.py      Google Maps + graceful no-key fallback
places.py         Google Places + LLM enrichment + session cache
llm.py            OpenRouter client; batched enrichment + narrative + meals + triage
routing.py        Google Routes + haversine fallback
optimizer.py      Brute-force TSP + tightest-cluster subset selection
scheduler.py      Time-window scheduling + meal insertion + validation
weather.py        OpenWeatherMap
pipeline.py       Orchestrator
output_generators.py  Markdown / JSON / HTML map / PDF
models.py         All Pydantic models + settings
tests/            Property-based scheduler tests
```

### Resolution order for place details

1. In-memory session cache
2. Google Places API (when `place_id` + `GOOGLE_MAPS_API_KEY` available)
3. **LLM batch enrichment** — single call for all locations in a plan
4. Safe default (rarely reached; triggers the `"source": "default"` flag)

## Optimization strategy

Route optimization is **brute-force permutation search**. With
`max_locations_per_day = 8`, that's 40,320 permutations — guaranteed-optimal and
well under 100ms. For inputs >8 locations the subset selector clips to the
tightest geographic cluster first, so the solver never sees more than 8
locations at once.

An earlier iteration carried OR-Tools VRPTW + Nearest-Neighbor-plus-2-opt
fallbacks. Those were ~600 lines of machinery that never got exercised at
realistic input sizes, so they were deleted.

Over-capacity multi-day plans are delegated to the LLM, which partitions
locations into thematically coherent, geographically clustered days.

## Transit estimation

Transit times use the **Google Maps Routes API** when available, falling back
to **haversine distance** with NYC calibration:

- 1.3× Manhattan grid factor on walking/driving legs (straight-line
  underestimates grid distance)
- Mode overhead: 8 min subway (station access + wait), 5 min rideshare
- NYC speeds: 3 mph walking, 17 mph subway, 12 mph rideshare, 8 mph bus

Mode thresholds are configurable via `TransitThresholds` (walk ≤0.5 mi,
subway ≤8 mi, rideshare above). These numbers are **heuristics**, not
benchmarked — haversine estimates can be off by ±20–30% in practice, and the
Google fallback is the thing you want in production.

## LLM strategy

All LLM calls go through **OpenRouter** via the OpenAI-compatible client,
wrapped by **[instructor](https://python.useinstructor.com/)** for validated
Pydantic output. Responses are typed (`DayNarrative`, `LocationBatchEnrichment`,
`MealSuggestions`, `TriageResult`) — no hand-rolled JSON parsing, no manual
retry-on-validation-error loop. Primary model: Claude Sonnet 4.6 with fallback
to Llama 3.3 70B (free) on rate-limit or failure.

**Persistent response cache:** LLM calls are keyed on
SHA256(model, messages, response_schema) and stored via `diskcache` under
`.llm_cache/`. Re-running `run_tests.py` with the same inputs hits 0 tokens.
Set `DISABLE_LLM_CACHE=1` to bypass (e.g., when iterating on prompt wording).

The LLM is used for:

- **Batched location enrichment** — one call returns an array covering every
  location in the plan. Replaces the previous per-location fan-out, which used
  ~N× more tokens for no latency benefit.
- **Day narrative + stop descriptions** (one call per day)
- **Meal suggestions** (one call per day; runs concurrently with the narrative)
- **Multi-day triage** when input exceeds a single-day cap

## Scheduling invariants (enforced by tests)

`scheduler.validate_and_fix_schedule` guarantees, given the trip's preferences:

1. No non-meal stop departs after its `close_time` on the trip weekday.
2. No stop arrives after `end_time`; stops crossing the boundary are trimmed.
3. No time overlaps between consecutive stops.
4. `insert_meals` is idempotent — running it again with the same meals is a
   no-op.

These invariants are covered by `tests/test_scheduler.py`, including a
regression case for the Saturday-Frick-past-18:00 bug where a meal insertion
would shift a museum visit past its close time before validation caught it.

### Determinism

`Scheduler` takes the trip weekday from `preferences.trip_date` when set and
only falls back to `datetime.now()` otherwise. This matters for tests and for
"what-if" queries about other days — you can plan a Tuesday itinerary while
it's Saturday without the scheduler silently using Saturday hours.

## Features

### Core
Plain-text input, operating-hours-aware scheduling, real transit modes, triage
with human-readable reasons.

### User preferences
`UserPreferences` covers start/end time, pace, starting location, transit
thresholds, meal prefs (cuisine + budget), interests, trip date, multi-day
toggle, group size, group notes, and accessibility needs.

### Group planning (rough, honestly scoped)
`group_size > 1` applies a linear multiplier to visit duration (+8% per extra
person, capped at +40%) and scales admission/meal costs linearly. This is a
**heuristic, not a model** — a group of 8 at the Met isn't 1.4× slower in any
rigorous sense, and the scaling doesn't capture real group bottlenecks like
reservation coordination, bathroom queues, or the inevitable "wait, where's
Alex?" pause. Treat the numbers as ballpark; anything requiring real planning
for large groups should be handled by a human.

### Cost optimization (explicit assumptions)

Every stop carries an `estimated_cost_usd`. Day totals aggregate admission +
meals + transit:

- **Admission / meals:** per-person × group size. No handling for kids-free
  policies, student or senior discounts, or membership-based entries.
- **Subway / bus:** $2.90 × group size (each rider pays a fare).
- **Rideshare:** per-trip (group shares a car) — `max($12, $3/km)` plus a
  $1.50 surcharge per extra rider. No surge pricing, no peak-hour adjustment.
- **Walking:** free (tracked separately in `total_walking_km`).

These numbers look precise but aren't. If you care about real budgeting,
treat the totals as within ±25%.

### Accessibility mode
`accessibility_needs=True` surfaces per-stop `wheelchair_accessible` status and
attaches a day-level accessibility summary. The values come from the LLM; for
high-stakes use, verify against the venue's own accessibility page.

### Multi-day
When the input exceeds `max_locations_per_day`, the LLM partitions locations
into thematic, geographically coherent days.

### Weather-aware reordering
If the forecast is rain/snow/extreme, locations are reordered to front-load
`rainy_day_friendly` stops so outdoor ones get trimmed first if the day runs long.

### Photo highlights
Each non-meal stop surfaces its single best photo spot ("The Great Hall
staircase," not "the building").

### Map rendering
Interactive Leaflet map built with **[folium](https://python-visualization.github.io/folium/)**:
CartoDB dark-matter tiles, numbered MTA-style markers, mode-colored polylines
(dashed for walking legs). The Python-side generator is ~60 lines; previously
it was ~300 lines of inline HTML/JS.

### CLI polish
`run_tests.py` uses **[rich](https://rich.readthedocs.io/)** for concurrent
per-test progress bars and a final summary table. Makes demos legible.

### PDF export
Playwright + Jinja2 render a print-ready PDF from the same data model that
backs the markdown and JSON.

## Experimentation notes

- **Prompt engineering:** Character-driven prompts ("you are a witty NYC
  local") produced noticeably more specific descriptions than neutral ones.
- **JSON schema strictness:** `strict: true` eliminated most JSON retries;
  remaining failures were caught by a single correction round-trip.
- **Batched enrichment:** Sending all locations in one request shrank token
  usage ~5× for a typical plan because the system prompt + schema are sent
  once, not N times.
- **Algorithm choice:** brute-force is fastest and optimal for inputs ≤8. The
  subset-selection step handles over-capacity inputs by geographic clustering.

## What's explicitly out of scope

- **Reservation integrations.** The planner suggests restaurants but doesn't
  book. Tips mention when a reservation is typical; the rest is up to you.
- **Real-time transit disruptions.** MTA GTFS-RT integration is Future Work.
- **Accurate group-dynamics modeling.** See above.
- **Budget-tier optimization.** The planner accepts a `budget` hint for meal
  suggestions but doesn't re-plan admissions based on affordability.

## Future work

- **Multi-modal single legs:** a trip that's walk + subway + walk in one
  `TransitLeg` record
- **MTA GTFS-RT** for delay-aware subway routing
- **Reservation nudges:** surface bookings that a venue typically requires
- **Local event awareness:** cross-reference street fairs, parades, concerts
