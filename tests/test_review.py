"""Regression tests for the phase 1 review findings."""

import os
import shutil
import subprocess
import sys
import threading

from conftest import commit, git, make_repo

from one_ring import git as ring_git
from one_ring.store import Store


def test_names_that_clean_alike_stay_separate_repos(root, ring):
    make_repo(root / "a\tb")
    make_repo(root / "a?b")
    result = ring.scan([root])
    assert result.repos == 2 and not result.errors
    assert len({r.git_dir for r in ring.repos()}) == 2
    assert ring.scan([root]).removed == 0
    for repo in ring.repos():
        assert ring.repo(repo.git_dir).git_dir == repo.git_dir


def test_non_utf8_names_stay_separate(root, ring):
    for raw in (b"x\xff", b"x\xfe"):
        make_repo(root / os.fsdecode(raw))
    result = ring.scan([root])
    assert result.repos == 2 and len(ring.repos()) == 2


def test_a_repo_that_cannot_be_read_keeps_its_record(root, ring):
    repo = make_repo(root / "r")
    ring.scan([root])
    (repo / ".git" / "config").write_text("[broken\n")
    result = ring.scan([root])
    assert result.errors and result.removed == 0
    assert ring.repo("r").unpushed == 1


def test_origin_head_wins_over_a_stale_local_master(tmp_path, root, ring):
    seed = make_repo(tmp_path / "seed")
    git(seed, "branch", "master")
    git(seed, "checkout", "-qb", "develop")
    commit(seed, "d")
    git(tmp_path, "clone", "-q", str(seed), str(root / "app"))
    repo = root / "app"
    git(repo, "branch", "--no-track", "master", "origin/master")
    git(repo, "checkout", "-qb", "topic")
    git(repo, "branch", "-qD", "develop")
    ring.scan([root])
    found = ring.repo("app")
    branches = {b.name: b for b in found.branches}
    assert found.default_branch == "develop"
    assert branches["topic"].base == "origin/develop" and branches["topic"].merged
    assert not branches["master"].is_default


def test_reused_worktree_path_is_not_credited_to_the_old_repo(root, ring):
    repo = make_repo(root / "old")
    git(repo, "worktree", "add", "-qb", "w", str(root / "wt"))
    shutil.rmtree(root / "wt")
    make_repo(root / "wt")
    (root / "wt" / "u").write_text("u")
    ring.scan([root])
    old = ring.repo("old")
    assert old.dirty == 0
    assert [w.missing for w in old.worktrees] == [False, True]
    assert ring.repo(str(root / "wt")).name == "wt"


def test_reads_are_one_snapshot_while_a_scan_writes(root, ring, monkeypatch):
    make_repo(root / "a")
    ring.scan([root])
    reader = Store(ring.db_path)
    real = reader.db

    class Between:
        """Commits a new repo from another connection after the repos table is read."""

        done = False

        def execute(self, sql, *args):
            if "FROM branches" in sql and not self.done:
                Between.done = True
                make_repo(root / "b")
                ring.scan([root])
            return real.execute(sql, *args)

        def __getattr__(self, name):
            return getattr(real, name)

    reader.db = Between()
    assert [r.name for r in reader.repos()] == ["a"]
    assert Between.done
    reader.close()


def test_concurrent_first_runs_do_not_collide(tmp_path):
    for attempt in range(5):
        path = tmp_path / f"i{attempt}.db"
        failures = []
        barrier = threading.Barrier(8)

        def open_store():
            barrier.wait()
            try:
                Store(path).close()
            except Exception as exc:  # collected for the assertion
                failures.append(exc)

        threads = [threading.Thread(target=open_store) for _ in range(8)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        assert not failures


def test_interrupted_migration_leaves_nothing_half_built(tmp_path):
    path = tmp_path / "i.db"
    code = ("import os, sys, sqlite3; from pathlib import Path; from one_ring import store\n"
            "real = store.Store._create\n"
            "def die(self): real(self); os._exit(9)\n"
            "store.Store._create = die; store.Store(Path(sys.argv[1]))")
    assert subprocess.run([sys.executable, "-c", code, str(path)]).returncode == 9
    db = sqlite3_tables(path)
    assert db == []
    Store(path).close()


def sqlite3_tables(path):
    import sqlite3

    db = sqlite3.connect(path)
    try:
        return db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
    finally:
        db.close()


def test_lfs_filter_is_off_in_a_repo_that_defines_lfs_extensions(tmp_path, root, ring,
                                                                monkeypatch):
    marker = tmp_path / "RAN"
    fake = tmp_path / "lfs.sh"
    fake.write_text(f"#!/bin/sh\ntouch '{marker}'\ncat\n")
    fake.chmod(0o755)
    config = os.environ["GIT_CONFIG_GLOBAL"]
    with open(config, "a") as handle:
        handle.write(f"[filter \"lfs\"]\n clean = {fake}\n required = true\n")
    repo = make_repo(root / "r")
    (repo / ".git" / "info").mkdir(exist_ok=True)
    (repo / ".git" / "info" / "attributes").write_text("f0 filter=lfs\n")

    def rescan():
        marker.unlink(missing_ok=True)
        os.utime(repo / "f0", (1, 1))
        ring.scan([root])
        return marker.exists()

    assert rescan()  # the user's own global filter still runs in an ordinary repo
    git(repo, "config", "lfs.extension.evil.clean", "touch /nonexistent")
    assert not rescan()


def test_lfs_overrides_cover_every_scope():
    out = ring_git.filter_overrides([("global", "filter.lfs.clean", "git-lfs clean"),
                                     ("local", "lfs.extension.x.clean", "boom")])
    assert out["filter.lfs.clean"] == "" and out["filter.lfs.process"] == ""
