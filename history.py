"""
Visit history: tracks which locations this planner has generated plans for,
stored in a local .planner_history.json file in the project root.

Used to surface "you've planned a visit to X before" warnings so club
outings don't accidentally repeat the same spots every semester.
"""
from __future__ import annotations

import json
import logging
from datetime import date, datetime
from typing import Optional

from models import PROJECT_ROOT

logger = logging.getLogger(__name__)

_HISTORY_FILE = PROJECT_ROOT / ".planner_history.json"


def _load() -> dict:
    if not _HISTORY_FILE.exists():
        return {}
    try:
        return json.loads(_HISTORY_FILE.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _save(data: dict) -> None:
    try:
        _HISTORY_FILE.write_text(
            json.dumps(data, indent=2, default=str), encoding="utf-8"
        )
    except Exception as e:
        logger.warning(f"Could not save visit history: {e}")


def check_repeats(location_names: list[str]) -> list[str]:
    """Return names from location_names that appear in visit history."""
    data = _load()
    return [name for name in location_names if name.lower().strip() in data]


def get_last_visited(location_name: str) -> Optional[str]:
    """Return the ISO date string when this location was last planned, or None."""
    data = _load()
    entry = data.get(location_name.lower().strip())
    return entry.get("last_planned") if isinstance(entry, dict) else None


def record_visit(location_names: list[str], trip_date: Optional[date] = None) -> None:
    """Mark these locations as planned for the given date (defaults to today)."""
    data = _load()
    today = (trip_date or datetime.now().date()).isoformat()
    for name in location_names:
        key = name.lower().strip()
        entry = data.get(key, {"times_planned": 0})
        entry["last_planned"] = today
        entry["times_planned"] = entry.get("times_planned", 0) + 1
        entry["display_name"] = name
        data[key] = entry
    _save(data)


def format_repeat_warning(repeats: list[str]) -> str:
    """Human-readable warning for repeated locations."""
    if not repeats:
        return ""
    data = _load()
    lines = []
    for name in repeats:
        entry = data.get(name.lower().strip(), {})
        last = entry.get("last_planned", "previously")
        n = entry.get("times_planned", 1)
        lines.append(f"  • {name} (planned {n}x, last: {last})")
    return (
        "⚠️  Repeat locations detected — your club has visited these before:\n"
        + "\n".join(lines)
        + "\n   Consider swapping them for fresh stops, or keep them if intentional."
    )
