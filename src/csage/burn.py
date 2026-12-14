"""All-time token usage across every stored account.

``tokens.py`` reads Claude Code's transcripts but keeps eight days. This
module feeds what it reads into a SQLite file that is never pruned, keyed by
API message id so nothing is counted twice, with each request's account fixed
the first time it is seen (by email and organisation, so renumbering or
removing a slot does not move history).

Only numbers, model ids, timestamps and account identities are stored, never
prompt or reply text. Counts cover Claude Code on this computer only. Claude
Code deletes old transcripts itself (``cleanupPeriodDays``), so history
starts with whatever still exists on the first run. Requests from before an account was added are credited only when
the transcript names it; the rest stay unknown until you assign them
(``csage burn --assign``).
"""

from __future__ import annotations

import hashlib
import logging
import os
import sqlite3
import time
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path

from csage import tokens
from csage.session import read_session_identity

DB_NAME = "burn.db"
UNKNOWN = ""  # account key of requests that cannot be credited
# How long the parse cache keeps a request. The database keeps it for good.
_PARSE_RETENTION_S = 35 * 86400
FIELDS = ("input", "cache_read", "cache_write", "output")


def account_key(email: str, org_uuid: str) -> str:
    return f"{email}|{org_uuid or ''}"


def _connect(path: Path) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    old = os.umask(0o077)
    try:
        db = sqlite3.connect(path, timeout=30)
        db.execute(
            "CREATE TABLE IF NOT EXISTS requests (id TEXT PRIMARY KEY, ts REAL, "
            "account TEXT, model TEXT, input INTEGER, cache_read INTEGER, "
            "cache_write INTEGER, output INTEGER)"
        )
        db.execute("CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT)")
        columns = [row[1] for row in db.execute("PRAGMA table_info(requests)")]
        if "claimed" not in columns:  # 1: the user assigned it by hand
            db.execute("ALTER TABLE requests ADD COLUMN claimed INTEGER NOT NULL DEFAULT 0")
    finally:
        os.umask(old)
    return db


def _request_id(request) -> str:
    if request.msg_id:
        return request.msg_id
    raw = f"{request.session}:{request.ts}:{request.input_tokens}:{request.cache_read}"
    return hashlib.sha256(raw.encode()).hexdigest()[:24]


def _store(db: sqlite3.Connection, ledger: tokens.Ledger, account_of) -> None:
    db.executemany(
        "INSERT INTO requests (id, ts, account, model, input, cache_read, "
        "cache_write, output) VALUES (?,?,?,?,?,?,?,?) "
        "ON CONFLICT(id) DO UPDATE SET "
        "output = max(output, excluded.output), "
        # What a transcript shows outranks what was assigned by hand.
        "account = CASE WHEN account = '' OR (claimed = 1 AND excluded.account != '') "
        "THEN excluded.account ELSE account END, "
        "claimed = CASE WHEN excluded.account != '' THEN 0 ELSE claimed END "
        # Rows that would not change are not rewritten: this runs every 30s.
        "WHERE excluded.output > output OR (excluded.account != '' "
        "AND (account = '' OR claimed = 1))",
        [
            (
                _request_id(r), r.ts, account_of(r), r.model or "?",
                r.input_tokens, r.cache_read, r.cache_write, r.output_tokens,
            )
            for r in ledger._requests
        ],
    )


def _iso_to_ts(value: str) -> float | None:
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()
    except (AttributeError, ValueError):
        return None


