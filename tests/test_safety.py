import os

import pytest
from conftest import git, make_repo

from one_ring import actions
from one_ring import git as ring_git


def snapshot(path):
    out = {}
    for p in sorted(path.rglob("*")):
        st = p.lstat()
        out[str(p)] = (st.st_mtime_ns, st.st_size, st.st_mode)
    return out


def script(path, marker):
    path.write_text(f"#!/bin/sh\ntouch '{marker}'\ncat\n")
    path.chmod(0o755)
    return str(path)


def test_scan_never_runs_repo_configured_programs(tmp_path, root, ring):
    repo = make_repo(root / "evil", 4)
    marker = tmp_path / "PWNED"
    evil = script(tmp_path / "evil.sh", marker)
    included = tmp_path / "inc.cfg"
    included.write_text(f"[filter \"inc\"]\n clean = {evil}\n")
    (repo / ".git" / "info").mkdir(exist_ok=True)
    (repo / ".git" / "info" / "attributes").write_text(
        "f0 filter=plain\nf1 filter=x=y\nf2 filter=proc\nf3 filter=inc\n")
    (repo / ".git" / "hooks").mkdir(exist_ok=True)
    script(repo / ".git" / "hooks" / "post-index-change", marker)
    for key, value in (
        ("core.fsmonitor", evil), ("filter.x=y.clean", evil), ("filter.plain.clean", evil),
        ("filter.proc.process", evil), ("filter.plain.required", "true"),
        ("log.showSignature", "true"), ("gpg.program", evil), ("include.path", str(included)),
    ):
        git(repo, "config", key, value)
    for name in ("f0", "f1", "f2", "f3"):
        os.utime(repo / name, (1, 1))  # stat-dirty, so status has to re-read

    marker.unlink(missing_ok=True)
    result = ring.scan([root])
    assert result.repos == 1
    assert not marker.exists()


def test_filters_in_a_linked_worktree_config_are_not_run(tmp_path, root, ring):
    repo = make_repo(root / "r")
    git(repo, "worktree", "add", "-qb", "w", str(root / "w"))
    marker = tmp_path / "PWNED"
    evil = script(tmp_path / "evil.sh", marker)
    git(repo, "config", "extensions.worktreeConfig", "true")
    git(root / "w", "config", "--worktree", "filter.wt.clean", evil)
    (repo / ".git" / "info").mkdir(exist_ok=True)
    (repo / ".git" / "info" / "attributes").write_text("f0 filter=wt\n")
    os.utime(root / "w" / "f0", (1, 1))
    ring.scan([root])
    assert not marker.exists()


def test_scan_writes_nothing_into_the_repo(root, ring):
    repo = make_repo(root / "r", 3)
    git(repo, "worktree", "add", "-qb", "w", str(root / "w"))
    os.utime(repo / "f0", (1, 1))  # tempts status to refresh the index
    before = snapshot(root)
    ring.scan([root])
    assert snapshot(root) == before


@pytest.mark.parametrize("args", [
    ("branch", "-D", "x"), ("worktree", "prune"), ("worktree", "remove", "x"),
    ("push",), ("fetch",), ("symbolic-ref", "HEAD", "refs/heads/x"),
    ("symbolic-ref", "-q", "--delete"), ("config", "a.b", "c"), ("gc",),
])
def test_runner_refuses_writing_commands(tmp_path, args):
    with pytest.raises(ring_git.GitError, match="refusing"):
        ring_git.run(tmp_path, *args)


@pytest.mark.parametrize("name", list(actions.ACTIONS))
def test_actions_always_refuse(name):
    with pytest.raises(actions.ActionDisabledError):
        actions.ACTIONS[name]("anything", confirm=True, force=True)


def test_remote_credentials_are_not_stored(root, ring):
    repo = make_repo(root / "r")
    git(repo, "remote", "add", "origin", "https://user:s3cret@example.invalid/o/r.git")
    ring.scan([root])
    assert ring.repo("r").remote_url == "https://example.invalid/o/r.git"
    assert b"s3cret" not in ring.db_path.read_bytes()


def test_inherited_git_dir_is_ignored(tmp_path, root, ring, monkeypatch):
    make_repo(root / "r")
    other = make_repo(tmp_path / "other")
    monkeypatch.setenv("GIT_DIR", str(other / ".git"))
    ring.scan([root])
    assert [r.path for r in ring.repos()] == [str(root / "r")]
