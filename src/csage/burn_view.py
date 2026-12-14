"""The ``csage burn`` dashboard, drawn with Rich."""

from __future__ import annotations

from datetime import date, datetime

from rich import box
from rich.cells import cell_len
from rich.console import Group
from rich.panel import Panel
from rich.text import Text

from csage import oauth, printer
from csage.burn import UNKNOWN, account_key
from csage.tokens import short_model
from csage.usage_bars import Palette

# One colour per account, in slot order.
SERIES = {
    "dark": ["#a7c98b", "#7fb4e0", "#d9a066", "#c49be0", "#e08f9b", "#6fc2b0"],
    "light": ["#41602e", "#2f5f8f", "#8a5416", "#6b4c9a", "#9c3b4c", "#1b6357"],
}
MIX = (("cache read", "cache_read"), ("cache write", "cache_write"),
       ("input", "input"), ("output", "output"))
_LEVELS = " ▁▂▃▄▅▆▇█"
# 3-row digits for the headline figure.
_BIG = {
    "0": ("█▀█", "█ █", "▀▀▀"), "1": ("▄█ ", " █ ", "▀▀▀"),
    "2": ("▀▀█", "█▀▀", "▀▀▀"), "3": ("▀▀█", " ▀█", "▀▀▀"),
    "4": ("█ █", "▀▀█", "  ▀"), "5": ("█▀▀", "▀▀█", "▀▀▀"),
    "6": ("█▀▀", "█▀█", "▀▀▀"), "7": ("▀▀█", "  █", "  ▀"),
    "8": ("█▀█", "█▀█", "▀▀▀"), "9": ("█▀█", "▀▀█", "▀▀▀"),
    ".": (" ", " ", "▀"), "k": ("█ ▄", "█▀▄", "▀ ▀"),
    "M": ("█▄ ▄█", "█ ▀ █", "▀   ▀"), "B": ("█▀▄", "█▀▄", "▀▀ "),
}


def compact(n: float) -> str:
    for suffix, size in (("B", 1e9), ("M", 1e6), ("k", 1e3)):
        if n >= size * 0.9995:
            value = n / size
            return f"{value:.0f}{suffix}" if value >= 100 else f"{value:.1f}{suffix}"
    return f"{n:.0f}"


def big(text: str, style: str) -> list[Text]:
    return [
        Text(" ".join(_BIG[c][row] for c in text), style=style) for row in range(3)
    ]


def bar(pct: float, width: int, color: str, track: str) -> Text:
    """A bar on a track. ``▇`` leaves a gap, so stacked bars stay apart."""
    filled = round(max(0.0, min(pct, 100.0)) / 100 * width)
    if pct > 0:
        filled = max(1, filled)
    empty = "▇" if printer.colors_enabled() else "░"
    return Text.assemble(("▇" * filled, color), (empty * (width - filled), track))


def split_bar(parts: list[tuple[int, str]], width: int, track: str) -> Text:
    """One bar divided in proportion; every non-zero part gets a cell."""
    total = sum(value for value, _ in parts)
    if not total:
        return Text("▇" * width, style=track)
    live = [(v, c) for v, c in parts if v > 0][:width]
    sizes = [max(1, round(v / total * width)) for v, _ in live]
    while sum(sizes) != width:
        i = sizes.index(max(sizes))
        sizes[i] += 1 if sum(sizes) < width else -1
    text = Text()
    for size, (_, color) in zip(sizes, live):
        text.append("▇" * size, style=color)
    return text


