# Architecture

## High-Level Pipeline

The planner processes a trip request in this order:

1. Read a plain-text list of locations.
2. Geocode each location.
3. Enrich each location with metadata such as category, hours, and visit duration.
4. Build a transit matrix between locations.
5. Optimize route order.
6. Schedule arrival and departure times.
7. Optionally insert meals.
8. Validate the final schedule against hours and day-end constraints.
9. Aggregate totals and render outputs.

Code path:

```text
cli.py
  -> pipeline.run_pipeline()
     -> geocoding.py
     -> places.py / llm.py
     -> routing.py
     -> optimizer.py
     -> scheduler.py
     -> output_generators.py
```

## Core Modules

### `cli.py`

- Parses command-line arguments.
- Supports interactive prompts for missing trip settings.
- Calls the pipeline and output generators.

### `pipeline.py`

- Main orchestration layer.
- Builds `PlanRequest` -> `PlanResponse`.
- Handles enrichment, weather, meals, validation, and aggregation.

### `models.py`

- Defines Pydantic data models.
- Defines `Settings`.
- Defines request, response, schedule, location, transit, and weather objects.

### `geocoding.py`

- Uses Google Maps geocoding when available.
- Falls back to approximate NYC-centered coordinates when keys are missing.

### `places.py`

- Gets place details and enrichment data.
- Works with LLM enrichment and cached results.

### `llm.py`

- Uses OpenRouter through the OpenAI-compatible client.
- Uses `instructor` to validate structured responses.
- Handles:
  - batched location enrichment
  - narratives
  - meal suggestions
  - multi-day triage

### `routing.py`

- Builds a pairwise transit matrix.
- Uses Google routes when available.
- Falls back to haversine-based transit estimates.

### `optimizer.py`

- Chooses route order.
- Uses brute-force search for small sets.
- Clips over-capacity inputs before solving.

### `scheduler.py`

- Converts route order into timed stops.
- Applies operating-hours logic.
- Inserts meal stops.
- Revalidates schedule after shifts.

### `output_generators.py`

- Generates:
  - Markdown
  - JSON
  - HTML map
  - PDF via Jinja2 + Playwright

## Scheduling Guarantees

The scheduler tests focus on these invariants:

1. No non-meal stop departs after its closing time.
2. No stop extends past the configured end time.
3. No stop overlaps the next stop.
4. Meal insertion is idempotent.

These are covered in `tests/test_scheduler.py`.

## External Dependencies

Runtime dependencies:

- `pydantic`
- `httpx`
- `instructor`
- `openai`
- `diskcache`
- `folium`
- `jinja2`
- `playwright`
- `rich`

Execution model:

- normal local Python process
- no required web server
- PDF rendering through headless Chromium installed by Playwright

## Fallback Strategy

The repository is designed to execute even when optional services are unavailable.

Examples:

- Missing `OPENROUTER_API_KEY`:
  - no LLM narrative or meal suggestions
- Missing `GOOGLE_MAPS_API_KEY`:
  - approximate geocoding and transit fallback
- Missing `OPENWEATHER_API_KEY`:
  - no weather in outputs

This improves executability for evaluation environments at the cost of lower fidelity.

## Design Tradeoffs

- Brute-force route search is used because day plans are capped small enough for it to be practical.
- Transit fallback values are heuristics, not real-time MTA routing.
- Group-size timing adjustments are approximate heuristics, not a full operations model.
- The PDF and Markdown are human-facing; `plan.json` is the stable machine-facing artifact.