def collect(backup_dir: Path, accounts: dict, current: str | None) -> None:
    """Read new transcript lines and add them to the database.

    ``accounts`` is ``{slot: record}`` as stored in the sequence file.
    """
    db_path = backup_dir / DB_NAME
    by_slot: dict[str, str] = {}
    logins: dict[tuple[str, str], str] = {}
    added: list[float] = []
    for slot, record in accounts.items():
        org = record.get("organizationUuid") or ""
        by_slot[str(slot)] = account_key(record.get("email", ""), org)
        if record.get("uuid"):
            logins[(record["uuid"], org)] = str(slot)
        ts = _iso_to_ts(record.get("added", ""))
        if ts is not None:
            added.append(ts)
    # Before the first account was added there is no switch log to go by.
    tracked_since = min(added, default=float("inf"))

    known = "\n".join(sorted(
        f"{uuid}|{by_slot[slot]}" for (uuid, _org), slot in logins.items()))
    with closing(_connect(db_path)) as db, db:
        meta = dict(db.execute("SELECT key, value FROM meta"))
        # A new account may own old sessions, so read every transcript again.
        rescan = meta.get("logins") != known
        if rescan:
            for cache in (backup_dir / "cache").glob("burn_ledger*.json"):
                try:
                    cache.unlink(missing_ok=True)
                except OSError:  # Windows: another csage has it open
                    known = meta.get("logins")  # so the next run tries again
        # Reach back to the last read, however long ago: anything newer than
        # that has not been stored yet.
        started = time.time()
        if rescan or "collected" not in meta:
            retention = float("inf")
        else:
            retention = _PARSE_RETENTION_S + max(0.0, started - float(meta["collected"]))

        ledger = tokens.Ledger(
            backup_dir, cache_name="burn_ledger.json", retention_s=retention
        )
        ledger.refresh(force=True)
        pinned = ledger._own_login_sessions(current, logins)
        # Re-adding or removing an account must not move this later.
        tracked_since = min(
            tracked_since,
            float(meta.get("tracked_since", "inf")),
            *(ts for ts, _from, _to in ledger._switches[:1]),
        )

        def account_of(request) -> str:
            owner, org = (ledger._sessions.get(request.session) or [None, None])[:2]
            owner_slot = logins.get((owner, org or "")) if owner else None
            if request.sent_ts < tracked_since:
                return by_slot.get(owner_slot or "", UNKNOWN)
            return by_slot.get(ledger._lasting_account(request, current, pinned), UNKNOWN)

        _store(db, ledger, account_of)
        db.commit()  # do not keep other csage processes waiting while we read

        # `csage run --no-share-history` keeps transcripts in its own profile.
        sessions = backup_dir / "sessions"
        for profile in sorted(sessions.iterdir()) if sessions.is_dir() else []:
            projects = profile / "projects"
            # A link is shared history, already read above. On Windows it is a
            # junction, which is_symlink() does not report.
            if not projects.is_dir() or projects.resolve() != profile.resolve() / "projects":
                continue
            identity = read_session_identity(profile)
            own = account_key(*identity) if identity else UNKNOWN
            isolated = tokens.Ledger(
                backup_dir, config_dir=profile,
                cache_name=f"burn_ledger_{profile.name}.json",
                retention_s=retention,
            )
            isolated.refresh(force=True)
            _store(db, isolated, lambda _request: own)
            db.commit()

        done = {"collected": started, "tracked_since": tracked_since}
        if known is not None:
            done["logins"] = known
        db.executemany("INSERT OR REPLACE INTO meta VALUES (?, ?)",
                       [(key, str(value)) for key, value in done.items()])


def assign(backup_dir: Path, account: str, since: float = 0.0,
           before: float = float("inf")) -> tuple[int, int]:
    """Credit unknown requests in ``[since, before)`` to ``account``.

    Returns ``(requests, tokens)`` moved.
    """
    return _move(backup_dir, "account = ? AND ts >= ? AND ts < ?",
                 (UNKNOWN, since, before), account, 1)


def unassign(backup_dir: Path) -> tuple[int, int]:
    """Undo every :func:`assign`."""
    return _move(backup_dir, "claimed = ?", (1,), UNKNOWN, 0)


def _move(backup_dir: Path, where: str, args: tuple, account: str,
          claimed: int) -> tuple[int, int]:
    with closing(_connect(backup_dir / DB_NAME)) as db, db:
        count, total = db.execute(
            "SELECT count(*), total(input + cache_read + cache_write + output) "
            f"FROM requests WHERE {where}", args).fetchone()
        db.execute(f"UPDATE requests SET account = ?, claimed = ? WHERE {where}",
                   (account, claimed, *args))
    return count, int(total)


