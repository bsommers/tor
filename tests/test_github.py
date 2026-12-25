import json

import pytest
from conftest import commit, git, make_repo
from fake_gh import TOKENS, FakeGitHub, pr, repo

from one_ring import config
from one_ring import gh as gh_mod
from one_ring.cli import main
from one_ring.core import LookupFailed, OneRing
from one_ring.remotes import apply_insteadof, parse_remote


def make_ring(fake, **github):
    settings = config.GitHubSettings(**{"users": ("alice",), "extra_owners": ("bob", "nobody"),
                                        **github})
    return OneRing(config.Config(github=settings), gh=gh_mod.Gh(fake))


@pytest.fixture
def fake():
    fake = FakeGitHub()
    fake.owners["bob"] = "User"
    fake.repos = [repo(f"acme/r{i}") for i in range(5)] + [repo("alice/solo"),
                                                           repo("bob/thing")]
    return fake


def status(result):
    return {o["owner"]: o["status"] for o in result.owners}


def test_sync_pages_through_owners_orgs_and_reports_a_missing_one(fake):
    ring = make_ring(fake)
    result = ring.sync()
    assert status(result) == {"alice": "ok", "acme": "ok", "bob": "ok", "nobody": "not_found"}
    assert result.repos == 7 and len(ring.github_repos()) == 7
    assert len(ring.github_repos(owner="acme")) == 5
    assert {o["owner"]: o["account"] for o in result.owners}["bob"] == "bob"
    assert {o["owner"]: o["account"] for o in result.owners}["acme"] == "alice"
    missing = next(o for o in ring.owners() if o["owner"] == "nobody")
    assert missing["status"] == "not_found" and "no access" in missing["error"]


def test_only_queries_are_sent_and_tokens_are_never_stored_or_shown(fake, capsys, monkeypatch):
    fake.fail["acme"] = (1, "", f"HTTP 401 for token {TOKENS['alice']}")
    ring = make_ring(fake)
    result = ring.sync()
    assert status(result)["acme"] == "error"
    for argv, env in fake.calls:
        assert argv[:3] in (["gh", "auth", "token"], ["gh", "api", "graphql"])
        assert not any(t in part for part in argv for t in TOKENS.values())
        assert set(env) <= {"GH_TOKEN"}
    shown = json.dumps([result.owners, result.warnings, ring.owners()])
    stored = ring.db_path.read_bytes()
    wal = ring.db_path.with_name(ring.db_path.name + "-wal")
    stored += wal.read_bytes() if wal.exists() else b""
    for token in TOKENS.values():
        assert token not in shown and token.encode() not in stored


@pytest.mark.parametrize("text", ["mutation { x }", "query { a } mutation { b }",
                                  "subscription { x }", "{ viewer { login } }"])
def test_anything_but_a_query_is_refused(fake, text):
    with pytest.raises(gh_mod.GhError, match="refusing"):
        gh_mod.Gh(fake).query(text)
    assert fake.calls == []


def test_branches_are_relisted_only_when_something_changed(fake):
    fake.repos = [repo("alice/solo", {f"b{i}": str(i) * 40 for i in range(5)} | {"main": "a" * 40})]
    ring = make_ring(fake, extra_owners=())
    assert ring.sync().branches == 6  # followed the cursor
    assert ring.sync().branch_repos == 0
    assert ring.sync(full=True).branch_repos == 1
    fake.repos[0]["pushed"] = "2030-02-01T00:00:00Z"
    del fake.repos[0]["branches"]["b0"]
    assert ring.sync().branches == 5
    assert len(ring.remote_branches()) == 5


def test_partial_failures_keep_cached_rows(fake):
    ring = make_ring(fake)
    ring.sync()
    fake.fail["acme"] = (1, "", "HTTP 500")
    result = ring.sync()
    assert status(result)["acme"] == "error" and status(result)["alice"] == "ok"
    assert len(ring.github_repos(owner="acme")) == 5
    row = next(o for o in ring.owners() if o["owner"] == "acme")
    assert row["repos"] == 5 and row["synced_at"] > 0

    fake.fail.clear()
    fake.repos = [r for r in fake.repos if r["full"] != "acme/r0"]
    ring.sync()  # a complete listing prunes
    assert len(ring.github_repos(owner="acme")) == 4


def test_one_bad_repo_in_a_branch_batch_marks_the_owner_partial(fake):
    ring = make_ring(fake)
    fake._repo = lambda r, real=fake._repo: real(r) | (
        {"nameWithOwner": "acme/vanished", "id": "v"} if r["full"] == "acme/r1" else {})
    result = ring.sync()
    assert status(result)["acme"] == "partial" and status(result)["alice"] == "ok"
    assert {b["repo"] for b in ring.remote_branches(owner="acme")} == {
        "acme/r0", "acme/r2", "acme/r3", "acme/r4"}


def test_stops_below_the_rate_floor_and_on_a_rate_limit(fake):
    fake.remaining = 10
    result = make_ring(fake, rate_floor=500).sync()
    assert status(result)["acme"] == "skipped"
    assert "rate floor" in next(o["error"] for o in result.owners if o["owner"] == "acme")

    fake.remaining = 5000
    fake.fail["login"] = (1, "", "HTTP 403: You have exceeded a secondary rate limit")
    fake.calls.clear()
    result = make_ring(fake).sync()
    assert set(status(result).values()) <= {"skipped"}
    assert sum("repositoryOwner" in " ".join(a) for a, _ in fake.calls) <= 2  # one per account


