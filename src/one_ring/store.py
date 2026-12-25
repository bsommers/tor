"""SQLite index. It is a cache of what the scanner saw and can always be rebuilt."""

from __future__ import annotations

import json
import os
import sqlite3
import time
from contextlib import contextmanager
from dataclasses import fields
from pathlib import Path

from .model import Branch, Repo, Worktree

SCHEMA_VERSION = 2
_NESTED = ("branches", "worktrees")


def _columns(cls) -> list[str]:
    return [f.name for f in fields(cls) if f.name not in _NESTED]


def _load(cls, row: sqlite3.Row):
    kwargs = {}
    for f in fields(cls):
        if f.name in _NESTED:
            continue
        value = row[f.name]
        if f.type == "bool":
            value = bool(value)
        elif f.name == "errors":
            value = json.loads(value)
        kwargs[f.name] = value
    return cls(**kwargs)


class Store:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        if not path.exists():
            os.close(os.open(path, os.O_CREAT | os.O_WRONLY, 0o600))  # private repo facts
        self.db = sqlite3.connect(path, timeout=30)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA foreign_keys = ON")
        self._enable_wal()
        self._migrate()

    def _enable_wal(self) -> None:
        # Switching journal mode does not wait on the busy timeout, so retry.
        for attempt in range(100):
            try:
                self.db.execute("PRAGMA journal_mode = WAL")
                return
            except sqlite3.OperationalError:
                if attempt == 99:
                    raise
                time.sleep(0.05)

    @contextmanager
    def _transaction(self, mode: str = "DEFERRED"):
        """An explicit transaction: sqlite3 opens none for reads or schema changes."""
        self.db.execute(f"BEGIN {mode}")
        try:
            yield
        except BaseException:
            self.db.rollback()
            raise
        self.db.commit()

    def _version(self) -> int:
        return self.db.execute("PRAGMA user_version").fetchone()[0]

    def _migrate(self) -> None:
        if self._version() == SCHEMA_VERSION:
            return
        with self._transaction("IMMEDIATE"):  # one migrator at a time, all or nothing
            if self._version() != SCHEMA_VERSION:
                self._create()

    def _create(self) -> None:
        repo_cols = ", ".join(c for c in _columns(Repo) if c != "git_dir")
        for table in ("branches", "worktrees", "repos"):
            self.db.execute(f"DROP TABLE IF EXISTS {table}")
        self.db.execute(f"CREATE TABLE repos (git_dir TEXT PRIMARY KEY, {repo_cols})")
        for table, cls in (("branches", Branch), ("worktrees", Worktree)):
            self.db.execute(
                f"CREATE TABLE {table} (repo TEXT NOT NULL REFERENCES repos(git_dir) "
                f"ON DELETE CASCADE, {', '.join(_columns(cls))})")
            self.db.execute(f"CREATE INDEX {table}_repo ON {table}(repo)")
        self.db.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")

    def _insert(self, table: str, record, cls, extra: dict) -> None:
        row = {c: getattr(record, c) for c in _columns(cls)} | extra
        if "errors" in row:
            row["errors"] = json.dumps(row["errors"])
        marks = ", ".join("?" * len(row))
        self.db.execute(f"INSERT INTO {table} ({', '.join(row)}) VALUES ({marks})",
                        list(row.values()))

    def save(self, repos: list[Repo], remove: list[str]) -> None:
        with self.db:
            for git_dir in [*remove, *(r.git_dir for r in repos)]:
                self.db.execute("DELETE FROM repos WHERE git_dir = ?", (git_dir,))
            for repo in repos:
                self._insert("repos", repo, Repo, {})
                for branch in repo.branches:
                    self._insert("branches", branch, Branch, {"repo": repo.git_dir})
                for wt in repo.worktrees:
                    self._insert("worktrees", wt, Worktree, {"repo": repo.git_dir})

    def repos(self) -> list[Repo]:
        with self._transaction():  # one snapshot, even while a scan commits
            return self._repos()

    def _repos(self) -> list[Repo]:
        out = {r["git_dir"]: _load(Repo, r)
               for r in self.db.execute("SELECT * FROM repos ORDER BY path")}
        for table, cls in (("branches", Branch), ("worktrees", Worktree)):
            for row in self.db.execute(f"SELECT * FROM {table} ORDER BY rowid"):
                getattr(out[row["repo"]], table).append(_load(cls, row))
        return list(out.values())

    def close(self) -> None:
        self.db.close()
