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
import sys
import time
from pathlib import Path

from rich.console import Console
from rich.panel import Panel
from rich.progress import BarColumn, MofNCompleteColumn, Progress, TextColumn, TimeElapsedColumn
from rich.table import Table

from models import (
    MealPreferences,
    PlanRequest,
    TransitThresholds,
    UserPreferences,
)
from output_generators import render_pdf, save_outputs
from pipeline import run_pipeline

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

console = Console()


async def run_single(
    name: str,
    path: Path,
    with_pdf: bool,
    progress: Progress,
    task_id: int,
) -> dict:
    """Run one test case and return a summary dict for the final table."""
    if not path.exists():
        progress.update(task_id, description=f"[yellow]{name}: missing file[/]")
        progress.advance(task_id)
        return {"name": name, "status": "SKIP", "stops": "-", "triaged": "-", "secs": "-"}

    locations = [ln.strip() for ln in path.read_text(encoding="utf-8").splitlines() if ln.strip()]
    progress.update(task_id, description=f"[cyan]{name}: {len(locations)} locs — planning...[/]")

    t0 = time.time()
    req = PlanRequest(locations=locations, preferences=DEFAULT_PREFS)
    plan = await run_pipeline(req)
    elapsed = time.time() - t0

    out_dir = OUT_DIR / name
    save_outputs(plan, out_dir)

    total_stops = sum(len([s for s in d.stops if not s.is_meal_stop]) for d in plan.days)
    total_triaged = sum(len(d.triaged_locations) for d in plan.days)

    pdf_status = "-"
    if with_pdf:
        progress.update(task_id, description=f"[cyan]{name}: rendering PDF...[/]")
        try:
            await render_pdf(plan, out_dir / "plan.pdf")
            pdf_status = "✓"
        except ImportError:
            pdf_status = "skipped (install playwright)"
        except Exception as e:
            pdf_status = f"failed: {e}"

    progress.update(task_id, description=f"[green]{name}: done[/]")
    progress.advance(task_id)

    return {
        "name": name,
        "status": "OK",
        "stops": str(total_stops),
        "triaged": str(total_triaged),
        "secs": f"{elapsed:.1f}",
        "pdf": pdf_status,
    }


def _results_table(results: list[dict], with_pdf: bool) -> Table:
    table = Table(title="Run Summary", show_header=True, header_style="bold cyan")
    table.add_column("Test", style="magenta", no_wrap=True)
    table.add_column("Status", justify="center")
    table.add_column("Stops", justify="right")
    table.add_column("Triaged", justify="right")
    table.add_column("Seconds", justify="right")
    if with_pdf:
        table.add_column("PDF", justify="center")
    for r in results:
        row = [r["name"], r["status"], r["stops"], r["triaged"], r["secs"]]
        if with_pdf:
            row.append(r.get("pdf", "-"))
        table.add_row(*row)
    return table


async def main() -> None:
    with_pdf = "--pdf" in sys.argv

    console.print(Panel.fit(
        "[bold]NYC Day Trip Planner[/] — Batch Test Runner\n"
        f"Output dir: [cyan]{OUT_DIR}[/]\n"
        f"PDF rendering: [{'green]ON[/' if with_pdf else 'yellow]OFF[/'}]",
        border_style="blue",
    ))

    with Progress(
        TextColumn("[progress.description]{task.description}"),
        BarColumn(),
        MofNCompleteColumn(),
        TimeElapsedColumn(),
        console=console,
        transient=False,
    ) as progress:
        task_ids = {
            name: progress.add_task(f"[dim]{name}: queued[/]", total=1)
            for name, _ in SAMPLE_FILES
        }
        results = await asyncio.gather(
            *(
                run_single(name, path, with_pdf, progress, task_ids[name])
                for name, path in SAMPLE_FILES
            )
        )

    console.print()
    console.print(_results_table(results, with_pdf))
    console.print("\n[dim]Results in[/]", OUT_DIR)


if __name__ == "__main__":
    asyncio.run(main())
