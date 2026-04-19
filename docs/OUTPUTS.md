# Output Formats

The planner can generate four output files per run.

## 1. `plan.pdf`

Purpose:
- human-readable print layout

Contains:
- trip title
- trip date
- weather summary when available
- stop-by-stop timeline
- transit connectors between stops

## 2. `plan.md`

Purpose:
- readable text artifact
- easy to diff in Git
- easy for judges to inspect without opening a PDF

Contains:
- summary
- date
- weather label
- stop details
- transit notes
- triaged locations

## 3. `plan.json`

Purpose:
- machine-readable primary artifact

Top-level shape:

```json
{
  "days": [
    {
      "day_number": 1,
      "date": "2026-04-19",
      "title": "Lower Manhattan Highlights",
      "summary": "...",
      "stops": [],
      "total_transit_minutes": 11,
      "total_visit_minutes": 105,
      "start_time": "09:00",
      "end_time": "18:00",
      "weather": {},
      "triaged_locations": [],
      "total_estimated_cost_usd": 0.0,
      "total_walking_km": 1.3,
      "accessibility_notes": "",
      "group_size": 4
    }
  ],
  "metadata": {
    "total_locations_input": 4,
    "total_locations_scheduled": 4,
    "total_locations_triaged": 0,
    "llm_model_used": "none",
    "transit_data_source": "haversine_estimate",
    "generation_time_seconds": 1.23
  }
}
```

Important `stops[]` fields:

- `order`
- `location`
- `arrival_time`
- `departure_time`
- `duration_minutes`
- `transit_to_next`
- `description`
- `is_meal_stop`
- `meal_type`
- `estimated_cost_usd`

Important `transit_to_next` fields:

- `origin`
- `destination`
- `mode`
- `duration_minutes`
- `distance_km`
- `instructions`
- `is_estimated`

Important `location` fields:

- `name`
- `address`
- `coordinates`
- `borough`
- `category`
- `operating_hours`
- `rating`
- `estimated_admission_cost_usd`
- `wheelchair_accessible`

## 4. `map.html`

Purpose:
- interactive artifact for manual inspection

Contains:
- stop markers
- route lines
- popup details for each stop

## Output Location Conventions

Single CLI run without `--save-md`:
- only the requested PDF path is guaranteed

Single CLI run with `--save-md`:
- sibling files are also written to the same directory:
  - `plan.md`
  - `plan.json`
  - `map.html`

Batch sample runner:
- writes under `out/test1`, `out/test2`, `out/test3`, `out/test4`

## Recommendation For Automated Review

If a script needs to verify correctness, read `plan.json` first.

Why:
- structured
- stable
- explicit field names
- easier than parsing Markdown or PDF text
