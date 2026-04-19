"""
cli.py - single-command NYC day trip planner for tech@nyu club outings.

Usage:
    uv run python cli.py locations.txt out/plan.pdf [OPTIONS]

All options are optional. If key trip details are omitted, the CLI asks for
them in the terminal before falling back to sensible defaults.
"""
from __future__ import annotations

import asyncio
import sys
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Optional

import typer
from rich.console import Console
from rich.panel import Panel
from rich.progress import Progress, SpinnerColumn, TextColumn, TimeElapsedColumn
from rich.table import Table

from models import MealPreferences, PlanRequest, TransitThresholds, UserPreferences
from output_generators import render_pdf, save_outputs
from pipeline import run_pipeline

app = typer.Typer(
    name="nyc-planner",
    help="NYC day trip planner for tech@nyu club outings.",
    add_completion=False,
)
console = Console()

DEFAULT_START_TIME = "09:00"
DEFAULT_END_TIME = "21:00"


@dataclass
class InteractiveAnswers:
    trip_date: date
    start_time: str
    end_time: str
    budget: Optional[float]
    group_size: int


def _valid_time(value: str) -> bool:
    try:
        datetime.strptime(value, "%H:%M")
    except ValueError:
        return False
    return True


def ask_interactive_questions(
    *,
    trip_date: Optional[date],
    start_time: Optional[str],
    end_time: Optional[str],
    budget: Optional[float],
    group_size: Optional[int],
) -> InteractiveAnswers:
    """
    Ask for missing trip details in the terminal.

    Only missing values are prompted for. In non-interactive shells we skip
    prompts and fall back to defaults so batch runs do not hang.
    """
    resolved_date = trip_date or date.today()
    resolved_start = start_time or DEFAULT_START_TIME
    resolved_end = end_time or DEFAULT_END_TIME
    resolved_budget = budget
    resolved_group = group_size if group_size is not None else 1

    if not sys.stdin.isatty():
        return InteractiveAnswers(
            trip_date=resolved_date,
            start_time=resolved_start,
            end_time=resolved_end,
            budget=resolved_budget,
            group_size=resolved_group,
        )

    missing_any = any(
        value is None for value in (trip_date, start_time, end_time, budget, group_size)
    )
    if not missing_any:
        return InteractiveAnswers(
            trip_date=resolved_date,
            start_time=resolved_start,
            end_time=resolved_end,
            budget=resolved_budget,
            group_size=resolved_group,
        )

    console.print("\n[bold cyan]Trip Details[/]\n")

    if trip_date is None:
        console.print("What date is the trip?")
        console.print(
            f"[dim](Default: {resolved_date.isoformat()} - just press Enter to skip)[/]"
        )
        raw_date = input("Trip date (YYYY-MM-DD): ").strip()
        if not raw_date:
            console.print(
                f"[dim]Using default trip date: {resolved_date.isoformat()}.[/]"
            )
        else:
            try:
                resolved_date = date.fromisoformat(raw_date)
            except ValueError:
                console.print(
                    f"[yellow]Invalid date. Using default ({resolved_date.isoformat()}).[/]"
                )
        console.print()

    if start_time is None:
        console.print("When should the day start?")
        console.print(
            f"[dim](Default: {resolved_start} - just press Enter to skip)[/]"
        )
        raw_start = input("Start time (HH:MM): ").strip()
        if not raw_start:
            console.print(f"[dim]Using default start time: {resolved_start}.[/]")
        elif _valid_time(raw_start):
            resolved_start = raw_start
        else:
            console.print(
                f"[yellow]Invalid time. Using default start time ({resolved_start}).[/]"
            )
        console.print()

    if end_time is None:
        console.print("When should the day end?")
        console.print(
            f"[dim](Default: {resolved_end} - just press Enter to skip)[/]"
        )
        raw_end = input("End time (HH:MM): ").strip()
        if not raw_end:
            console.print(f"[dim]Using default end time: {resolved_end}.[/]")
        elif _valid_time(raw_end):
            resolved_end = raw_end
        else:
            console.print(
                f"[yellow]Invalid time. Using default end time ({resolved_end}).[/]"
            )
        console.print()

    if group_size is None:
        console.print("How many people are in your group?")
        console.print("[dim](Default: 1 person - just press Enter to skip)[/]")
        raw_group = input("Group size: ").strip()
        if not raw_group:
            console.print("[dim]Using default group size: 1.[/]")
        else:
            try:
                resolved_group = int(raw_group)
                if resolved_group < 1:
                    console.print(
                        "[yellow]Group size must be at least 1. Using default (1).[/]"
                    )
                    resolved_group = 1
            except ValueError:
                console.print("[yellow]Invalid input. Using default (1).[/]")
                resolved_group = 1
        console.print()

    if budget is None:
        console.print("What's your per-person admission budget in USD?")
        console.print("[dim](Default: no budget cap - just press Enter to skip)[/]")
        raw_budget = input("Budget per person: ").strip()
        if not raw_budget:
            console.print("[dim]Using default budget: no cap.[/]")
        else:
            try:
                resolved_budget = float(raw_budget)
                if resolved_budget < 0:
                    console.print(
                        "[yellow]Budget must be non-negative. Using default (no cap).[/]"
                    )
                    resolved_budget = None
            except ValueError:
                console.print("[yellow]Invalid input. Using default (no cap).[/]")
                resolved_budget = None
        console.print()

    return InteractiveAnswers(
        trip_date=resolved_date,
        start_time=resolved_start,
        end_time=resolved_end,
        budget=resolved_budget,
        group_size=resolved_group,
    )


