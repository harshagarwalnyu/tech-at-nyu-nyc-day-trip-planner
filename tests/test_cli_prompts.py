from __future__ import annotations

from datetime import date
from io import StringIO

from rich.console import Console

import cli


class _TTYInput:
    def isatty(self) -> bool:
        return True


def test_interactive_questions_use_defaults_when_skipped(monkeypatch) -> None:
    prompts = iter(["", "", "", "", ""])
    test_console = Console(file=StringIO(), record=True)

    monkeypatch.setattr(cli, "console", test_console)
    monkeypatch.setattr(cli.sys, "stdin", _TTYInput())
    monkeypatch.setattr("builtins.input", lambda _prompt="": next(prompts))

    answers = cli.ask_interactive_questions(
        trip_date=None,
        start_time=None,
        end_time=None,
        budget=None,
        group_size=None,
    )

    assert answers.trip_date == date.today()
    assert answers.start_time == cli.DEFAULT_START_TIME
    assert answers.end_time == cli.DEFAULT_END_TIME
    assert answers.budget is None
    assert answers.group_size == 1

    output = test_console.export_text()
    assert "Using default trip date:" in output
    assert "Using default start time:" in output
    assert "Using default end time:" in output
    assert "Using default group size: 1." in output
    assert "Using default budget: no cap." in output


def test_interactive_questions_skip_prompts_when_values_provided(monkeypatch) -> None:
    test_console = Console(file=StringIO(), record=True)

    monkeypatch.setattr(cli, "console", test_console)
    monkeypatch.setattr(cli.sys, "stdin", _TTYInput())

    def _fail_if_called(_prompt: str = "") -> str:
        raise AssertionError("input() should not be called when all values are provided")

    monkeypatch.setattr("builtins.input", _fail_if_called)

    answers = cli.ask_interactive_questions(
        trip_date=date(2026, 4, 19),
        start_time="10:00",
        end_time="18:30",
        budget=25.0,
        group_size=4,
    )

    assert answers.trip_date == date(2026, 4, 19)
    assert answers.start_time == "10:00"
    assert answers.end_time == "18:30"
    assert answers.budget == 25.0
    assert answers.group_size == 4
