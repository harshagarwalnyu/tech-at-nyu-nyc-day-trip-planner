# NYC Day Trip Planner

AI-assisted NYC itinerary generator built for the tech@nyu engineering take-home.

Given a plain-text file with one NYC location per line, the project generates:
- a print-ready PDF itinerary
- a Markdown version
- a JSON version
- an interactive HTML map

## Quick Start

### 1. Install dependencies

Same commands on Windows, macOS, and Linux:

```bash
uv sync
uv run python -m playwright install chromium
```

### 2. Configure environment variables

Windows PowerShell:

```powershell
Copy-Item .env.example .env
```

macOS / Linux:

```bash
cp .env.example .env
```

Optional keys:
- `OPENROUTER_API_KEY` for LLM narratives and meal suggestions
- `GOOGLE_MAPS_API_KEY` for better geocoding and transit data
- `OPENWEATHER_API_KEY` for live weather

The planner still runs without all of them, but output quality is better with keys set.

## Single Trip Usage

The same command works on Windows, macOS, and Linux:

```bash
uv run python cli.py email_ready_samples/test1.txt out/test1-plan.pdf
```

That command generates the PDF at `out/test1-plan.pdf`.

If you also want the Markdown, JSON, and HTML map next to the PDF:

```bash
uv run python cli.py email_ready_samples/test1.txt out/test1-plan.pdf --save-md
```

## Interactive Prompt Behavior

If you do not pass trip details on the command line, the CLI asks in the terminal for:
- trip date
- start time
- end time
- group size
- budget

If you press Enter to skip, it explicitly falls back to defaults:
- date: today
- start time: `09:00`
- end time: `21:00`
- group size: `1`
- budget: no cap

Example with everything supplied up front:

```bash
uv run python cli.py email_ready_samples/test1.txt out/test1-plan.pdf --date 2026-04-19 --start 10:00 --end 18:30 --group 4 --budget 25 --save-md
```

## Batch Sample Run

Generate the sample outputs under `out/test1` through `out/test4`:

```bash
uv run python run_tests.py
```

Also render PDFs for each sample:

```bash
uv run python run_tests.py --pdf
```

## Output Files

For a saved run, you may see:
- `plan.pdf`: print-ready itinerary
- `plan.md`: readable itinerary text
- `plan.json`: structured machine-readable output
- `map.html`: interactive route map

## Project Entry Points

- `cli.py`: main interactive CLI
- `run_tests.py`: batch runner for provided sample inputs
- `pipeline.py`: orchestration layer
- `scheduler.py`: time-aware scheduling and validation
- `output_generators.py`: PDF, Markdown, JSON, and map rendering

## Notes

- The PDF now includes an explicit trip date, labeled weather, and transit connectors between stops.
- The CLI does not assume a fixed 9-to-9 window unless the user skips the timing prompts.
- Forward-slash paths like `email_ready_samples/test1.txt` work across Windows, macOS, and Linux.
- `uv sync` is the preferred setup path because it avoids OS-specific activation steps.
