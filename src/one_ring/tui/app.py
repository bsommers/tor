"""The One Ring terminal app."""

from __future__ import annotations

import json
from pathlib import Path

from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.screen import Screen
from textual.theme import Theme
from textual.widgets import Footer, Header, TabbedContent, TabPane

from .. import config as config_mod
from ..core import OneRing
from ..scanner import clean
from ..themes import DEFAULT_THEME, TOKENS
from .modals import ActionPreview, Help
from .pane import Pane

DEFAULT_LIMIT = 50
MODE_NAMES = ("activity", "repos", "branches", "prs")


def textual_theme(name: str) -> Theme:
    t = TOKENS[name]
    return Theme(
        name=name, dark=t["dark"], background=t["background"], surface=t["surface"],
        panel=t["surface"], foreground=t["foreground"], primary=t["primary"],
        secondary=t["accent"], accent=t["accent"], warning=t["accent"], error=t["error"],
        success=t["success"],
        variables={"ring-border": t["border"],
                   "block-cursor-background": t["primary"],
                   "block-cursor-foreground": t["background"]})


class TableScreen(Screen):
    AUTO_FOCUS = "Queue"

    def __init__(self, view: str):
        super().__init__()
        self.view_name = view

    def compose(self) -> ComposeResult:
        yield Header()
        yield Pane(self.view_name, id="pane")
        yield Footer(compact=True)


class RepoScreen(Screen):
    """One repository: branches, pull requests, activity, worktrees."""

    AUTO_FOCUS = "#pane-branches Queue"

    BINDINGS = [("escape", "app.pop_screen", "Back")]  # when the tab bar has focus

    TABS = (("branches", "Branches"), ("prs", "PRs"), ("activity", "Activity"),
            ("worktrees", "Worktrees"))

    def __init__(self, git_dir: str, name: str):
        super().__init__()
        self.git_dir, self.repo_name = git_dir, name

    def compose(self) -> ComposeResult:
        yield Header()
        with TabbedContent():
            for view, label in self.TABS:
                with TabPane(label, id=f"tab-{view}"):
                    yield Pane(view, scope=self.git_dir, id=f"pane-{view}")
        yield Footer(compact=True)

    def on_tabbed_content_tab_activated(self, event) -> None:
        event.pane.query_one(Pane).table.focus()


def _screen(view: str):
    return lambda: TableScreen(view)


class OneRingApp(App):
    TITLE = "One Ring"
    CSS_PATH = "onering.tcss"
    MODES = {name: _screen(name) for name in MODE_NAMES}
    BINDINGS = [
        Binding("1", "mode('activity')", "Activity", id="app.activity"),
        Binding("2", "mode('repos')", "Repos", id="app.repos"),
        Binding("3", "mode('branches')", "Branches", id="app.branches"),
        Binding("4", "mode('prs')", "PRs", id="app.prs"),
        Binding("t", "cycle_theme", "Theme", id="app.theme"),
        Binding("x", "preview", "Actions", id="app.actions"),
        Binding("question_mark", "help", "Help", id="app.help"),
        Binding("q", "quit", "Quit", id="app.quit"),
    ]

    def __init__(self, ring: OneRing, theme: str = "", state: Path | None = None):
        super().__init__()
        self.ring = ring
        self.state_path = state or config_mod.data_home() / "one-ring" / "tui.json"
        saved = self._read_state()
        limit = saved.get("limit")
        self.limit = limit if type(limit) is int and limit >= 0 else DEFAULT_LIMIT
        self.last_n = self.limit or DEFAULT_LIMIT
        self.wanted_theme = theme or saved.get("theme")

    def get_theme_variable_defaults(self) -> dict[str, str]:
        return {"ring-border": "round"}  # built-in themes have no frame style

    def on_mount(self) -> None:
        for name in TOKENS:
            self.register_theme(textual_theme(name))
        wanted = self.wanted_theme
        self.theme = wanted if wanted in self.available_themes else DEFAULT_THEME
        self.theme_changed_signal.subscribe(self, lambda _: self._save_state())
        self.switch_mode("activity")

    # state: only the theme and N

    def _read_state(self) -> dict:
        try:
            data = json.loads(self.state_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return data if isinstance(data, dict) else {}

    def _save_state(self) -> None:
        try:
            self.state_path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            self.state_path.write_text(
                json.dumps({"theme": self.theme, "limit": self.limit}), encoding="utf-8")
        except OSError:
            pass  # a preference, not worth failing over

    def set_limit(self, value: int) -> None:
        self.limit = value
        self.last_n = value or self.last_n
        self._save_state()

    def toggle_all(self) -> None:
        self.set_limit(0 if self.limit else self.last_n)

    def open_repo(self, row: dict) -> None:
        screen = RepoScreen(row["id"], clean(row["name"]))
        self.push_screen(screen)

    def action_mode(self, name: str) -> None:
        if self.current_mode != name:
            self.switch_mode(name)
        else:
            while len(self.screen_stack) > 1:
                self.pop_screen()
        # N may have changed on another screen.
        for pane in self.screen.query(Pane):
            if not pane.loading_rows:
                pane.refill()

    def action_cycle_theme(self) -> None:
        names = list(TOKENS)
        here = names.index(self.theme) if self.theme in names else -1
        self.theme = names[(here + 1) % len(names)]
        self.notify(f"theme: {TOKENS[self.theme]['label']}", markup=False)

    def action_preview(self) -> None:
        self.push_screen(ActionPreview())

    def action_help(self) -> None:
        self.push_screen(Help())
