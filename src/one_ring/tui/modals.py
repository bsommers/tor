"""Dialogs: limit, row details, help and the (disabled) action preview."""

from __future__ import annotations

from rich.text import Text
from textual.app import ComposeResult
from textual.containers import Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Button, Input, Static

from .. import actions

# Original art: a plain ring.
BANNER = r"""
    .-~~~~~-.
  .'  .---.  '.
 /   /     \   \     O N E   R I N G
 \   \     /   /     every repo, one view
  '.  '---'  .'
    '-.....-'
"""

HELP = """\
1 2 3 4   activity, repos, branches, pull requests
j k g G   move, top, bottom
Enter     open repo / row details
Esc       clear filter, back
/         filter (text, agent:x, repo:x, branch:x, author:x, is:dirty)
n  a      set latest N, toggle all (activity)
s  S      sort by next column, reverse (or click a header)
r         reload the index (scan and sync stay on the command line)
o  y      open web link, copy
t         next theme
x         action preview (all actions are disabled)
ctrl+p q  command palette, quit
"""


class Dialog(ModalScreen):
    BINDINGS = [("escape", "dismiss", "Close")]


class Details(Dialog):
    def __init__(self, body: Text):
        super().__init__()
        self.body = body

    def compose(self) -> ComposeResult:
        with VerticalScroll(classes="dialog"):
            yield Static(self.body, markup=False)


class Help(Dialog):
    def compose(self) -> ComposeResult:
        with VerticalScroll(classes="dialog"):
            yield Static(Text(BANNER), markup=False, classes="banner")
            yield Static(HELP, markup=False)


class ActionPreview(Dialog):
    """Says what an action would be. Nothing here can run one."""

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog"):
            yield Static("Actions are disabled. One Ring only tracks; it changes nothing.",
                         markup=False)
            for name in actions.ACTIONS:
                yield Button(f"{name} (disabled)", id=f"act-{name}", disabled=True)


class LimitPrompt(Dialog):
    def __init__(self, current: int):
        super().__init__()
        self.current = current

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog"):
            yield Static('Show the latest how many sessions? A number, or "all".',
                         markup=False)
            yield Input(str(self.current or "all"), select_on_focus=True)
            yield Static("", markup=False, classes="problem")

    def on_input_submitted(self, event: Input.Submitted) -> None:
        value = event.value.strip().lower()
        if value in ("all", "0"):
            self.dismiss(0)
        elif value.isascii() and value.isdigit() and len(value) <= 9:
            self.dismiss(int(value))
        else:
            self.query_one(".problem", Static).update('enter a whole number or "all"')

    def action_dismiss(self) -> None:
        self.dismiss(None)
