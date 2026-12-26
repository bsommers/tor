"""Regressions for the phase 2 review."""

import sqlite3

from conftest import git, make_repo
from fake_gh import FakeGitHub, pr, repo
from test_github import make_ring, status

from one_ring import github as github_mod


def fake_github():
    fake = FakeGitHub()
    fake.owners["bob"] = "User"
    fake.repos = [repo("alice/solo"), repo("acme/r0"), repo("bob/pub"), repo("bob/priv")]
    return fake


def names(ring, **kw):
    return {r["repo"] for r in ring.github_repos(**kw)}


def test_a_failing_token_lookup_never_falls_back_and_prunes():
    fake = fake_github()
    fake.prs = [pr("bob/priv", 1, "x")]
    ring = make_ring(fake, extra_owners=("bob",))
    ring.sync()
    fake.token_errors["bob"] = "keyring is locked"
    fake.repos = [r for r in fake.repos if r["full"] != "bob/priv"]  # what others see
    fake.prs = []
    ring = make_ring(fake, extra_owners=("bob",))  # a new process: no cached token
    result = ring.sync()
    assert status(result)["bob"] == "error" and status(result)["alice"] == "ok"
    assert "bob/priv" in names(ring) and len(ring.pull_requests()) == 1


def test_a_listing_by_another_account_does_not_prune():
    fake = fake_github()
    fake.prs = [pr("bob/priv", 1, "x", author="bob")]
    ring = make_ring(fake, extra_owners=("bob",))
    ring.sync()
    del fake.tokens["bob"]  # logged out; alice sees only the public repo
    fake.repos = [r for r in fake.repos if r["full"] != "bob/priv"]
    fake.prs = []
    ring = make_ring(fake, extra_owners=("bob",))
    for _ in range(2):
        assert status(ring.sync())["bob"] == "partial"
    assert "bob/priv" in names(ring) and len(ring.pull_requests()) == 1
    accepted = make_ring(fake, extra_owners=("bob",), accounts=(("bob", "alice"),))
    assert status(accepted.sync())["bob"] == "ok"
    assert "bob/priv" not in names(accepted)


def test_forbidden_null_is_not_success_and_not_repo_gone(root):
    fake = fake_github()
    clone = make_repo(root / "app")
    git(clone, "remote", "add", "origin", "git@github.com:acme/secret.git")
    forbidden = (1, '{"data": {"repository": null, "rateLimit": {"cost": 1, "remaining": 5000}},'
                    ' "errors": [{"type": "FORBIDDEN", "message": "SAML enforcement"}]}', "")
    fake.fail["nameWithOwner } }"] = forbidden
    ring = make_ring(fake, extra_owners=())
    ring.scan([root])
    ring.sync()
    assert ring.branches(repo="app")[0]["github"]["state"] == "unknown"
    del fake.fail["nameWithOwner } }"]
    ring.sync()
    assert ring.branches(repo="app")[0]["github"]["state"] == "repo-gone"


def test_renames_are_followed_again_after_a_second_rename(root):
    fake = fake_github()
    clone = make_repo(root / "app")
    git(clone, "remote", "add", "origin", "git@github.com:acme/a.git")
    tip = git(clone, "rev-parse", "HEAD")
    fake.repos = [repo("acme/b", {"main": tip})]
    fake.renamed["acme/a"] = "acme/b"
    ring = make_ring(fake, extra_owners=())
    ring.scan([root])
    ring.sync()
    fake.repos = [repo("acme/c", {"main": tip})]
    fake.renamed["acme/a"] = "acme/c"
    ring.sync()
    state = ring.branches(repo="app")[0]["github"]
    assert (state["repo"], state["state"]) == ("acme/c", "same")


def test_branch_tracking_main_but_pushed_under_its_name(root):
    fake = fake_github()
    clone = make_repo(root / "app")
    base = git(clone, "rev-parse", "HEAD")
    git(clone, "remote", "add", "origin", "git@github.com:acme/r0.git")
    git(clone, "update-ref", "refs/remotes/origin/main", base)
    git(clone, "branch", "--track", "feature", "origin/main")
    fake.repos = [repo("acme/r0", {"main": base, "feature": base}, prs=1)]
    fake.prs = [pr("acme/r0", 1, "feature", base)]
    ring = make_ring(fake, extra_owners=())
    ring.scan([root])
    ring.sync()
    feature = next(b for b in ring.branches(repo="app") if b["name"] == "feature")
    assert feature["github"]["branch"] == "feature" and feature["github"]["state"] == "same"
    assert ring.pull_requests()[0]["local_branches"][0]["branch"] == "feature"


def test_authored_prs_go_when_the_user_is_removed():
    fake = fake_github()
    fake.prs = [pr("other/lib", 9, "main")]
    ring = make_ring(fake, extra_owners=())
    ring.sync()
    assert len(ring.pull_requests()) == 1
    make_ring(fake, users=("bob",), extra_owners=()).sync()
    assert ring.pull_requests() == []


def test_prs_of_a_failed_owner_are_not_relabelled_as_authored():
    fake = fake_github()
    fake.prs = [pr("bob/priv", 1, "x")]
    ring = make_ring(fake, extra_owners=("bob",))
    ring.sync()
    fake.fail["bob"] = (1, "", "HTTP 500")
    assert status(ring.sync())["bob"] == "error"
    with sqlite3.connect(ring.db_path) as db:
        assert db.execute("SELECT found_by FROM gh_pr").fetchall() == [("owner",)]


def test_closed_prs_leave_the_cache_above_the_search_cap(monkeypatch):
    monkeypatch.setattr(github_mod, "SEARCH_CAP", 4)
    fake = fake_github()
    fake.cap = 4
    fake.page_size = 4
    fake.repos = [repo("alice/solo")]
    fake.prs = [pr("alice/solo", n, f"b{n}", updated=f"2030-01-{n:02}T00:00:00Z")
                for n in range(1, 11)]
    ring = make_ring(fake, extra_owners=())
    ring.sync()
    assert len(ring.pull_requests()) == 10
    fake.prs = [p for p in fake.prs if p["number"] != 2]  # closed, far below the cap
    ring.sync()
    assert {p["number"] for p in ring.pull_requests()} == {1, 3, 4, 5, 6, 7, 8, 9, 10}
