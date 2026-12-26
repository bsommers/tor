"""TUI: Textual pilot over a fake core with synthetic data."""

import asyncio
import json

import pytest
from textual.widgets import Button, DataTable, Input, TabbedContent

from one_ring import actions
from one_ring.cli import build_parser
from one_ring.model import Branch, Repo, Worktree
from one_ring.themes import TOKENS
from one_ring.tui.app import OneRingApp, RepoScreen
from one_ring.tui.data import VIEWS, order, select
from one_ring.tui.modals import ActionPreview, Details, Help, LimitPrompt
from one_ring.tui.pane import Pane, web_url

EVIL = "[red]x[/] [/] [@click=app.quit]y[/] \x1b[31m\n\u202ez"


def entry(i, agent="claude", repo="app", **extra):
    return {"agent": agent, "session_id": f"s{i:03}", "parent": "", "repo": repo,
            "repo_path": f"/x/{repo}", "cwd": f"/x/{repo}", "branch": f"b{i}",
            "branch_source": "recorded", "start_ts": 1000 + i, "end_ts": 2000 + i,
            "duration": i % 7, "subagents": 0, "mapping": "git", "link": "/x/log",
            "resume": "", **extra}


class FakeRing:
    def __init__(self, sessions=None):
        self.sessions = [entry(i, "codex" if i % 3 == 0 else "claude") for i in range(60)] \
            if sessions is None else sessions
        repo = Repo("/x/app/.git", "/x/app", "app", head_branch="main", dirty=2,
                    scanned_at=5, last_commit_ts=9)
        repo.branches = [Branch("main", "a" * 40, 9, is_default=True),
                         Branch(EVIL, "b" * 40, 8, subject=EVIL, unpushed=1)]
        repo.worktrees = [Worktree("/x/app", branch="main", is_main=True)]
        self.all = [repo, Repo("/x/other/.git", "/x/other", "other", scanned_at=5)]

    def activity(self, limit=25):
        assert limit == 0
        rows = sorted(self.sessions, key=lambda e: -e["end_ts"])
        return [dict(r) for r in rows]

    def repos(self):
        return self.all

    def repo(self, query):
        return next(r for r in self.all if r.git_dir == query)

    def branches(self, repo=""):
        return [{"repo": r.name, "repo_path": r.path, **vars(b), "github": None}
                for r in self.all if not repo or r.git_dir == repo for b in r.branches]

    def worktrees(self, repo=""):
        return [{"repo": r.name, "repo_path": r.path, **vars(w), "dirty": w.dirty}
                for r in self.all if r.git_dir == repo for w in r.worktrees]

    def pull_requests(self, repo=""):
        return [{"repo": "o/app", "number": 7, "title": EVIL, "author": EVIL, "draft": True,
                 "review": "", "checks": "fail", "updated_ts": 3, "created_ts": 1,
                 "url": "https://github.com/o/app/pull/7", "head_ref": "t", "head_repo": "o/app",
                 "clones": ["/x/app"], "local_branches": []}]

    def owners(self):
        return [{"owner": "o", "status": "partial", "synced_at": 5}]


def drive(test, ring=None, size=(140, 40), **kwargs):
    async def main():
        app = OneRingApp(ring or FakeRing(), **kwargs)
        async with app.run_test(size=size) as pilot:
            await settle(pilot)
            await test(app, pilot)
    asyncio.run(main())


async def settle(pilot):
    await pilot.pause()
    await pilot.app.workers.wait_for_complete()
    await pilot.pause()


def pane(app) -> Pane:
    screen = app.screen
    if isinstance(screen, RepoScreen):
        active = screen.query_one(TabbedContent).active.removeprefix("tab-")
        return screen.query_one(f"#pane-{active}", Pane)
    return screen.query_one(Pane)


def column(app, key):
    p = pane(app)
    return [str(p.table.get_cell(row, key)) for row in p.shown]


def status(app):
    return str(pane(app).status())


