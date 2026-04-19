# Repo Map

This file gives a quick machine-friendly overview of the repository structure.

## Root Files

| Path | Purpose |
| --- | --- |
| `README.md` | Main entry point and quick start |
| `pyproject.toml` | Cross-platform dependency definition for `uv sync` |
| `requirements.txt` | Pinned dependency list |
| `cli.py` | Main CLI entry point |
| `run_tests.py` | Batch runner for sample inputs |
| `models.py` | Pydantic models and settings |
| `pipeline.py` | Main orchestration logic |
| `output_generators.py` | Markdown, JSON, HTML map, and PDF generation |
| `pdf_template.html` | Jinja2 template used for PDF rendering |
| `approach.md` | Additional implementation notes |

## Core Service Modules

| Path | Purpose |
| --- | --- |
| `geocoding.py` | Location geocoding |
| `places.py` | Place details and enrichment |
| `llm.py` | OpenRouter-backed structured LLM calls |
| `routing.py` | Transit matrix generation |
| `optimizer.py` | Route ordering |
| `scheduler.py` | Timed stop scheduling and validation |
| `weather.py` | Weather lookup |
| `history.py` | Repeat-visit tracking |

## Tests

| Path | Purpose |
| --- | --- |
| `tests/test_scheduler.py` | Scheduler invariants and regressions |
| `tests/test_cli_prompts.py` | CLI prompt behavior |
| `tests/test_presentation.py` | Presentation and rendering assertions |

## Input Data

| Path | Purpose |
| --- | --- |
| `email_ready_samples/test1.txt` | Sample input 1 |
| `email_ready_samples/test2.txt` | Sample input 2 |
| `email_ready_samples/test3.txt` | Sample input 3 |
| `email_ready_samples/test4.txt` | Sample input 4 |

## Generated Artifacts

| Path | Purpose |
| --- | --- |
| `out/test1/` | Generated artifacts for sample 1 |
| `out/test2/` | Generated artifacts for sample 2 |
| `out/test3/` | Generated artifacts for sample 3 |
| `out/test4/` | Generated artifacts for sample 4 |

## Recommended Files For Review

If you only read a few files, use this order:

1. `README.md`
2. `docs/AUTOMATED_EVAL.md`
3. `docs/OUTPUTS.md`
4. `pipeline.py`
5. `scheduler.py`
6. `tests/test_scheduler.py`
