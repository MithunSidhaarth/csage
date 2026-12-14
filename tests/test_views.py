"""The token burn view (``burn_view``) at awkward widths and states."""

from __future__ import annotations

import io
import time
from datetime import date, timedelta
from pathlib import Path

import pytest
from rich.cells import cell_len
from rich.console import Console

from csage import burn_view, printer
from csage.usage_bars import Palette

EMAIL = "a.very.long.address+claude@some-long-company-domain.example.com"


def _summary(days: int = 42, daily: list[int] | None = None) -> dict:
    span = {"input": 10**7, "cache_read": 9 * 10**8, "cache_write": 5 * 10**7,
            "output": 10**7, "total": 10**9, "calls": 123456}
    account = {name: dict(span) for name in ("today", "week", "month", "all")}
    account |= {"daily": [0] * days, "assigned": 0}
    today = date(2026, 12, 14)
    return {
        "accounts": {f"{EMAIL}|": account},
        "total": {name: dict(span) for name in ("today", "week", "month", "all")},
        "days": [(today - timedelta(days=days - 1 - i)).isoformat() for i in range(days)],
        "daily": daily or [10**6] * days,
        "months": {"2026-11": 10**8, "2026-12": 9 * 10**8},
        "models": {"claude-opus-4-1": 10**9, "<synthetic>": 0},
        "firstSeen": time.time() - 90 * 86400,
    }


def _row(**usage) -> dict:
    return {"number": 1, "email": EMAIL, "organizationUuid": "", "active": True,
            "usageStatus": "ok", "usage": usage or {
                "fiveHour": {"pct": 99.0, "countdown": "23h 59m"},
                "sevenDay": {"pct": 100.0, "countdown": "6d 23h"}}}


def _render(width: int, summary: dict | None = None, row: dict | None = None) -> list[str]:
    console = Console(file=io.StringIO(), width=width, color_system=None)
    console.print(burn_view.render(
        summary or _summary(), [row or _row()], Palette.DARK, width, time.time()))
    return console.file.getvalue().splitlines()


@pytest.mark.parametrize("width", [40, 50, 59, 60, 80, 200])
def test_bars_and_chart_rows_are_never_wrapped(width):
    lines = _render(width)
    assert max(map(cell_len, lines)) == min(width, 92)
    # A wrapped row leaves its tail alone on the next line, without its label.
    for line in lines:
        text = line.strip("│ ")
        if text.startswith("▇") and "●" not in text:
            assert "%" in text or len(text) >= min(width, 92) - 8, line
    assert any("5 hour" in line and "99%" in line and "23h 59m" in line for line in lines)
    assert sum("today" in line and "Dec" not in line for line in lines) >= 1


def test_long_email_is_shown_whole():
    out = "".join(line.strip("│ ") for line in _render(60))
    assert EMAIL in out


def test_window_past_its_reset_shows_no_figure():
    row = _row(fiveHour={"pct": 99.0, "countdown": "0m", "resetsAt": "2020-01-01T00:00:00Z"})
    line = next(line for line in _render(80, row=row) if "5 hour" in line)
    assert "99%" not in line and "has reset" in line


def test_chart_peak_is_that_of_the_days_drawn():
    values = [5 * 10**9] + [10**6] * 89  # the big day is too old to fit
    title = next(line for line in _render(60, _summary(90, values)) if "peak" in line)
    assert "peak 1.0M" in title


def test_models_without_tokens_are_left_out():
    assert not any("synthetic" in line for line in _render(80))


@pytest.mark.parametrize("path, shown", [
    ("/home/kc", "~"),
    ("/home/kc/proj", "~/proj"),
    ("/home/kc-work/proj", "/home/kc-work/proj"),
])
def test_abbreviate_path_needs_a_whole_component(monkeypatch, path, shown):
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: "/home/kc"))
    assert printer.abbreviate_path(path) == shown
