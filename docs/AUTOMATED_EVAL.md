# Automated Evaluation

This document is written for judges, bots, and scripts that need to inspect or execute the repository quickly.

## Recommended Evaluation Flow

### 1. Install dependencies

```bash
uv sync
uv run python -m playwright install chromium
```

### 2. Run the test suite

```bash
uv run pytest -q
```

### 3. Generate the provided sample outputs

```bash
uv run python run_tests.py --pdf
```

Expected output directories:

- `out/test1/`
- `out/test2/`
- `out/test3/`
- `out/test4/`

Each sample directory should contain:
- `plan.pdf`
- `plan.md`
- `plan.json`
- `map.html`

### 4. Run one direct CLI invocation

```bash
uv run python cli.py email_ready_samples/test1.txt out/test1-plan.pdf --date 2026-04-19 --start 10:00 --end 18:30 --group 4 --budget 25 --save-md
```

This command should produce:
- `out/test1-plan.pdf`
- `out/plan.md`
- `out/plan.json`
- `out/map.html`

## Non-Interactive Behavior

The CLI supports both terminal prompts and scripted execution.

- In an interactive terminal, omitted values can be prompted for.
- In non-interactive execution, the CLI does not wait for prompts.
- For deterministic evaluation, pass the following explicitly:
  - `--date`
  - `--start`
  - `--end`
  - `--group`
  - `--budget`

## Default Values

If values are not provided:

- date: today
- start time: `09:00`
- end time: `21:00`
- group size: `1`
- budget: no cap

## Recommended Artifacts For Scripted Review

Primary artifact:
- `plan.json`

Secondary artifacts:
- `plan.md`
- `plan.pdf`
- `map.html`

`plan.json` is the easiest file for scripts to inspect because it preserves the structured itinerary, transit legs, weather, triage, and metadata.

## Environment Variables

The planner can run without all external API keys, but output fidelity improves when they are present.

Supported keys:

- `OPENROUTER_API_KEY`
- `GOOGLE_MAPS_API_KEY`
- `OPENWEATHER_API_KEY`

Behavior when omitted:

- no `OPENROUTER_API_KEY`:
  - no LLM narrative or meal suggestions
  - location enrichment falls back to defaults
- no `GOOGLE_MAPS_API_KEY`:
  - geocoding and transit use approximate fallback behavior
- no `OPENWEATHER_API_KEY`:
  - weather is omitted

## Cross-Platform Notes

The repository is intended to work on:
- Windows
- macOS
- Linux

Portable command conventions used in docs:
- `uv sync`
- `uv run ...`
- forward-slash paths such as `email_ready_samples/test1.txt`

Only the `.env` copy command differs by shell:

Windows PowerShell:

```powershell
Copy-Item .env.example .env
```

macOS / Linux:

```bash
cp .env.example .env
```

## What Is Already In The Repo

Included for inspection:
- source code
- tests
- sample input files
- generated sample outputs in `out/test1` through `out/test4`

Useful files:
- [README.md](../README.md)
- [docs/ARCHITECTURE.md](ARCHITECTURE.md)
- [docs/OUTPUTS.md](OUTPUTS.md)
- [docs/REPO_MAP.md](REPO_MAP.md)

## Exit Behavior

- `uv run pytest -q` returns non-zero if tests fail.
- `cli.py` returns non-zero for invalid inputs such as bad dates or bad time strings.
- `run_tests.py` is intended as a batch artifact generator for the provided samples.
