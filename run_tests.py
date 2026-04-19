"""
run_tests.py — batch runner for all four sample test cases.

Reads each file from email_ready_samples/, runs the planning pipeline,
and saves plan.md, plan.json, map.html, and plan.pdf to out/test<N>/.

Usage:
    uv run python run_tests.py [--pdf]

Flags:
    --pdf   Also render a PDF via Playwright (requires `playwright install chromium`)
"""
from __future__ import annotations

import asyncio
import os
import sys
import time
from pathlib import Path

from jinja2 import Environment, FileSystemLoader
from models import (
    MealPreferences,
    PlanRequest,
    TransitThresholds,
    UserPreferences,
)
from engine import run_pipeline
from output_generators import save_outputs

PROJECT_ROOT = Path(__file__).resolve().parent
SAMPLES_DIR = PROJECT_ROOT / "email_ready_samples"
OUT_DIR = PROJECT_ROOT / "out"

SAMPLE_FILES = [
    ("test1", SAMPLES_DIR / "test1.txt"),
    ("test2", SAMPLES_DIR / "test2.txt"),
    ("test3", SAMPLES_DIR / "test3.txt"),
    ("test4", SAMPLES_DIR / "test4.txt"),
]

DEFAULT_PREFS = UserPreferences(
    start_time="09:00",
    end_time="21:00",
    pace="moderate",
    starting_location=None,
    transit_thresholds=TransitThresholds(walk_max_miles=0.5, subway_max_miles=8.0),
    meal_preferences=MealPreferences(
        include_meals=True,
        budget="$$",
        cuisine_preferences=[],
    ),
)


async def run_single(name: str, path: Path, render_pdf: bool) -> None:
    if not path.exists():
        print(f"  [SKIP] {path} not found")
        return

    locations = [ln.strip() for ln in path.read_text(encoding="utf-8").splitlines() if ln.strip()]
    print(f"\n{'='*60}")
    print(f"  {name.upper()}: {len(locations)} locations — {', '.join(locations)}")
    print(f"{'='*60}")

    t0 = time.time()
    req = PlanRequest(locations=locations, preferences=DEFAULT_PREFS)
    plan = await run_pipeline(req)
    elapsed = time.time() - t0

    out_dir = OUT_DIR / name
    save_outputs(plan, out_dir)

    total_stops = sum(
        len([s for s in d.stops if not s.is_meal_stop]) for d in plan.days
    )
    total_triaged = sum(len(d.triaged_locations) for d in plan.days)
    print(f"  [OK] plan.md, plan.json, map.html -> {out_dir}")
    print(f"    {total_stops} stops scheduled, {total_triaged} triaged  ({elapsed:.1f}s)")

    if render_pdf:
        await _render_pdf(plan, out_dir)


async def _render_pdf(plan, out_dir: Path) -> None:
    try:
        from playwright.async_api import async_playwright

        template_dir = str(PROJECT_ROOT)
        env = Environment(loader=FileSystemLoader(template_dir))
        template = env.get_template("pdf_template.html")
        html_content = template.render(plan=plan)

        pdf_path = out_dir / "plan.pdf"
        async with async_playwright() as p:
            browser = await p.chromium.launch(headless=True)
            page = await browser.new_page()
            await page.set_content(html_content, wait_until="networkidle")
            await page.pdf(
                path=str(pdf_path),
                format="A4",
                print_background=True,
                margin={"top": "0", "right": "0", "bottom": "0", "left": "0"},
            )
            await browser.close()
        print(f"  [OK] plan.pdf -> {pdf_path}")
    except ImportError:
        print("  [SKIP] PDF: install playwright and run `playwright install chromium`")
    except Exception as e:
        print(f"  [WARN] PDF generation failed: {e}")


async def main() -> None:
    render_pdf = "--pdf" in sys.argv

    print("NYC Day Trip Planner — Batch Test Runner")
    print(f"Output directory: {OUT_DIR}")
    if render_pdf:
        print("PDF rendering: enabled")

    for name, path in SAMPLE_FILES:
        await run_single(name, path, render_pdf)

    print(f"\n{'='*60}")
    print("All tests complete. Results in out/test1 through out/test4.")
    print("=" * 60)


if __name__ == "__main__":
    asyncio.run(main())
