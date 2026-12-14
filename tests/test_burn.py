"""All-time token tracking and the burn dashboard."""

from __future__ import annotations

import io
import json
from datetime import datetime, timedelta, timezone

from rich.console import Console

from csage import burn, burn_view
from csage.usage_bars import Palette


def _iso(when: datetime) -> str:
    return when.strftime("%Y-%m-%dT%H:%M:%SZ")


def _transcript(home, name: str, msg_id: str, when: datetime, owner: str, out: int = 40):
    folder = home / ".claude" / "projects" / "p"
    folder.mkdir(parents=True, exist_ok=True)
    records = [
        {"type": "session-owner", "accountUuid": owner, "organizationUuid": ""},
        {"type": "user", "timestamp": _iso(when), "message": {"content": "hi"}},
        {"type": "assistant", "timestamp": _iso(when), "message": {
            "id": msg_id, "model": "claude-opus-5-5", "usage": {
                "input_tokens": 1, "cache_read_input_tokens": 20,
                "cache_creation_input_tokens": 300, "output_tokens": out}}},
    ]
    path = folder / f"{name}.jsonl"
    path.write_text("".join(json.dumps(r, separators=(",", ":")) + "\n" for r in records))
    return path


def _accounts(added: datetime) -> dict:
    return {
        "1": {"email": "a@x.com", "uuid": "ua", "organizationUuid": "", "added": _iso(added)},
        "2": {"email": "b@x.com", "uuid": "ub", "organizationUuid": "", "added": _iso(added)},
    }


def test_totals_survive_deleted_transcripts_and_are_not_doubled(temp_home, tmp_path):
    now = datetime.now(timezone.utc)
    path = _transcript(temp_home, "s1", "m1", now - timedelta(days=60), "ub")
    accounts = _accounts(now - timedelta(days=1))

    burn.collect(tmp_path, accounts, "1")
    burn.collect(tmp_path, accounts, "1")
    path.unlink()
    burn.collect(tmp_path, accounts, "1")
    summary = burn.summarise(tmp_path)

    # Older than the accounts, so credited to the session's owner, not slot 1.
    b = summary["accounts"][burn.account_key("b@x.com", "")]
    assert b["all"]["total"] == 361 and b["all"]["calls"] == 1
    assert b["week"]["total"] == 0
    assert summary["total"]["all"]["total"] == 361


def test_unknown_owner_before_tracking_is_not_guessed(temp_home, tmp_path):
    now = datetime.now(timezone.utc)
    _transcript(temp_home, "s1", "m1", now - timedelta(days=60), "stranger")

    burn.collect(tmp_path, _accounts(now), "1")

    assert list(burn.summarise(tmp_path)["accounts"]) == [burn.UNKNOWN]


def test_dashboard_fits_narrow_and_wide_terminals(temp_home, tmp_path):
    now = datetime.now(timezone.utc)
    _transcript(temp_home, "s1", "m1", now, "ua")
    burn.collect(tmp_path, _accounts(now - timedelta(days=1)), "1")
    rows = [{"number": 1, "email": "a@x.com", "organizationUuid": "", "active": True,
             "usageStatus": "ok", "usage": {"fiveHour": {"pct": 42.0, "countdown": "2h"}}}]

    for width in (60, 92):
        out = io.StringIO()
        console = Console(file=out, width=width, color_system=None)
        console.print(burn_view.render(
            burn.summarise(tmp_path), rows, Palette.DARK, width, now.timestamp()))
        text = out.getvalue()
        assert "a@x.com" in text and "42%" in text
        assert max(len(line) for line in text.splitlines()) <= width


def test_slot_totals_feed_the_account_cards(temp_home, tmp_path):
    now = datetime.now(timezone.utc)
    _transcript(temp_home, "s1", "m1", now, "ua")
    accounts = _accounts(now - timedelta(days=1))

    class Switcher:
        backup_dir = tmp_path

        def _get_sequence_data(self):
            return {"accounts": accounts}

        def current_account_number(self):
            return "1"

    assert burn.slot_totals(Switcher()) == {"1": {"today": 361, "month": 361, "all": 361}}
    assert burn.slot_totals(object()) == {}


def test_an_account_added_later_gets_its_old_sessions(temp_home, tmp_path):
    now = datetime.now(timezone.utc)
    _transcript(temp_home, "s1", "m1", now - timedelta(days=60), "ub")
    accounts = _accounts(now - timedelta(days=1))

    burn.collect(tmp_path, {"1": accounts["1"]}, "1")
    assert list(burn.summarise(tmp_path)["accounts"]) == [burn.UNKNOWN]
    burn.collect(tmp_path, accounts, "1")

    assert list(burn.summarise(tmp_path)["accounts"]) == [burn.account_key("b@x.com", "")]


def test_unknown_history_can_be_assigned_and_undone(temp_home, tmp_path):
    now = datetime.now(timezone.utc)
    _transcript(temp_home, "s1", "m1", now - timedelta(days=60), "stranger")
    _transcript(temp_home, "s2", "m2", now - timedelta(days=50), "stranger")
    accounts = _accounts(now)
    burn.collect(tmp_path, accounts, "1")
    key = burn.account_key("b@x.com", "")

    cut = (now - timedelta(days=55)).timestamp()
    assert burn.assign(tmp_path, key, before=cut) == (1, 361)
    burn.collect(tmp_path, accounts, "1")  # a later read keeps the choice

    split = burn.summarise(tmp_path)["accounts"]
    assert split[key]["all"]["total"] == 361 and split[key]["assigned"] == 361
    assert split[burn.UNKNOWN]["all"]["total"] == 361
    assert burn.unassign(tmp_path) == (1, 361)
    assert list(burn.summarise(tmp_path)["accounts"]) == [burn.UNKNOWN]


def test_months_reach_further_back_than_the_daily_chart(temp_home, tmp_path):
    now = datetime.now(timezone.utc)
    old = now - timedelta(days=100)
    _transcript(temp_home, "s1", "m1", old, "ua")
    _transcript(temp_home, "s2", "m2", now, "ua")
    burn.collect(tmp_path, _accounts(now), "1")
    summary = burn.summarise(tmp_path, 42)

    month = old.astimezone().strftime("%Y-%m")
    assert summary["months"][month] == 361 and sum(summary["months"].values()) == 722
    out = io.StringIO()
    Console(file=out, width=80, color_system=None).print(
        burn_view.render(summary, [], Palette.DARK, 80, now.timestamp()))
    assert old.astimezone().strftime("%b %Y") in out.getvalue()


def test_months_include_unknown_history_and_quiet_months(temp_home, tmp_path):
    when = datetime(2026, 8, 22, 12, tzinfo=timezone.utc)
    _transcript(temp_home, "s1", "m1", when, "stranger")
    _transcript(temp_home, "s2", "m2", when.replace(month=11), "stranger")
    # Both accounts were added long after these requests were made.
    burn.collect(tmp_path, _accounts(when.replace(month=12)), "1")

    summary = burn.summarise(tmp_path)

    assert list(summary["accounts"]) == [burn.UNKNOWN]
    assert summary["months"] == {"2026-08": 361, "2026-09": 0, "2026-10": 0, "2026-11": 361}