def test_limit_then_sort():
    async def check(app, pilot):
        assert pane(app).table.row_count == 50 and "latest 50 of 60" in status(app)
        await pilot.press("n")
        assert isinstance(app.screen, LimitPrompt)
        await pilot.press("5", "enter")
        await settle(pilot)
        ids = lambda: [r["session_id"] for r in pane(app).shown.values()]
        newest = ["s059", "s058", "s057", "s056", "s055"]
        assert ids() == newest
        await pilot.press("s")  # by agent: the same five, reordered
        assert pane(app).sort == "agent" and sorted(ids()) == sorted(newest)
        assert column(app, "agent") == sorted(column(app, "agent"))
        await pilot.press("S")
        assert column(app, "agent") == sorted(column(app, "agent"), reverse=True)
        await pilot.press("a")
        assert pane(app).table.row_count == 60 and "all 60" in status(app)
        await pilot.press("a")
        assert pane(app).table.row_count == 5
        await pilot.press("n", "x", "enter")
        assert isinstance(app.screen, LimitPrompt)  # invalid: stays open
        await pilot.press("escape")
        assert app.limit == 5

    drive(check)
    saved = []

    async def again(app, pilot):
        saved.append(app.limit)

    drive(again)
    assert saved == [5]


def test_header_click_and_cursor_kept():
    async def check(app, pilot):
        await pilot.press("j", "j", "j")
        key = pane(app).current_key()
        table = pane(app).table
        column_ = table.ordered_columns[1]
        table.post_message(DataTable.HeaderSelected(table, column_.key, 1, column_.label))
        await pilot.pause()
        assert pane(app).sort == "agent" and pane(app).current_key() == key
        assert "▲" in str(pane(app).table.ordered_columns[1].label)
        await pilot.press("r")
        await settle(pilot)
        assert pane(app).current_key() == key
        await pilot.press("G")
        assert table.cursor_row == table.row_count - 1
        await pilot.press("g")
        assert table.cursor_row == 0

    drive(check)


def test_sort_matches_core_rule():
    from one_ring import activity

    rows = [{"agent": "claude", "session_id": f"s{i}", "parent": "", "repo": "R" if i % 2 else "a",
             "repo_path": "", "cwd": "", "branch_name": str(i % 3), "branch_source": "",
             "start_ts": i % 4, "end_ts": i, "mapping": "", "link": "", "home": ""}
            for i in range(9)]
    base = activity.queue(rows, limit=0)
    view = VIEWS["activity"]
    for sort in activity.SORTS:
        for reverse in (False, True):
            want = activity.queue(rows, limit=4, sort=sort, reverse=reverse)
            got, total = select(view, [dict(r, id=r["session_id"]) for r in base], "", 4,
                                sort, reverse)
            assert total == 9
            assert [r["session_id"] for r in got] == [r["session_id"] for r in want]
    assert order(view, [], "time", False) == []


def test_filter_typing_does_not_trigger_bindings():
    async def check(app, pilot):
        await pilot.press("slash")
        await pilot.press(*"agent:codex", "space", *"q", "backspace")
        assert app.screen.query_one(Input).value == "agent:codex "
        assert set(column(app, "agent")) == {"codex"}
        assert "latest 20 of 20" in status(app)  # filtered before the limit
        await pilot.press("1", "2", "a", "s", "x", "t")
        assert app.current_mode == "activity" and app.theme == "mordor"
        assert app.limit == 50 and len(app.screen_stack) == 1
        await pilot.press("escape")
        assert pane(app).table.row_count == 50

    drive(check)


def test_screens_drill_down_and_untrusted_text():
    async def check(app, pilot):
        await pilot.press("2")
        await settle(pilot)
        assert app.current_mode == "repos" and pane(app).table.row_count == 2
        await pilot.press("enter")
        await settle(pilot)
        assert isinstance(app.screen, RepoScreen)
        assert pane(app).table.row_count == 2
        shown = column(app, "branch")
        assert any("[red]x[/]" in s for s in shown)
        assert not any(c in s for s in shown for c in "\x1b\n\u202e")
        app.screen.query_one(TabbedContent).active = "tab-activity"
        await settle(pilot)
        assert pane(app).table.row_count == 50
        app.screen.query_one(TabbedContent).active = "tab-worktrees"
        await settle(pilot)
        assert pane(app).table.row_count == 1
        await pilot.press("escape")
        assert not isinstance(app.screen, RepoScreen)
        for key, mode in (("3", "branches"), ("4", "prs")):
            await pilot.press(key)
            await settle(pilot)
            assert app.current_mode == mode and pane(app).table.row_count
            await pilot.press("enter")
            await pilot.pause()
            assert isinstance(app.screen, Details)
            await pilot.press("escape")
        assert "[@click=app.quit]" in column(app, "title")[0]
        assert "not ok: o" in status(app)
        await pilot.press("y")
        assert app.clipboard == "https://github.com/o/app/pull/7"

    drive(check)