def _empty() -> dict:
    return {name: 0 for name in FIELDS} | {"total": 0, "calls": 0}


def summarise(backup_dir: Path, days: int = 30, now: float | None = None) -> dict:
    """Totals per account for today, 7 days, 30 days and all time, plus a
    daily series (oldest first) of the last ``days`` local days."""
    now = time.time() if now is None else now
    today = datetime.fromtimestamp(now).date()
    calendar = [today - timedelta(days=n) for n in range(days - 1, -1, -1)]
    day_index = {d.isoformat(): i for i, d in enumerate(calendar)}
    since = {
        "today": datetime.combine(today, datetime.min.time()).timestamp(),
        "week": now - 7 * 86400,
        "month": now - 30 * 86400,
        "all": 0.0,
    }
    accounts: dict[str, dict] = {}
    models: dict[str, int] = {}
    months: dict[str, int] = {}
    first_ts = None
    path = backup_dir / DB_NAME
    rows = []
    if path.exists():
        with closing(_connect(path)) as db:
            rows = db.execute(
                "SELECT ts, account, claimed, model, input, cache_read, "
                "cache_write, output "
                "FROM requests"
            ).fetchall()
    for ts, account, claimed, model, *counts in rows:
        row = accounts.setdefault(
            account,
            {span: _empty() for span in since} | {"daily": [0] * days, "assigned": 0},
        )
        total = sum(counts)
        row["assigned"] += total if claimed else 0
        first_ts = ts if first_ts is None else min(first_ts, ts)
        models[model] = models.get(model, 0) + total
        for span, start in since.items():
            if ts >= start:
                bucket = row[span]
                for name, value in zip(FIELDS, counts):
                    bucket[name] += value
                bucket["total"] += total
                bucket["calls"] += 1
        day = datetime.fromtimestamp(ts).date().isoformat()
        months[day[:7]] = months.get(day[:7], 0) + total
        index = day_index.get(day)
        if index is not None:
            row["daily"][index] += total

    if months:  # a quiet month still gets its row
        year, month = map(int, min(months).split("-"))
        while (key := f"{year}-{month:02d}") < max(months):
            months.setdefault(key, 0)
            year, month = (year, month + 1) if month < 12 else (year + 1, 1)
    grand = {span: _empty() for span in since}
    for row in accounts.values():
        for span in since:
            for key, value in row[span].items():
                grand[span][key] += value
    return {
        "accounts": accounts,
        "total": grand,
        "days": [d.isoformat() for d in calendar],
        "daily": [sum(r["daily"][i] for r in accounts.values()) for i in range(days)],
        "months": dict(sorted(months.items())),
        "models": dict(sorted(models.items(), key=lambda kv: -kv[1])),
        "firstSeen": first_ts,
    }


def gather(switcher, days: int = 42) -> tuple[dict, list]:
    """``(summary, account rows)``: what the burn view draws."""
    rows = switcher.list_accounts(json_output=True)["accounts"]
    data = switcher._get_sequence_data() or {}
    collect(switcher.backup_dir, data.get("accounts") or {},
            switcher.current_account_number())
    return summarise(switcher.backup_dir, days), rows


def slot_totals(switcher) -> dict[str, dict[str, int]]:
    """``{slot: {today, month, all}}`` for the account views.

    Empty when it cannot be read: a token count must never stop a switch.
    """
    try:
        backup = switcher.backup_dir
        if not isinstance(backup, Path):
            return {}
        accounts = (switcher._get_sequence_data() or {}).get("accounts") or {}
        collect(backup, accounts, switcher.current_account_number())
        by_account = summarise(backup)["accounts"]
    except Exception:  # noqa: BLE001 - see docstring
        logging.getLogger("csage").debug("Failed to total tokens", exc_info=True)
        return {}
    out = {}
    for slot, record in accounts.items():
        row = by_account.get(account_key(
            record.get("email", ""), record.get("organizationUuid") or ""))
        if row:
            out[str(slot)] = {span: row[span]["total"] for span in ("today", "month", "all")}
    return out