@app.command()
def main(
    locations_file: Path = typer.Argument(
        ..., help="Plain-text file with one NYC location per line."
    ),
    output_pdf: Path = typer.Argument(
        ..., help="Where to save the PDF (e.g. out/plan.pdf)."
    ),
    start: Optional[str] = typer.Option(
        None,
        "--start",
        help="Day start time (HH:MM). If omitted, the terminal prompt asks first.",
    ),
    end: Optional[str] = typer.Option(
        None,
        "--end",
        help="Day end time (HH:MM). If omitted, the terminal prompt asks first.",
    ),
    pace: str = typer.Option(
        "moderate",
        "--pace",
        help="Visit pace: relaxed (+40%% time) | moderate | fast (-30%% time).",
    ),
    date_str: Optional[str] = typer.Option(
        None,
        "--date",
        help="Trip date (YYYY-MM-DD). If omitted, the terminal prompt asks first.",
    ),
    group: Optional[int] = typer.Option(
        None, "--group", "-g", help="Number of people in the group."
    ),
    club: str = typer.Option(
        "tech@nyu",
        "--club",
        help="Club name - appears in the narrative and PDF header.",
    ),
    accessibility: bool = typer.Option(
        False, "--accessibility", help="Surface wheelchair accessibility info per stop."
    ),
    budget: Optional[float] = typer.Option(
        None,
        "--budget",
        help="Per-person admission budget in USD. Expensive stops are triaged to fit.",
    ),
    must_see: Optional[str] = typer.Option(
        None,
        "--must-see",
        help='Comma-separated locations that are never triaged (e.g. "MoMA,Central Park").',
    ),
    no_meals: bool = typer.Option(False, "--no-meals", help="Skip meal suggestions."),
    meal_budget: str = typer.Option(
        "$$",
        "--meal-budget",
        help="Meal price range: $ | $$ | $$$ | $$$$",
    ),
    cuisine: Optional[str] = typer.Option(
        None,
        "--cuisine",
        help='Comma-separated cuisine preferences (e.g. "Japanese,Italian").',
    ),
    dietary: Optional[str] = typer.Option(
        None,
        "--dietary",
        help='Comma-separated dietary restrictions (e.g. "vegan,halal,gluten-free").',
    ),
    walk_max: float = typer.Option(
        0.5, "--walk-max", help="Max walking distance in miles before switching to subway."
    ),
    subway_max: float = typer.Option(
        8.0, "--subway-max", help="Max subway distance in miles before switching to rideshare."
    ),
    multi_day: bool = typer.Option(
        False, "--multi-day", help="Let LLM split a large location list across multiple days."
    ),
    interests: Optional[str] = typer.Option(
        None,
        "--interests",
        help='Comma-separated interests for triage bias (e.g. "photography,street food").',
    ),
    from_location: Optional[str] = typer.Option(
        None, "--from", help='Starting location (e.g. "NYU Tandon, Brooklyn").'
    ),
    also_save_md: bool = typer.Option(
        False, "--save-md", help="Also save plan.md, plan.json, map.html alongside the PDF."
    ),
) -> None:
    """Generate an optimized NYC day trip PDF from a list of locations."""

    if not locations_file.exists():
        console.print(f"[red]Error:[/] File not found: {locations_file}")
        raise typer.Exit(1)

    locations = [
        line.strip()
        for line in locations_file.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    if not locations:
        console.print("[red]Error:[/] No locations found in the input file.")
        raise typer.Exit(1)

    output_pdf.parent.mkdir(parents=True, exist_ok=True)

    trip_date: Optional[date] = None
    if date_str:
        try:
            trip_date = date.fromisoformat(date_str)
        except ValueError:
            console.print(
                f"[red]Error:[/] Invalid date format '{date_str}' - use YYYY-MM-DD."
            )
            raise typer.Exit(1)

    answers = ask_interactive_questions(
        trip_date=trip_date,
        start_time=start,
        end_time=end,
        budget=budget,
        group_size=group,
    )
    trip_date = answers.trip_date
    start = answers.start_time
    end = answers.end_time
    budget = answers.budget
    group = answers.group_size

    if not _valid_time(start):
        console.print(f"[red]Error:[/] Invalid start time '{start}' - use HH:MM.")
        raise typer.Exit(1)
    if not _valid_time(end):
        console.print(f"[red]Error:[/] Invalid end time '{end}' - use HH:MM.")
        raise typer.Exit(1)
    if group < 1:
        console.print("[red]Error:[/] Group size must be at least 1.")
        raise typer.Exit(1)
    if budget is not None and budget < 0:
        console.print("[red]Error:[/] Budget must be non-negative.")
        raise typer.Exit(1)

    prefs = UserPreferences(
        start_time=start,
        end_time=end,
        pace=pace,
        starting_location=from_location or None,
        group_size=group,
        club_name=club,
        accessibility_needs=accessibility,
        budget_per_person_usd=budget,
        must_see_locations=[s.strip() for s in must_see.split(",")] if must_see else [],
        interests=[s.strip() for s in interests.split(",")] if interests else [],
        multi_day=multi_day,
        trip_date=trip_date,
        transit_thresholds=TransitThresholds(
            walk_max_miles=walk_max,
            subway_max_miles=subway_max,
        ),
        meal_preferences=MealPreferences(
            include_meals=not no_meals,
            budget=meal_budget,
            cuisine_preferences=[s.strip() for s in cuisine.split(",")] if cuisine else [],
            dietary_restrictions=[s.strip() for s in dietary.split(",")] if dietary else [],
        ),
    )

    group_str = f"{group} people" if group > 1 else "solo"
    budget_str = f"${budget:.0f}/person" if budget is not None else "no cap"
    console.print(
        Panel.fit(
            f"[bold cyan]{club}[/] NYC Day Trip Planner\n\n"
            f"[dim]Locations:[/]  {len(locations)} stops from [cyan]{locations_file.name}[/]\n"
            f"[dim]Date:[/]       {trip_date.isoformat()}\n"
            f"[dim]Time:[/]       {start} - {end}  |  pace: {pace}\n"
            f"[dim]Group:[/]      {group_str}\n"
            f"[dim]Budget:[/]     {budget_str}\n"
            + (f"[dim]Must-see:[/]   {must_see}\n" if must_see else "")
            + (f"[dim]Dietary:[/]    {dietary}\n" if dietary else ""),
            border_style="blue",
            title="[bold]Planning your outing[/]",
        )
    )

    async def _run() -> None:
        with Progress(
            SpinnerColumn(),
            TextColumn("[progress.description]{task.description}"),
            TimeElapsedColumn(),
            console=console,
            transient=True,
        ) as progress:
            task = progress.add_task("Running pipeline...", total=None)

            req = PlanRequest(locations=locations, preferences=prefs)
            plan = await run_pipeline(req)

            progress.update(task, description="Rendering PDF...")
            await render_pdf(plan, output_pdf)

            if also_save_md:
                save_outputs(plan, output_pdf.parent)

        table = Table(show_header=True, header_style="bold cyan", box=None)
        table.add_column("", style="dim")
        table.add_column("")

        for day in plan.days:
            non_meal = [stop for stop in day.stops if not stop.is_meal_stop]
            triaged = day.triaged_locations
            total_cost = day.total_estimated_cost_usd

            table.add_row("Day", str(day.day_number))
            table.add_row("Date", day.date.isoformat() if day.date else "-")
            table.add_row("Title", day.title)
            table.add_row("Stops scheduled", str(len(non_meal)))
            table.add_row("Triaged", str(len(triaged)))
            table.add_row("Transit", f"{day.total_transit_minutes} min")
            table.add_row("Walking", f"{day.total_walking_km:.1f} km")
            if total_cost > 0:
                per_person = total_cost / max(1, group)
                table.add_row(
                    "Est. cost",
                    f"${total_cost:.0f} total  (${per_person:.0f}/person)",
                )

        console.print()
        console.print(table)
        console.print()

        elapsed = plan.metadata.generation_time_seconds
        console.print(
            f"[green][OK][/] PDF saved -> [cyan]{output_pdf}[/]  "
            f"[dim]({elapsed:.1f}s - LLM: {plan.metadata.llm_model_used})[/]"
        )

        if also_save_md:
            console.print(
                f"[green][OK][/] Also saved plan.md, plan.json, map.html -> [cyan]{output_pdf.parent}[/]"
            )

    asyncio.run(_run())


if __name__ == "__main__":
    app()
