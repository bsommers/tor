"""Regressions for the phase 3 review."""

from __future__ import annotations

from conftest import git, make_repo
from fake_gh import pr
from test_agents import T0, database, turn, write
from test_review2 import fake_github, make_ring, names, status

from one_ring import activity, agents


def test_failed_token_lookup_keeps_the_recorded_account():
    fake = fake_github()
    fake.prs = [pr("bob/priv", 1, "x", author="bob")]
    ring = make_ring(fake, extra_owners=("bob",))
    ring.sync()
    fake.token_errors["bob"] = "cannot unlock the keyring"
    assert status(make_ring(fake, extra_owners=("bob",)).sync())["bob"] == "error"
    fake.token_errors.clear()
    del fake.tokens["bob"]  # now really logged out: only the public repo is visible
    fake.repos = [r for r in fake.repos if r["full"] != "bob/priv"]
    fake.prs = []
    ring = make_ring(fake, extra_owners=("bob",))
    assert status(ring.sync())["bob"] == "partial"
    assert "bob/priv" in names(ring) and len(ring.pull_requests()) == 1


def test_tags_and_remote_refs_are_not_inferred_as_branches(root):
    repo = make_repo(root / "r", commits=2)
    git(repo, "tag", "v1.0", "HEAD~1")
    git(repo, "remote", "add", "origin", "git@github.com:a/b.git")
    git(repo, "update-ref", "refs/remotes/origin/main", "HEAD")
    check = activity._not_a_branch(str(repo))
    for name in ("v1.0", "origin/main", "origin/gone", "main~1"):
        entries = [(10, f"checkout: moving from main to {name}")]
        assert activity.branch_at(entries, "", 20, check) == "", name
    git(repo, "pack-refs", "--all")
    assert activity._not_a_branch(str(repo))("v1.0")
    for name in ("main", "feature/deleted"):
        entries = [(10, f"checkout: moving from x to {name}")]
        assert activity.branch_at(entries, "", 20, check) == name


def _codex(home, thread_source="subagent"):
    database(home / ".codex/state_5.sqlite",
             "CREATE TABLE threads (id, cwd, git_branch, created_at, updated_at,"
             " created_at_ms, updated_at_ms, thread_source, source);"
             "CREATE TABLE thread_spawn_edges (parent_thread_id, child_thread_id);",
             ("INSERT INTO threads VALUES ('root','/x','db',0,?,0,0,'','')", (T0,)),
             ("INSERT INTO threads VALUES ('kid','/x','db',0,?,0,0,?,'')", (T0, thread_source)),
             ("INSERT INTO thread_spawn_edges VALUES (?,?)", ("root", "kid")))


def test_unreadable_codex_database_keeps_parents(isolated, ring):
    _codex(isolated)
    for sid in ("root", "kid", "new-kid"):
        meta = {"id": sid, "cwd": "/x", "timestamp": "2026-01-01T00:00:00Z"}
        if sid == "new-kid":
            meta["source"] = {"subagent": {"thread_spawn": {"parent_thread_id": "root"}}}
        write(isolated / f".codex/sessions/2026/01/01/rollout-x-{sid}.jsonl",
              {"type": "session_meta", "payload": meta}, turn("/x", T0))
    ring.index_agents()
    (isolated / ".codex/state_5.sqlite").write_bytes(b"not a database" * 100)
    assert ring.index_agents().errors
    (top,) = ring.activity()
    assert (top["session_id"], top["subagents"]) == ("root", 2)
    rows = {e["session_id"]: e for e in ring.activity(subagents=True)}
    assert rows["kid"]["parent"] == "root" and rows["kid"]["branch"] == "db"


def _row(sid, parent, end):
    return {"agent": "claude", "session_id": sid, "parent": parent, "repo": "",
            "repo_path": "", "cwd": "", "branch_name": "", "branch_source": "",
            "start_ts": 1, "end_ts": end, "mapping": "", "link": "", "home": ""}


def test_all_descendants_roll_up_to_the_root():
    rows = [_row("a", "", 10), _row("b", "a", 20), _row("c", "b", 99), _row("d", "", 50)]
    first, second = activity.queue(rows)
    assert (first["session_id"], first["subagents"], first["end_ts"]) == ("a", 2, 99)
    assert second["session_id"] == "d"
    cycle = [_row("x", "y", 1), _row("y", "x", 2)]
    assert len(activity.queue(cycle)) == 2


def test_resume_command_for_other_claude_directories(isolated, tmp_path):
    def resume(path):
        return agents.resume_command("claude", "s", "", str(path))
    assert resume(isolated / ".claude") == "claude --resume s"
    assert resume(isolated / ".claude-w") == "CLAUDE_CONFIG_DIR=~/.claude-w claude --resume s"
    assert resume(isolated / "work") == "CLAUDE_CONFIG_DIR=~/work claude --resume s"
    assert resume(tmp_path / "my dir/.claude-x") == (
        f"CLAUDE_CONFIG_DIR='{tmp_path}/my dir/.claude-x' claude --resume s")