def chart(values: list[int], width: int, height: int, color: str, muted: str) -> list[Text]:
    """Vertical bars, one per value, newest on the right."""
    step = max(1, min(3, width // len(values)))
    values = values[-(width // step):]
    peak = max(values, default=0)
    lines = []
    for row in range(height - 1, -1, -1):
        line = Text()
        for value in values:
            eighths = round(value / peak * height * 8) if peak else 0
            if value and not eighths:
                eighths = 1
            level = max(0, min(8, eighths - row * 8))
            glyph = _LEVELS[level]
            if row == 0 and not value:
                glyph = "▁"
            style = color if value else muted
            line.append(glyph * max(1, step - 1) + " " * (step > 1), style=style)
        lines.append(line)
    return lines


def _day(iso: str) -> str:
    d = date.fromisoformat(iso)
    return f"{d.day} {d:%b}"


def _spread(left: Text, right: Text, width: int) -> Text:
    gap = max(1, width - left.cell_len - right.cell_len)
    return Text.assemble(left, " " * gap, right)


def _flow(items: list[Text], width: int, sep: str = "") -> list[Text]:
    """Pack ``items`` onto as few lines as hold them, never splitting one."""
    lines = [Text()]
    for item in items:
        if lines[-1] and lines[-1].cell_len + len(sep) + cell_len(item.plain.rstrip()) > width:
            lines.append(Text())
        if lines[-1]:
            lines[-1].append(sep)
        lines[-1].append(item)
    return lines


def _header(summary: dict, palette: Palette, width: int, now: float) -> Panel:
    inner = width - 6
    total = summary["total"]
    accent, muted = palette.accent, palette.muted
    brand = Text.assemble(("▞▚ ", accent), ("csage", f"bold {accent}"), ("  token burn", muted))
    stamp = Text(datetime.fromtimestamp(now).strftime("%a %d %b, %H:%M"), style=muted)
    since = summary["firstSeen"]
    caption = [
        Text("tokens burnt, all accounts", style="bold"),
        Text(f"since {datetime.fromtimestamp(since):%d %b %Y}" if since else "nothing recorded yet", style=muted),
        Text(f"{total['all']['calls']:,} requests", style=muted),
    ]
    figure = big(compact(total["all"]["total"]), f"bold {accent}")
    one_line = brand.cell_len + stamp.cell_len < inner
    lines = [_spread(brand, stamp, inner)] if one_line else [brand, stamp]
    lines.append(Text())
    if figure[0].cell_len + 3 + max(c.cell_len for c in caption) <= inner:
        lines += [Text.assemble(f, "   ", c) for f, c in zip(figure, caption)]
    else:  # too narrow to sit side by side
        lines += figure + caption
    lines.append(Text())
    lines += _flow(
        [Text.assemble((f"{label} ", muted), (compact(total[key]["total"]), "bold"), "     ")
         for label, key in (("today", "today"), ("7 days", "week"), ("30 days", "month"))],
        inner)
    lines.append(Text())
    series = SERIES["light" if palette is Palette.LIGHT else "dark"]
    lines.append(split_bar(
        [(total["all"][key], series[i + 1]) for i, (_, key) in enumerate(MIX)], inner, palette.track))
    lines += _flow(
        [Text.assemble(("● ", series[i + 1]), (f"{label} ", muted), compact(total["all"][key]), "   ")
         for i, (label, key) in enumerate(MIX)],
        inner)
    return Panel(Group(*lines), box=box.ROUNDED, border_style=accent, padding=(0, 2), width=width)


def _daily(summary: dict, palette: Palette, width: int) -> Panel:
    inner = width - 6
    values = summary["daily"]
    step = max(1, min(3, inner // len(values)))
    drawn = min(len(values), inner // step)
    lines = chart(values, inner, 6, palette.accent, palette.muted)
    axis = _spread(Text(_day(summary["days"][-drawn]), style=palette.muted),
                   Text("today", style=palette.muted), drawn * step)
    title = Text.assemble((f"last {drawn} days", f"bold {palette.foreground}"), ("  peak ", palette.muted),
                          (compact(max(values[-drawn:], default=0)), palette.muted), (" a day", palette.muted))
    return Panel(Group(*lines, axis), title=title, title_align="left", box=box.ROUNDED,
                 border_style=palette.track, padding=(0, 2), width=width)


def _limit_line(label: str, window: dict, palette: Palette, width: int, stale: bool,
                now: float) -> Text:
    pct = window.get("pct")
    countdown = window.get("countdown")
    tail = f"resets in {countdown}" if countdown else ""
    size = max(6, min(36, width - 34))
    if oauth.window_reset_passed({"resets_at": window.get("resetsAt")}, now):
        # The figure is for a window that has ended: unknown, as in ``list``.
        pct, tail = None, "has reset"
    elif 9 + size + 8 + len(tail) > width:
        tail = f"in {countdown}"
    line = Text(f"{label:<9}", style=palette.muted)
    if pct is None:
        line.append("▇" * size, style=palette.track)
        line.append("    ?  ", style=palette.muted)
    else:
        color = palette.severity(pct)
        line.append(bar(pct, size, color, palette.track))
        line.append(f"  {pct:>3.0f}%  ", style=f"bold {color}" + (" dim" if stale else ""))
    line.append(tail, style=palette.muted)
    return line


def _card(title: Text, badge: Text, color: str, account: dict | None, usage: dict | None,
          stale: bool, note: str, share: float, palette: Palette, width: int,
          now: float, hint: str = "") -> Panel:
    inner = width - 6
    lines: list[Text] = []
    if usage:
        for label, key in (("5 hour", "fiveHour"), ("weekly", "sevenDay")):
            if key in usage:
                lines.append(_limit_line(label, usage[key], palette, inner, stale, now))
        for scoped in usage.get("scoped", []):
            lines.append(_limit_line(str(scoped["name"])[:8], scoped, palette, inner, stale, now))
    if note:
        lines.append(Text(note, style=palette.sev_warn))
    if lines:
        lines.append(Text())
    if account is None:
        lines.append(Text("no tokens recorded on this computer yet", style=palette.muted))
    else:
        per_row = 4 if inner >= 40 else 2
        cell = max(10, inner // per_row)
        spans = (("today", "today"), ("7 days", "week"), ("30 days", "month"), ("all time", "all"))
        for i in range(0, len(spans), per_row):
            row = spans[i:i + per_row]
            lines.append(Text("".join(f"{label:<{cell}}" for label, _ in row), style=palette.muted))
            lines.append(Text("".join(f"{compact(account[key]['total']):<{cell}}" for _, key in row), style="bold"))
        lines.append(Text.assemble(
            bar(share, max(8, min(36, inner - 24)), color, palette.track),
            (f"  {share:.0f}% of all burn", palette.muted)))
        totals = account["all"]
        lines += _flow(
            [Text(f"{label} {compact(totals[key])}", style=palette.muted) for label, key in
             (("in", "input"), ("out", "output"), ("cache read", "cache_read"), ("write", "cache_write"))],
            inner, "  ·  ")
        if account.get("assigned"):
            lines.append(Text(f"includes {compact(account['assigned'])} you assigned",
                              style=palette.muted))
    if hint:
        lines.append(Text(hint, style=palette.accent))
    if title.cell_len > inner:  # too long for the edge: never cut an email
        lines.insert(0, title)
        title = None
    return Panel(Group(*lines), title=title, title_align="left", subtitle=badge,
                 subtitle_align="right", box=box.ROUNDED, border_style=color,
                 padding=(0, 2), width=width)


def _months(summary: dict, palette: Palette, width: int) -> Panel:
    """Every month on record, however far back: the daily chart stops short."""
    months = list(summary["months"].items())[-12:]
    peak = max(total for _, total in months) or 1
    room = width - 6 - 20  # borders, the month and the number
    lines = []
    for month, total in months:
        name = datetime.strptime(month, "%Y-%m").strftime("%b %Y")
        lines.append(Text.assemble(
            (f"{name:<10}", palette.muted),
            bar(total / peak * 100, room, palette.accent, palette.track),
            (f"{compact(total):>10}", "bold")))
    return Panel(Group(*lines), title=Text("by month", style=f"bold {palette.foreground}"), title_align="left",
                 box=box.ROUNDED, border_style=palette.track, padding=(0, 2), width=width)


def render(summary: dict, rows: list[dict], palette: Palette, width: int, now: float) -> Group:
    """``rows`` are the accounts of ``csage list --json``."""
    width = max(40, min(width, 92))
    series = SERIES["light" if palette is Palette.LIGHT else "dark"]
    everything = summary["total"]["all"]["total"] or 1
    parts: list = [_header(summary, palette, width, now), _daily(summary, palette, width)]
    if summary["months"]:
        parts.append(_months(summary, palette, width))
    seen = set()
    for i, row in enumerate(rows):
        key = account_key(row["email"], row.get("organizationUuid", ""))
        seen.add(key)
        color = series[i % len(series)]
        account = summary["accounts"].get(key)
        title = Text.assemble(("● ", color), (f"{row['number']}  ", palette.muted),
                              (row.get("alias") or row["email"], f"bold {color}"))
        if row.get("alias"):
            title.append(f"  {row['email']}", style=palette.muted)
        badge = Text.assemble(((row.get("plan") or {}).get("label") or "", palette.muted))
        if row.get("active"):
            badge.append("  ")
            badge.append(" ACTIVE ", style=f"bold reverse {palette.accent}")
        usage = row.get("usage") or row.get("lastGoodUsage")
        stale = not row.get("usage") and bool(usage)
        status = row.get("usageStatus", "ok")
        note = "" if status == "ok" else f"limits: {status.replace('_', ' ')}" + (" (showing last read)" if stale else "")
        share = account["all"]["total"] / everything * 100 if account else 0.0
        parts.append(_card(title, badge, color, account, usage, stale, note, share, palette, width, now))
    for key, account in summary["accounts"].items():
        if key in seen:
            continue
        name = "earlier history, account unknown" if key == UNKNOWN else f"{key.split('|')[0]} (removed)"
        hint = "yours? credit it:  csage burn --assign NUM" if key == UNKNOWN and rows else ""
        parts.append(_card(Text(f"○ {name}", style=palette.muted), Text(), palette.muted, account,
                           None, False, "", account["all"]["total"] / everything * 100, palette, width,
                           now, hint))
    if not rows:
        parts.append(Text("  No accounts yet. Add the current login with:  csage add", style=palette.accent))
    models = "   ".join(f"{short_model(m)} {n / everything * 100:.0f}%" for m, n in list(summary["models"].items())[:4] if n)
    if models:
        parts.append(Text(f"  models  {models}", style=palette.muted))
    parts.append(Text("  Tokens: Claude Code on this computer only. Limits: your whole account.", style="dim"))
    return Group(*parts)
