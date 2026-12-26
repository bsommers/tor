"""Regressions from the review of phases 4 and 6."""

from __future__ import annotations

import asyncio

import pytest
from conftest import git, make_repo
from mcp import Client
from test_api import add_sessions, reader, session

from one_ring import cli, mcp_server, query
from one_ring.core import OneRing
from one_ring.scanner import redact_url
from one_ring.tui import data

SECRET = "hunter2token"


@pytest.fixture
def indexed(root, ring) -> OneRing:
    repo = make_repo(root / "alpha")
    for n in range(12):
        git(repo, "branch", f"b{n:02d}")
    ring.scan([root], enricher=False)
    add_sessions(ring, [session(n, str(repo), "main") for n in range(1, 301)])
    return ring


def test_mcp_cap_covers_both_copies_of_the_data(indexed):
    async def run():
        async with Client(mcp_server.build(reader())) as client:
            return await client.call_tool(
                "list_activity", {"latest": "all", "limit": "all", "detail": "full"})
    result = asyncio.run(run())
    size = sum(len(c.text) for c in result.content) + len(query.dumps(result.structured_content))
    assert size <= query.MCP_MAX_CHARS
    assert result.structured_content["next_cursor"]


def test_get_repo_reports_capped_lists(indexed):
    result = query.get_repo(reader(), query.RepoParams(repo="alpha"), query.HTTP_LIMITS)
    assert result.totals["activity"] == 300 and len(result.activity) == 10
    assert result.truncated


def test_tui_pr_view_of_a_repo_without_github_remote_is_empty(indexed):
    assert data.load_prs(indexed, str(indexed.repos()[0].git_dir)).rows == []


def test_tui_command_does_not_create_the_index(monkeypatch):
    seen = []
    monkeypatch.setattr("one_ring.tui.run_tui", lambda ring, theme=None: seen.append(ring))
    assert cli.main(["tui"]) in (0, None)
    assert seen[0].readonly
    assert not seen[0].db_path.exists()


@pytest.mark.parametrize("url", [
    f"git+https://u:{SECRET}@h/x", f"u:{SECRET}@host:repo", f"https://{SECRET}@h/x.git",
    f"helper::https://u:{SECRET}@h/x", f"ssh://u:{SECRET}@h:22/x", f"https://h/x?t={SECRET}",
])
def test_redact_url_drops_credentials(url):
    out = redact_url(url)
    assert SECRET not in out and redact_url(out) == out


@pytest.mark.parametrize("url", [
    f"https://u:{SECRET}@h/x?r=https://y", f"https://h?token={SECRET}", f"https://h#{SECRET}",
    f"https://h/x?t={SECRET}&r=a://b", f"helper::https://u:{SECRET}@h/x#://",
])
def test_redact_url_is_not_fooled_by_queries(url):
    out = redact_url(url)
    assert SECRET not in out and redact_url(out) == out and "h" in out


def test_redact_url_keeps_ordinary_urls():
    for url in ("git@github.com:o/r.git", "https://github.com/o/r", "/srv/git/a@b:c",
                "file:///srv/x#1"):
        assert redact_url(url) == url


def test_stored_credentials_are_hidden_and_then_scrubbed(root, ring):
    make_repo(root / "alpha")
    ring.scan([root], enricher=False)
    leaked = f"git+https://u:{SECRET}@h/x"
    ring._with_store(lambda s: (s.db.execute("UPDATE repos SET remote_url = ?", (leaked,)),
                                s.db.commit()))
    assert SECRET not in reader().repos()[0].remote_url
    ring._with_store(lambda s: s.save([], []))  # any scan, even one not covering the repo
    assert SECRET not in ring._with_store(lambda s: s.rows("SELECT remote_url FROM repos"))[0][
        "remote_url"]
