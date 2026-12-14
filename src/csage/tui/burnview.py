"""The token burn view inside the dashboard: ``csage burn``, scrollable."""

from __future__ import annotations

import logging
import time
from typing import TYPE_CHECKING

from rich.text import Text
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import VerticalScroll
from textual.screen import Screen
from textual.widgets import Footer, Static

from csage import burn, burn_view
from csage.tui import data as tui_data
from csage.usage_bars import Palette

if TYPE_CHECKING:
    from csage.tui.app import CsageApp

REFRESH_S = 30.0


class BurnScreen(Screen):
    """Limits and all-time tokens for every account."""

    BINDINGS = [
        Binding("escape", "back", "Back"),
        Binding("q", "app.quit", "Quit"),
        Binding("f", "reload", "Refresh"),
        Binding("j,down", "scroll(1)", "Scroll", show=False),
        Binding("k,up", "scroll(-1)", "Scroll", show=False),
    ]

    app: "CsageApp"

    def __init__(self) -> None:
        super().__init__()
        self._data: tuple[dict, list] | None = None

    def compose(self) -> ComposeResult:
        with VerticalScroll(id="burn-scroll"):
            yield Static("reading token history…", id="burn-body")
        yield Footer()

    def on_mount(self) -> None:
        self.query_one("#burn-scroll").focus()
        self.watch(self.app, "theme", lambda _theme: self._draw(), init=False)
        self.action_reload()
        self.set_interval(REFRESH_S, self.action_reload)

    def on_resize(self) -> None:
        self.call_after_refresh(self._draw)

    def action_reload(self) -> None:
        """Read off the UI thread: the first scan of old logs can be slow."""
        app = self.app

        def work() -> None:
            with tui_data.scan_turn() as wanted:
                if not wanted:
                    return
                try:
                    data = burn.gather(app.switcher)
                except Exception as e:  # noqa: BLE001 - shown on the screen
                    logging.getLogger("csage").debug("burn view failed", exc_info=True)
                    app.call_from_thread(self._fail, str(e))
                    return
            app.call_from_thread(self._show, data)

        self.run_worker(work, thread=True, group="burn-view", exclusive=True)

    def _show(self, data: tuple[dict, list]) -> None:
        if not self.is_attached:
            return  # left while the scan was running
        self._data = data
        self._draw()

    def _fail(self, message: str) -> None:
        if self._data is None and self.is_attached:
            # Text, not str: an error message may hold "[...]", which is markup.
            self.query_one("#burn-body", Static).update(Text(f"Could not read tokens: {message}"))

    def _draw(self) -> None:
        if self._data is None:
            return
        summary, rows = self._data
        body = self.query_one("#burn-body", Static)
        palette = Palette.DARK if self.app.current_theme.dark else Palette.LIGHT
        width = body.content_size.width or self.size.width - 4
        body.update(burn_view.render(summary, rows, palette, width, time.time()))

    def action_scroll(self, step: int) -> None:
        self.query_one("#burn-scroll", VerticalScroll).scroll_relative(y=step * 3)

    def action_back(self) -> None:
        self.app.pop_screen()
