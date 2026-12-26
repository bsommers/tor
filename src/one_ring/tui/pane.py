"""One table with its filter, status line and detail pane."""

from __future__ import annotations

from urllib.parse import urlsplit

from rich.text import Text
from textual import on, work
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.widgets import DataTable, Input, Static
from textual.worker import get_current_worker

from ..scanner import clean
from .data import VIEWS, details, select
from .modals import Details, LimitPrompt

NARROW = 100


def fields_text(row: dict) -> Text:
    """Row fields as a Text object: nothing in it is read as markup."""
    out = Text()
    for name, value in details(row):
        out.append(f"{name}: ", style="bold")
        out.append(f"{value}\n")
    return out


def web_url(value: str) -> str:
    """``value`` if it is a plain http(s) URL, else ''."""
    if not value or clean(value) != value or any(c.isspace() for c in value):
        return ""
    try:
        parts = urlsplit(value)
    except ValueError:
        return ""
    return value if parts.scheme in ("http", "https") and parts.netloc else ""


class Queue(DataTable):
    BINDINGS = [
        Binding("j", "cursor_down", "Down", show=False),
        Binding("k", "cursor_up", "Up", show=False),
        Binding("g", "scroll_top", "Top", show=False),
        Binding("G", "scroll_bottom", "Bottom", show=False),
    ]


