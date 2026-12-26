"""SQLite index. It is a cache of what the scanner saw and can always be rebuilt."""

from __future__ import annotations

import json
import os
import sqlite3
import time
from contextlib import contextmanager
from dataclasses import fields
from pathlib import Path

from .agents import Session
from .model import Branch, Remote, Repo, Worktree
from .scanner import redact_url

SCHEMA_VERSION = 4
_NESTED = ("branches", "worktrees", "remote_list")
_CHILDREN = (("branches", "branches", Branch), ("worktrees", "worktrees", Worktree),
             ("remotes", "remote_list", Remote))

# The GitHub cache (see github.py) and the clone matching derived from it (link.py).
_GH_TABLES = {
    "gh_owner": "login TEXT PRIMARY KEY, name, kind, account, status, error, synced_at, "
                "attempted_at, repo_count",
    "gh_repo": "id TEXT PRIMARY KEY, key TEXT, owner TEXT, name, url, private, fork, archived, "
               "pushed_at, default_branch, default_oid, branch_count, open_prs, "
               "branches_sig, branches_at",
    "gh_branch": "repo_id TEXT, name, oid, committed_ts, author",
    "gh_pr": "key TEXT, repo, owner TEXT, number, title, draft, author, head_repo, head_ref, "
             "head_oid, base_ref, review, mergeable, checks, created_ts, updated_ts, url, "
             "found_by TEXT, synced_at",
    "gh_alias": "old TEXT PRIMARY KEY, new",
    "gh_link": "git_dir TEXT, branch, remote, key TEXT, remote_branch, state, ahead, behind, sha",
}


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


class IndexUnavailable(RuntimeError):
    """The index cannot be read; only `scan` and `sync` may create or migrate it."""


class Store:
    def __init__(self, path: Path, readonly: bool = False):
        if readonly:
            self._open_readonly(path)
            return
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        if not path.exists():
            os.close(os.open(path, os.O_CREAT | os.O_WRONLY, 0o600))  # private repo facts
        self.db = sqlite3.connect(path, timeout=30)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA foreign_keys = ON")
        self._enable_wal()
        self._migrate()

    def _open_readonly(self, path: Path) -> None:
        """Never creates, migrates or writes (used by the API and MCP servers)."""
        if not path.is_file():
            raise IndexUnavailable("no index yet (run: one-ring scan)")
        try:
            self.db = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True,
                                      timeout=10)
            self.db.row_factory = sqlite3.Row
            self.db.execute("PRAGMA query_only = ON")
            version = self._version()
        except sqlite3.Error as exc:
            raise IndexUnavailable("the index cannot be read (run: one-ring scan)") from exc
        if version != SCHEMA_VERSION:
            self.db.close()
            raise IndexUnavailable("the index has another schema version (run: one-ring scan)")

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
            if self._version() == 3:  # 4 only adds a table: keep the GitHub cache
                self._create_agents()
                self.db.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
            elif self._version() != SCHEMA_VERSION:
                self._create()

    def _create(self) -> None:
        repo_cols = ", ".join(c for c in _columns(Repo) if c != "git_dir")
        for table in (*_GH_TABLES, "branches", "worktrees", "remotes", "repos"):
            self.db.execute(f"DROP TABLE IF EXISTS {table}")
        self.db.execute(f"CREATE TABLE repos (git_dir TEXT PRIMARY KEY, {repo_cols})")
        for table, columns in _GH_TABLES.items():
            self.db.execute(f"CREATE TABLE {table} ({columns})")
        for table, _, cls in _CHILDREN:
            self.db.execute(
                f"CREATE TABLE {table} (repo TEXT NOT NULL REFERENCES repos(git_dir) "
                f"ON DELETE CASCADE, {', '.join(_columns(cls))})")
            self.db.execute(f"CREATE INDEX {table}_repo ON {table}(repo)")
        self._create_agents()
        self.db.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")

    def _create_agents(self) -> None:
        self.db.execute("DROP TABLE IF EXISTS agent_session")
        self.db.execute(f"CREATE TABLE agent_session ({', '.join(_columns(Session))})")

    def _insert(self, table: str, record, cls, extra: dict) -> None:
        row = {c: getattr(record, c) for c in _columns(cls)} | extra
        if "errors" in row:
            row["errors"] = json.dumps(row["errors"])
        marks = ", ".join("?" * len(row))
        self.db.execute(f"INSERT INTO {table} ({', '.join(row)}) VALUES ({marks})",
                        list(row.values()))

    def _scrub(self) -> None:
        """Rewrite stored URLs that an older redaction let through, scanned or not."""
        for table, column in (("repos", "remote_url"), ("remotes", "url")):
            for row in self.db.execute(f"SELECT rowid, {column} FROM {table}").fetchall():
                if (safe := redact_url(row[1])) != row[1]:
                    self.db.execute(f"UPDATE {table} SET {column} = ? WHERE rowid = ?",
                                    (safe, row[0]))

    def save(self, repos: list[Repo], remove: list[str]) -> None:
        with self.db:
            self._scrub()
            for git_dir in [*remove, *(r.git_dir for r in repos)]:
                self.db.execute("DELETE FROM repos WHERE git_dir = ?", (git_dir,))
            for repo in repos:
                self._insert("repos", repo, Repo, {})
                for table, attr, cls in _CHILDREN:
                    for record in getattr(repo, attr):
                        self._insert(table, record, cls, {"repo": repo.git_dir})

    def repos(self) -> list[Repo]:
        with self._transaction():  # one snapshot, even while a scan commits
            return self._repos()

    def _repos(self) -> list[Repo]:
        out = {r["git_dir"]: _load(Repo, r)
               for r in self.db.execute("SELECT * FROM repos ORDER BY path")}
        for table, attr, cls in _CHILDREN:
            for row in self.db.execute(f"SELECT * FROM {table} ORDER BY rowid"):
                getattr(out[row["repo"]], attr).append(_load(cls, row))
        for repo in out.values():  # read-only servers cannot wait for the next scan
            repo.remote_url = redact_url(repo.remote_url)
            for remote in repo.remote_list:
                remote.url = redact_url(remote.url)
        return list(out.values())

    # GitHub cache

    def rows(self, sql: str, args: tuple = ()) -> list[dict]:
        return [dict(r) for r in self.db.execute(sql, args)]

    def replace(self, table: str, where: str, args: tuple, rows: list[dict]) -> None:
        """Swap the rows matching ``where`` for ``rows`` in one transaction."""
        with self.db:
            self.db.execute(f"DELETE FROM {table} WHERE {where}", args)
            for row in rows:
                marks = ", ".join("?" * len(row))
                self.db.execute(
                    f"INSERT OR REPLACE INTO {table} ({', '.join(row)}) VALUES ({marks})",
                    list(row.values()))

    def close(self) -> None:
        self.db.close()