def test_open_only_web_urls(monkeypatch):
    for bad in ("file:///etc/passwd", "javascript:alert(1)", "/x/log", "https://a b", "http:x",
                "https://e.invalid/\x1b", "http://[", ""):
        assert web_url(bad) == ""
    opened = []

    async def check(app, pilot):
        monkeypatch.setattr(app, "open_url", opened.append)
        await pilot.press("o")  # a session has no web link
        await pilot.press("4")
        await settle(pilot)
        await pilot.press("o")

    drive(check)
    assert opened == ["https://github.com/o/app/pull/7"]


def test_actions_cannot_run(monkeypatch):
    for name in actions.ACTIONS:
        monkeypatch.setitem(actions.ACTIONS, name, lambda: pytest.fail("action ran"))

    async def check(app, pilot):
        await pilot.press("x")
        await pilot.pause()
        assert isinstance(app.screen, ActionPreview)
        buttons = list(app.screen.query(Button))
        assert len(buttons) == len(actions.ACTIONS) and all(b.disabled for b in buttons)
        for button in buttons:
            await pilot.click(f"#{button.id}")
        await pilot.press("enter", "escape")
        await pilot.press("question_mark")
        assert isinstance(app.screen, Help)

    drive(check)


@pytest.mark.parametrize("name", list(TOKENS))
def test_every_theme_mounts(name):
    async def check(app, pilot):
        assert app.theme == name
        for key in "2341":
            await pilot.press(key)
            await settle(pilot)
        await pilot.press("x", "escape", "question_mark", "escape")

    drive(check, theme=name)


def test_theme_cycle_persists_and_bad_state(tmp_path):
    state = tmp_path / "tui.json"
    state.write_text("[1]")

    async def check(app, pilot):
        assert app.theme == "mordor" and app.limit == 50
        await pilot.press("t")
        await pilot.pause()

    drive(check, state=state)
    assert json.loads(state.read_text())["theme"] == "fellowship"

    async def kept(app, pilot):
        assert app.theme == "fellowship"

    drive(kept, state=state)


def _luminance(colour):
    parts = [int(colour[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    r, g, b = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in parts]
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def test_theme_contrast():
    for name, t in TOKENS.items():
        for fg in ("foreground", "primary", "accent", "error", "success"):
            for bg in ("background", "surface"):
                hi, lo = sorted((_luminance(t[fg]), _luminance(t[bg])), reverse=True)
                assert (hi + 0.05) / (lo + 0.05) >= 4.5, (name, fg, bg)


def test_empty_error_and_narrow():
    class Broken(FakeRing):
        def pull_requests(self, repo=""):
            raise RuntimeError("[/] boom")

    async def check(app, pilot):
        assert "no agent sessions" in status(app)
        await pilot.press("j", "enter", "s", "y", "o")
        await pilot.press("4")
        await settle(pilot)
        assert "error: [/] boom" in status(app)

    drive(check, ring=Broken(sessions=[]))

    async def narrow(app, pilot):
        assert not pane(app).query_one(".detail").display
        assert [c.key.value for c in pane(app).table.ordered_columns] == [
            "time", "agent", "repo", "branch"]

    drive(narrow, size=(80, 24))


def test_real_core_and_cli_entry(ring):
    async def check(app, pilot):
        for key in "2341":
            await pilot.press(key)
            await settle(pilot)
            assert not pane(app).error

    drive(check, ring=ring)
    assert build_parser().parse_args(["tui", "--theme", "mordor"]).theme == "mordor"