class Pane(Vertical):
    BINDINGS = [
        Binding("slash", "filter", "Filter", id="pane.filter"),
        Binding("n", "limit", "Latest N", id="pane.limit"),
        Binding("a", "all", "All/N", id="pane.all"),
        Binding("s", "sort_next", "Sort", id="pane.sort"),
        Binding("S", "reverse", "Reverse", id="pane.reverse"),
        Binding("r", "reload", "Reload", id="pane.reload"),
        Binding("o", "open", "Open URL", id="pane.open"),
        Binding("y", "copy", "Copy", id="pane.copy"),
        Binding("escape", "clear", "Back", show=False, id="pane.clear"),
    ]

    def __init__(self, view: str, scope: str = "", **kwargs):
        super().__init__(**kwargs)
        self.view = VIEWS[view]
        self.scope = scope
        self.rows: list[dict] = []
        self.shown: dict[str, dict] = {}
        self.note = ""
        self.error = ""
        self.loading_rows = True
        self.sort = self.view.sort
        self.reverse = False
        self.query_text = ""
        self.total = 0
        self.narrow = False

    def compose(self) -> ComposeResult:
        yield Input(placeholder="filter: text, agent:x, repo:x, branch:x, is:dirty",
                    classes="filter")
        yield Static("loading...", classes="status", markup=False)
        with Horizontal():
            yield Queue(cursor_type="row", zebra_stripes=True)
            with VerticalScroll(classes="detail", can_focus=False):
                yield Static("", classes="fields", markup=False)

    def on_mount(self) -> None:
        self.query_one(Input).display = False
        self.reload()

    @property
    def table(self) -> Queue:
        return self.query_one(Queue)

    # loading

    def reload(self) -> None:
        self.loading_rows = True
        self._load()

    @work(thread=True, exclusive=True, group="load", exit_on_error=False)
    def _load(self) -> None:
        worker = get_current_worker()
        try:
            loaded, error = self.view.load(self.app.ring, self.scope), ""
        except Exception as exc:  # show it; one failing view must not end the app
            loaded, error = None, clean(str(exc))
        if not worker.is_cancelled:
            self.app.call_from_thread(self._loaded, loaded, error)

    def _loaded(self, loaded, error: str) -> None:
        self.loading_rows = False
        self.error = error
        self.rows = loaded.rows if loaded else []
        self.note = loaded.note if loaded else ""
        self.refill()

    # display

    @property
    def limit(self) -> int:
        return self.app.limit if self.view.limited else 0

    def refill(self) -> None:
        table = self.table
        current = self.current_key()
        rows, self.total = select(self.view, self.rows, self.query_text, self.limit,
                                  self.sort, self.reverse)
        columns = [c for c in self.view.columns if not (self.narrow and c.low)]
        table.clear(columns=True)
        for column in columns:
            label = column.label
            if column.key == self.sort:
                label += " ▼" if column.desc != self.reverse else " ▲"
            table.add_column(Text(label), key=column.key)
        self.shown = {}
        for row in rows:
            key = row["id"]
            while key in self.shown:
                key += "\0"
            self.shown[key] = row
            table.add_row(*(Text(c.text(row)) for c in columns), key=key)
        if current in self.shown:
            table.move_cursor(row=table.get_row_index(current))
        self.query_one(".status", Static).update(self.status())
        self.show_detail()

    def status(self) -> str:
        if self.error:
            return f"error: {self.error}"
        shown = len(self.shown)
        if not self.rows:
            text = self.view.empty
        elif self.view.limited:
            which = f"latest {shown}" if self.limit else "all"
            text = f"{which} of {self.total:,}" if self.limit else f"all {shown:,}"
        else:
            text = f"{shown:,} rows"
        order = "reversed " if self.reverse else ""
        parts = [text, f"sorted by {order}{self.sort}"]
        if self.query_text:
            parts.append(f"filter: {clean(self.query_text)}")
        if self.note:
            parts.append(self.note)
        return " | ".join(parts)

    def current_key(self) -> str | None:
        table = self.table
        if not table.row_count:
            return None
        return table.coordinate_to_cell_key(table.cursor_coordinate).row_key.value

    def current(self) -> dict | None:
        return self.shown.get(self.current_key())

    def show_detail(self) -> None:
        row = self.current()
        self.query_one(".fields", Static).update(fields_text(row) if row else "")

    def on_resize(self, event) -> None:
        narrow = self.app.size.width < NARROW
        self.query_one(".detail").display = not narrow
        if narrow != self.narrow:
            self.narrow = narrow
            if not self.loading_rows:
                self.refill()

    @on(DataTable.RowHighlighted)
    def _highlight(self) -> None:
        self.show_detail()

    @on(DataTable.HeaderSelected)
    def _header(self, event: DataTable.HeaderSelected) -> None:
        key = event.column_key.value
        self.reverse = not self.reverse if key == self.sort else False
        self.sort = key
        self.refill()

    @on(DataTable.RowSelected)
    def _selected(self, event: DataTable.RowSelected) -> None:
        row = self.shown.get(event.row_key.value)
        if row is None:
            return
        if self.view.name == "repos":
            self.app.open_repo(row)
        else:
            self.app.push_screen(Details(fields_text(row)))

    @on(Input.Changed)
    def _typed(self, event: Input.Changed) -> None:
        self.query_text = event.value
        if not self.loading_rows:
            self.refill()

    @on(Input.Submitted)
    def _submitted(self) -> None:
        self.table.focus()

    # actions (all of them only read)

    def action_filter(self) -> None:
        box = self.query_one(Input)
        box.display = True
        box.focus()

    def action_clear(self) -> None:
        box = self.query_one(Input)
        if box.display:
            box.value, box.display = "", False
            self.table.focus()
        elif len(self.app.screen_stack) > 1:
            self.app.pop_screen()

    def action_limit(self) -> None:
        if self.view.limited:
            def done(value: int | None) -> None:
                if value is not None:
                    self.app.set_limit(value)
                    self.refill()
            self.app.push_screen(LimitPrompt(self.app.limit), done)

    def action_all(self) -> None:
        if self.view.limited:
            self.app.toggle_all()
            self.refill()

    def action_sort_next(self) -> None:
        keys = [c.key for c in self.view.columns if not (self.narrow and c.low)]
        here = keys.index(self.sort) if self.sort in keys else -1
        self.sort, self.reverse = keys[(here + 1) % len(keys)], False
        self.refill()

    def action_reverse(self) -> None:
        self.reverse = not self.reverse
        self.refill()

    def action_reload(self) -> None:
        self.reload()

    def action_open(self) -> None:
        row = self.current()
        if url := web_url(str(row.get("url", ""))) if row else "":
            self.app.open_url(url)
            self.say(url)
        else:
            self.say("no web link on this row (y copies the session command or path)")

    def action_copy(self) -> None:
        row = self.current() or {}
        keys = ("url", "resume", "link", "path", "repo_path", "name")
        if self.view.name == "branches":
            keys = ("name",)
        for key in keys:
            if value := clean(str(row.get(key) or "")):
                self.app.copy_to_clipboard(value)
                self.say(f"copied: {value}")
                return

    def say(self, message: str) -> None:
        self.app.notify(message, markup=False)