def test_no_login_for_a_user_keeps_going(fake):
    del fake.tokens["alice"]
    ring = make_ring(fake, extra_owners=("bob",))
    result = ring.sync()
    assert any("organizations were not listed" in w for w in result.warnings)
    assert status(result)["bob"] == "ok"


@pytest.mark.parametrize("url,expected", [
    ("https://github.com/o/r.git", ("github.com", "o", "r")),
    ("git@github.com:o/r", ("github.com", "o", "r")),
    ("ssh://git@ssh.github.com:443/o/r.git", ("github.com", "o", "r")),
    ("gh-work:o/r.git", ("github.com", "o", "r")),
    ("user@host.invalid:o/r.git", ("host.invalid", "o", "r")),
    ("https://github.com/o/r/extra", ("", "", "")),
    ("/srv/git/r.git", ("", "", "")),
    ("../r", ("", "", "")),
    ("file:///srv/o/r", ("", "", "")),
    ("https://github.com/o/..", ("", "", "")),
])
def test_parse_remote(url, expected):
    assert parse_remote(url, ("gh-work",)) == expected


def test_insteadof_uses_the_longest_prefix():
    rules = [("global", "url.https://github.com/.insteadof", "gh:"),
             ("global", "url.https://github.com/o/.insteadof", "gh:mine/")]
    assert apply_insteadof("gh:mine/r", rules) == "https://github.com/o/r"
    assert apply_insteadof("gh:x/r", rules) == "https://github.com/x/r"


def test_clones_branches_and_prs_are_matched(tmp_path, root, fake, capsys):
    clone = make_repo(root / "app", 2)
    base = git(clone, "rev-parse", "HEAD~1")
    tip = git(clone, "rev-parse", "HEAD")
    git(clone, "remote", "add", "origin", "git@github.com:acme/OldName.git")
    git(clone, "remote", "add", "fork", "https://github.com/alice/solo")
    git(clone, "branch", "behind-one", base)
    git(clone, "branch", "only-here")
    git(clone, "checkout", "-qb", "ahead-one")
    ahead = commit(clone, "more")
    git(clone, "checkout", "-q", "main")

    fake.renamed["acme/oldname"] = "acme/r0"
    fake.repos[0] = repo("acme/r0", {"main": tip, "behind-one": tip, "ahead-one": tip,
                                     "unfetched": "f" * 40, "theirs": "e" * 40}, prs=2)
    fake.prs = [pr("acme/r0", 1, "ahead-one", ahead), pr("acme/r0", 2, "behind-one", "d" * 40),
                pr("other/lib", 9, "main", head_repo="alice/solo",
                   title="[bold]x[/]\x1b\u202e")]

    ring = make_ring(fake)
    ring.scan([root])
    ring.sync()

    state = {b["name"]: b["github"] for b in ring.branches(repo="app")}
    assert state["main"]["state"] == "same" and state["main"]["repo"] == "acme/r0"
    assert (state["behind-one"]["state"], state["behind-one"]["behind"]) == ("behind", 1)
    assert (state["ahead-one"]["state"], state["ahead-one"]["ahead"]) == ("ahead", 1)
    assert state["only-here"]["state"] == "local-only"
    git(clone, "remote", "set-url", "origin", "git@github.com:acme/deleted.git")
    ring.scan([root])
    ring.sync()
    assert {b["github"]["state"] for b in ring.branches(repo="app")} == {"repo-gone"}
    git(clone, "remote", "set-url", "origin", "git@github.com:acme/OldName.git")
    ring.scan([root])

    prs = {p["number"]: p for p in ring.pull_requests()}
    assert prs[1]["local_branches"][0] | {"path": ""} == {
        "path": "", "branch": "ahead-one", "at_head": True}
    assert prs[2]["local_branches"][0]["at_head"] is False
    assert prs[9]["title"] == "[bold]x[/]??"  # someone else's repo, found by author
    assert [p["number"] for p in ring.pull_requests(repo="app")] == [1, 2, 9]
    assert [p["number"] for p in ring.pull_requests(repo="acme/r0")] == [1, 2]

    missing = ring.remote_branches(repo="app", not_local=True)
    assert {b["name"] for b in missing if b["repo"] == "acme/r0"} == {"unfetched", "theirs"}
    assert ring.github_repos(cloned=True, owner="acme")[0]["clones"] == [str(clone)]
    assert len(ring.github_repos(uncloned=True)) == 5
    assert ring.summary()["open_pull_requests"] == 3
    with pytest.raises(LookupFailed):
        ring.pull_requests(repo="nothing/here")

    for argv in (["prs"], ["remote-branches"], ["github-repos"], ["owners"], ["branches"],
                 ["show", "app"], ["summary"]):
        assert main(argv) == 0
        assert main([*argv, "--json"]) == 0
    assert "\x1b" not in capsys.readouterr().out


def test_cli_sync_needs_configured_owners(capsys):
    assert main(["sync"]) == 2
    assert "no GitHub users" in capsys.readouterr().err
