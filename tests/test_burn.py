"""All-time token tracking and the burn dashboard."""

from __future__ import annotations

import io
import json
import os
import sqlite3
from datetime import datetime, timedelta, timezone

import pytest
from rich.console import Console

from csage import burn, burn_view, cli, fsutil, paths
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


def _total(backup) -> dict:
    return {key: row["all"]["total"] for key, row in burn.summarise(backup)["accounts"].items()}


A, B = burn.account_key("a@x.com", ""), burn.account_key("b@x.com", "")


def test_a_windows_junction_to_shared_history_is_not_read_as_the_profiles_own(
        temp_home, tmp_path, monkeypatch):
    now = datetime.now(timezone.utc)
    _transcript(temp_home, "s1", "m1", now - timedelta(days=60), "stranger")
    profile = tmp_path / "sessions" / "2-b"
    profile.mkdir(parents=True)
    (profile / ".claude.json").write_text(json.dumps({"oauthAccount": {"emailAddress": "b@x.com"}}))
    fsutil.make_dir_link(temp_home / ".claude" / "projects", profile / "projects")
    # is_symlink() is False for a junction.
    monkeypatch.setattr(type(profile), "is_symlink", lambda self: False)

    burn.collect(tmp_path, _accounts(now), "1")

    assert _total(tmp_path) == {burn.UNKNOWN: 361}


def test_nothing_is_lost_when_csage_is_not_run_for_longer_than_the_cache_keeps(
        temp_home, tmp_path):
    now = datetime.now(timezone.utc)
    accounts = _accounts(now - timedelta(days=90))
    burn.collect(tmp_path, accounts, "1")
    with sqlite3.connect(tmp_path / burn.DB_NAME) as db:
        db.execute("UPDATE meta SET value = ? WHERE key = 'collected'",
                   (str((now - timedelta(days=60)).timestamp()),))
    path = _transcript(temp_home, "s1", "m1", now - timedelta(days=50), "ua")
    old = (now - timedelta(days=50)).timestamp()
    os.utime(path, (old, old))

    burn.collect(tmp_path, accounts, "1")

    assert _total(tmp_path) == {A: 361}


def test_adding_an_account_again_does_not_move_when_tracking_began(temp_home, tmp_path):
    now = datetime.now(timezone.utc)
    burn.collect(tmp_path, _accounts(now - timedelta(days=10)), "1")
    _transcript(temp_home, "s1", "m1", now - timedelta(days=5), "stranger")

    burn.collect(tmp_path, _accounts(now), "1")  # `csage add` resets "added"

    assert _total(tmp_path) == {A: 361}


def _log(backup, when: datetime, text: str) -> None:
    stamp = when.astimezone().strftime("%Y-%m-%d %H:%M:%S,000")
    with open(backup / "csage.log", "a", encoding="utf-8") as fh:
        fh.write(f"{stamp} - INFO - {text}\n")


def test_a_swapped_slot_number_is_not_credited_to_its_new_holder(temp_home, tmp_path):
    now = datetime.now(timezone.utc)
    accounts = _accounts(now - timedelta(days=9))
    _log(tmp_path, now - timedelta(days=8), "Switched from account 2 to 1")
    _transcript(temp_home, "s1", "m1", now - timedelta(days=3), "stranger")
    _log(tmp_path, now - timedelta(days=2),
         "Swapped slots: 1 (b@x.com) <-> 2 (a@x.com)")
    # The active account is now number 2: a new request is still its own.
    _transcript(temp_home, "s2", "m2", now - timedelta(days=1), "stranger", out=50)

    burn.collect(tmp_path, accounts, "2")

    assert _total(tmp_path) == {burn.UNKNOWN: 361, B: 371}


def test_removing_another_account_keeps_the_switch_log_usable(temp_home, tmp_path):
    now = datetime.now(timezone.utc)
    _log(tmp_path, now - timedelta(days=8), "Switched from account 2 to 1")
    _transcript(temp_home, "s1", "m1", now - timedelta(days=3), "stranger")
    _log(tmp_path, now - timedelta(days=2), "Removed account 3: c@x.com")

    burn.collect(tmp_path, _accounts(now - timedelta(days=9)), "1")

    assert _total(tmp_path) == {A: 361}


def test_a_database_without_the_newer_columns_is_migrated(temp_home, tmp_path):
    with sqlite3.connect(tmp_path / burn.DB_NAME) as db:
        db.execute("CREATE TABLE requests (id TEXT PRIMARY KEY, ts REAL, account TEXT, "
                   "model TEXT, input INTEGER, cache_read INTEGER, cache_write INTEGER, "
                   "output INTEGER)")
        db.execute("INSERT INTO requests VALUES ('old', 1e9, '', 'm', 1, 2, 3, 4)")

    burn.collect(tmp_path, _accounts(datetime.now(timezone.utc)), "1")

    assert _total(tmp_path) == {burn.UNKNOWN: 10}


def test_a_ledger_cache_held_open_elsewhere_delays_the_rescan(temp_home, tmp_path, monkeypatch):
    now = datetime.now(timezone.utc)
    _transcript(temp_home, "s1", "m1", now - timedelta(days=60), "ub")
    accounts = _accounts(now - timedelta(days=1))
    burn.collect(tmp_path, {"1": accounts["1"]}, "1")

    def locked(self, missing_ok=False):
        raise PermissionError("in use")  # what Windows says

    with monkeypatch.context() as patch:
        patch.setattr(type(tmp_path), "unlink", locked)
        burn.collect(tmp_path, accounts, "1")
    burn.collect(tmp_path, accounts, "1")

    assert _total(tmp_path) == {B: 361}


@pytest.mark.parametrize("argv", [
    ["--since", "2026-01-01"],
    ["--assign", "1", "--since", "2026-05-01", "--before", "2026-04-01"],
    ["--assign", "1", "--before", "not-a-date"],
])
def test_bad_burn_dates_are_usage_errors(temp_home, argv):
    with pytest.raises(SystemExit) as stop:
        cli._burn_command(argv)
    assert stop.value.code == 2


def test_a_damaged_database_is_an_error_message_not_a_traceback(temp_home, capsys):
    backup = paths.get_backup_root()
    backup.mkdir(parents=True, exist_ok=True)
    (backup / burn.DB_NAME).write_bytes(b"not a database" * 100)

    with pytest.raises(SystemExit) as stop:
        cli._burn_command(["--json"])

    assert stop.value.code == 1
    assert "not a database" in capsys.readouterr().err
