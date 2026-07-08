# NYC Day Trip Planner

AI-assisted NYC itinerary generator built for the tech@nyu engineering take-home.

Given a plain-text file with one NYC location per line, the project generates:
- a print-ready PDF itinerary
- a Markdown itinerary
- a machine-readable JSON plan
- an interactive HTML map

## Tech Stack

- **Python 3.12+**, [Typer](https://typer.tiangolo.com/) CLI, [Rich](https://github.com/Textualize/rich) terminal output
- [Pydantic v2](https://docs.pydantic.dev/) models and settings
- [Instructor](https://github.com/instructor-ai/instructor) + [OpenAI SDK](https://github.com/openai/openai-python) (pointed at [OpenRouter](https://openrouter.ai/)) for LLM-assisted itinerary narrative and triage
- [Google Maps](https://developers.google.com/maps) for geocoding/transit, [OpenWeather](https://openweathermap.org/api) for weather
- [Folium](https://python-visualization.github.io/folium/) for the interactive map, [Jinja2](https://jinja.palletsprojects.com/) + [Playwright](https://playwright.dev/python/) for PDF rendering
- [uv](https://docs.astral.sh/uv/) for dependency management, [pytest](https://docs.pytest.org/) + [Hypothesis](https://hypothesis.readthedocs.io/) for testing, [ruff](https://docs.astral.sh/ruff/) for linting

## Docs Index

Judges, bots, and scripted evaluators should start here:

- [Automated Evaluation](docs/AUTOMATED_EVAL.md)
- [Architecture](docs/ARCHITECTURE.md)
- [Output Formats](docs/OUTPUTS.md)
- [Repo Map](docs/REPO_MAP.md)
- [Implementation Approach](approach.md)

## Quick Start

Same setup on Windows, macOS, and Linux:

```bash
uv sync
uv run python -m playwright install chromium
```

Create `.env` from the example file:

Windows PowerShell:

```powershell
Copy-Item .env.example .env
```

macOS / Linux:

```bash
cp .env.example .env
```

## Fastest Way To Verify The Repo

Run tests:

```bash
uv run pytest -q
```

Generate the provided sample outputs:

```bash
uv run python run_tests.py --pdf
```

This writes outputs under:
- `out/test1/`
- `out/test2/`
- `out/test3/`
- `out/test4/`

## Single Trip Usage

Minimal example:

```bash
uv run python cli.py email_ready_samples/test1.txt out/test1-plan.pdf
```

Save PDF, Markdown, JSON, and HTML map together:

```bash
uv run python cli.py email_ready_samples/test1.txt out/test1-plan.pdf --save-md
```

Deterministic scripted run with all relevant flags supplied:

```bash
uv run python cli.py email_ready_samples/test1.txt out/test1-plan.pdf --date 2026-04-19 --start 10:00 --end 18:30 --group 4 --budget 25 --save-md
```

## Important CLI Behavior

`cli.py` supports both interactive and scripted use.

- If run in a real terminal and flags are omitted, it asks for:
  - trip date
  - start time
  - end time
  - group size
  - budget
- If the user presses Enter, it falls back to defaults and prints those defaults.
- If run non-interactively, it does not block for prompts.

Default values:
- date: today
- start time: `09:00`
- end time: `21:00`
- group size: `1`
- budget: no cap

For automated evaluation, prefer passing `--date`, `--start`, `--end`, `--group`, and `--budget` explicitly.

## Output Files

The planner can generate:
- `plan.pdf`: human-readable print layout
- `plan.md`: readable text itinerary
- `plan.json`: structured plan data
- `map.html`: interactive route map

If you are evaluating the system programmatically, `plan.json` is the best primary artifact.

See [Output Formats](docs/OUTPUTS.md) for field-level details.

## API Keys And Fallback Behavior

Optional environment variables:

- `OPENROUTER_API_KEY`
- `GOOGLE_MAPS_API_KEY`
- `OPENWEATHER_API_KEY`

Behavior when keys are missing:

- Without `OPENROUTER_API_KEY`:
  - no LLM-generated narrative or meal suggestions
  - location enrichment falls back to safe defaults or cached data
- Without `GOOGLE_MAPS_API_KEY`:
  - geocoding and transit fall back to approximate or heuristic behavior
- Without `OPENWEATHER_API_KEY`:
  - weather is omitted

The repo still runs without every key, but output quality is better when the keys are present.

## Main Entry Points

- `cli.py`: main cross-platform CLI
- `run_tests.py`: batch runner for sample inputs
- `pipeline.py`: orchestration layer
- `scheduler.py`: scheduling, meal insertion, validation
- `output_generators.py`: PDF, Markdown, JSON, and HTML generation
- `models.py`: Pydantic models and settings

## Development

Lint with ruff:

```bash
uv run ruff check .
```

CI runs `ruff check .` and `pytest -q` on every push and pull request (see
`.github/workflows/ci.yml`).

## Cross-Platform Notes

- Use forward slashes in sample commands, for example `email_ready_samples/test1.txt`.
- `uv sync` is the preferred setup path because it works cleanly across Windows, macOS, and Linux.
- No shell-specific activation step is required for normal usage.

## Evaluation Summary

What a judge can quickly verify:

1. The repo installs with `uv sync`.
2. The test suite runs with `uv run pytest -q`.
3. The sample runner creates output artifacts with `uv run python run_tests.py --pdf`.
4. The main CLI works with `uv run python cli.py ...`.
5. The generated JSON contains structured itinerary data suitable for automated checks.

## License

MIT — see [LICENSE](LICENSE).
