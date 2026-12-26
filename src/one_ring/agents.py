"""Read AI coding agents' session stores.

Every store is untrusted input and is only ever opened for reading. Readers keep
nothing but identity facts: session id, parent id, working directory, branch and
times. Titles, prompts, messages and credentials are never selected or returned.
"""

from __future__ import annotations

import json
import os
import re
import shlex
import sqlite3
import stat
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Callable, Iterator
from urllib.parse import unquote, urlsplit

from .scanner import clean

CHUNK = 256 * 1024
MAX_TAIL = 8 * 1024 * 1024
MAX_LINE = 4 * 1024 * 1024
MAX_JSON = 64 * 1024 * 1024
_ID = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.:-]{0,127}")


@dataclass
class Session:
    agent: str
    session_id: str
    parent: str = ""             # set for subagent sessions
    home: str = ""               # the agent's data directory
    cwd: str = ""
    branch: str = ""             # as recorded by the agent
    alt_cwd: str = ""            # where it started, if it moved
    alt_branch: str = ""
    cwd_hash: str = ""           # "md5:…" / "sha256:…" when only a hash is stored
    start_ts: int = 0
    end_ts: int = 0
    link: str = ""               # the file or database holding the session
    sig: str = ""                # of ``link``, to skip unchanged files
    # filled by activity.map_sessions
    repo: str = ""
    repo_path: str = ""
    worktree: str = ""
    git_dir: str = ""
    mapping: str = ""            # git | index | "" (unmapped)
    branch_name: str = ""
    branch_source: str = ""      # recorded | inferred | ""


@dataclass
class Found:
    sessions: list[Session] = field(default_factory=list)
    failed: list[tuple[str, str]] = field(default_factory=list)  # (path, why)


Known = dict[str, Session]  # link -> the row stored for it last time


# helpers

def text(value, limit: int = 4096) -> str:
    return clean(value)[:limit] if isinstance(value, str) else ""


def ident_text(value) -> str:
    return text(value, 128)


def when(value) -> int:
    """Seconds since the epoch from ISO-8601, seconds, or milliseconds."""
    try:
        if isinstance(value, (int, float)):
            number = value / 1000 if value > 1e11 else value
        elif isinstance(value, str):
            trimmed = re.sub(r"(\.\d{6})\d+", r"\1", value.replace("Z", "+00:00"))
            number = datetime.fromisoformat(trimmed).timestamp()
        else:
            return 0
        return int(number) if 0 < number < 1e11 else 0
    except (ValueError, OverflowError, OSError):
        return 0


def signature(*paths: Path) -> str:
    parts = []
    for path in paths:
        try:
            st = path.stat()
            parts.append(f"{st.st_mtime_ns}:{st.st_size}")
        except OSError:
            parts.append("-")
    return "|".join(parts)


def _open(path: Path):
    """Open a regular file for reading; a FIFO or device would hang or never end."""
    fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
    if not stat.S_ISREG(os.fstat(fd).st_mode):
        os.close(fd)
        raise OSError("not a regular file")
    return os.fdopen(fd, "rb")


def _object(line: bytes | str) -> dict:
    try:
        value = json.loads(line)
    except (ValueError, RecursionError):
        return {}
    return value if isinstance(value, dict) else {}


def load_json(path: Path) -> dict:
    with _open(path) as handle:
        data = handle.read(MAX_JSON + 1)
    if len(data) > MAX_JSON:
        raise OSError("file too large")
    value = _object(data)
    if not value:
        raise ValueError("not a JSON object")
    return value


def head_objects(path: Path, size: int = CHUNK) -> Iterator[dict]:
    with _open(path) as handle:
        read = 0
        while read < size:
            line = handle.readline(MAX_LINE)
            if not line:
                return
            read += len(line)
            yield _object(line)


def tail_objects(path: Path, size: int) -> tuple[list[dict], bool]:
    """(objects of the last ``size`` bytes, newest first; whether that was everything)."""
    with _open(path) as handle:
        total = os.fstat(handle.fileno()).st_size
        handle.seek(max(0, total - size))
        lines = handle.read(size).split(b"\n")
    if total > size:
        lines = lines[1:]  # probably cut in half
    return [_object(x) for x in reversed(lines) if x.strip()], total <= size


def mtime(path: Path) -> int:
    try:
        return int(path.stat().st_mtime)
    except OSError:
        return 0


def sqlite_rows(path: Path, queries: list[tuple[str, tuple]]) -> list[list[sqlite3.Row] | None]:
    """Run SELECTs read-only; None for a query whose table does not exist.

    With an empty or absent write-ahead log the file is opened ``immutable``, so
    nothing at all is created or locked beside it.
    """
    wal = path.with_name(path.name + "-wal")
    quiet = not wal.exists() or wal.stat().st_size == 0
    uri = path.resolve().as_uri() + ("?mode=ro&immutable=1" if quiet else "?mode=ro")
    db = sqlite3.connect(uri, uri=True, timeout=5)
    try:
        db.row_factory = sqlite3.Row
        db.text_factory = lambda b: b.decode("utf-8", "replace")
        db.execute("PRAGMA query_only = ON")
        db.execute("PRAGMA trusted_schema = OFF")
        tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        return [db.execute(sql).fetchall() if set(need) <= tables else None
                for sql, need in queries]
    finally:
        db.close()


def _each(paths, found: Found, known: Known, read: Callable[[Path], Session | None],
          sig_of: Callable[[Path], str] = signature) -> None:
    """Read one session per file, reusing the stored row when the file is unchanged."""
    for path in paths:
        try:
            sig = sig_of(path)
            prior = known.get(clean(str(path)))
            if prior and prior.sig == sig:
                found.sessions.append(prior)
                continue
            if session := read(path):
                session.link, session.sig = clean(str(path)), sig
                found.sessions.append(session)
        except (OSError, ValueError, sqlite3.Error) as exc:
            found.failed.append((clean(str(path)), text(str(exc), 200)))


# Claude Code, and Qwen Code which writes the same shape

def _transcript(path: Path, agent: str, home: str) -> Session | None:
    start, first_cwd, first_branch = 0, "", ""
    for item in head_objects(path):
        start = start or when(item.get("timestamp"))
        if item.get("cwd"):
            first_cwd, first_branch = text(item["cwd"]), text(item.get("gitBranch"), 255)
            break
    end, cwd, branch, size = 0, "", "", CHUNK
    while True:
        items, complete = tail_objects(path, size)
        for item in items:
            end = end or when(item.get("timestamp"))
            if not cwd and item.get("cwd"):
                cwd, branch = text(item["cwd"]), text(item.get("gitBranch"), 255)
            if end and cwd:
                break
        if (end and cwd) or complete or size >= MAX_TAIL:
            break
        size *= 4
    cwd = cwd or first_cwd
    if not (start or end or cwd):
        return None  # bookkeeping only; no session activity
    return Session(
        agent, ident_text(path.stem), home=home, cwd=cwd, branch=branch or first_branch,
        alt_cwd=first_cwd if first_cwd != cwd else "",
        alt_branch=first_branch if first_cwd != cwd else "",
        start_ts=start or mtime(path), end_ts=end or mtime(path))


def claude_homes(home: Path, extra: tuple[str, ...]) -> list[Path]:
    """~/.claude, every ~/.claude-<profile> with transcripts, and configured extras."""
    candidates = [home / ".claude", *sorted(home.glob(".claude-*")),
                  *(Path(p).expanduser() for p in extra)]
    return list(dict.fromkeys(p for p in candidates if (p / "projects").is_dir()))


def claude(home: Path, known: Known, extra: tuple[str, ...] = ()) -> Found:
    found = Found()
    for base in claude_homes(home, extra):
        where = clean(str(base))
        projects = base / "projects"
        _each(projects.glob("*/*.jsonl"), found, known,
              lambda p: _transcript(p, "claude", where))

        def subagent(path: Path) -> Session | None:
            session = _transcript(path, "claude", where)
            if session:
                # projects/<p>/<parent>/subagents/[...]/agent-x.jsonl; short ids repeat
                session.parent = ident_text(path.relative_to(projects).parts[1])
                session.session_id = ident_text(f"{session.parent}:{path.stem}")
            return session

        _each(projects.glob("*/*/subagents/**/*.jsonl"), found, known, subagent)
    return found


def qwen(home: Path, known: Known) -> Found:
    found = Found()
    base = home / ".qwen"
    _each(base.glob("projects/*/chats/*.jsonl"), found, known,
          lambda p: _transcript(p, "qwen", clean(str(base))))
    return found


# Codex

def codex(home: Path, known: Known) -> Found:
    found = Found()
    base = home / ".codex"
    where = clean(str(base))
    seen: set[str] = set()
    for db in sorted(base.glob("state_*.sqlite"),
                     key=lambda p: int(re.sub(r"\D", "", p.stem) or 0), reverse=True)[:1]:
        try:
            threads, edges = sqlite_rows(db, [
                ("SELECT id, substr(cwd, 1, 4096) cwd, git_branch, created_at_ms, "
                 "updated_at_ms, created_at, updated_at, thread_source, "
                 "substr(source, 1, 12) source FROM threads", ("threads",)),
                ("SELECT parent_thread_id, child_thread_id FROM thread_spawn_edges",
                 ("thread_spawn_edges",))])
        except (sqlite3.Error, OSError) as exc:
            found.failed.append((clean(str(db)), text(str(exc), 200)))
            continue
        parents = {r[1]: ident_text(r[0]) for r in edges or []}
        for row in threads or []:
            sid = ident_text(row["id"])
            seen.add(sid)
            child = (row["thread_source"] in ("subagent", "guardian_review")
                     or str(row["source"]).startswith('{"subagent'))
            found.sessions.append(Session(
                "codex", sid, parent=parents.get(row["id"], "") or ("?" if child else ""),
                home=where, cwd=text(row["cwd"]), branch=text(row["git_branch"], 255),
                start_ts=when(row["created_at_ms"] or row["created_at"]),
                end_ts=when(row["updated_at_ms"] or row["updated_at"]), link=clean(str(db))))

    def rollout(path: Path) -> Session | None:  # sessions the database does not list
        meta = next(head_objects(path, 1), {})
        payload = meta.get("payload") if meta.get("type") == "session_meta" else None
        if not isinstance(payload, dict):
            return None
        git = payload.get("git") if isinstance(payload.get("git"), dict) else {}
        source = payload.get("source") if isinstance(payload.get("source"), dict) else {}
        spawn = source.get("subagent")
        spawn = spawn.get("thread_spawn") if isinstance(spawn, dict) else None
        parent = ident_text(spawn.get("parent_thread_id")) if isinstance(spawn, dict) else ""
        child = "subagent" in source or payload.get("thread_source") in (
            "subagent", "guardian_review")
        start = when(payload.get("timestamp") or meta.get("timestamp"))
        return Session(
            "codex", ident_text(payload.get("id") or payload.get("session_id")),
            parent=parent or ("?" if child else ""), home=where,
            cwd=text(payload.get("cwd")), branch=text(git.get("branch"), 255),
            start_ts=start, end_ts=max(start, mtime(path)))

    rollouts = [p for p in base.glob("sessions/*/*/*/rollout-*.jsonl")
                if not any(p.stem.endswith(sid) for sid in seen if sid)]
    _each(rollouts, found, known, rollout)
    return found


# Antigravity (agy CLI and IDE)

def _workspace(value) -> str:
    try:
        for uri in json.loads(value or "[]"):
            parts = urlsplit(uri)
            if parts.scheme == "file":
                return text(unquote(parts.path))
    except (ValueError, TypeError, AttributeError, RecursionError):
        pass
    return ""


def antigravity(home: Path, known: Known) -> Found:
    found = Found()
    taken: set[str] = set()
    started = {s.session_id: s.start_ts for s in known.values() if s.sig == "started"}
    for name in ("antigravity-cli", "antigravity"):  # the CLI's copy wins
        base = home / ".gemini" / name
        db = base / "conversation_summaries.db"
        if not db.is_file():
            continue
        try:
            (rows,) = sqlite_rows(db, [(
                "SELECT conversation_id, last_modified_time, parent_conversation_id, "
                "substr(workspace_uris, 1, 8192) uris FROM conversation_summaries",
                ("conversation_summaries",))])
        except (sqlite3.Error, OSError) as exc:
            found.failed.append((clean(str(db)), text(str(exc), 200)))
            continue
        for row in rows or []:
            sid = ident_text(row["conversation_id"])
            if not sid or sid in taken:
                continue
            taken.add(sid)
            end = when(row["last_modified_time"])
            session = Session(
                "agy", sid, parent=ident_text(row["parent_conversation_id"]),
                home=clean(str(base)), cwd=_workspace(row["uris"]), start_ts=end, end_ts=end,
                link=clean(str(db)))
            start = started.get(sid)
            if not start and _ID.fullmatch(sid) and ".." not in sid:
                log = base / "brain" / sid / ".system_generated/logs/transcript.jsonl"
                try:
                    start = when(next(head_objects(log, 1), {}).get("created_at"))
                except OSError:
                    start = 0
            if start:
                session.start_ts, session.sig = start, "started"
                session.end_ts = max(end, start)
            found.sessions.append(session)
    return found


# Cursor agent CLI

def _cursor_meta(db: Path) -> dict:
    (rows,) = sqlite_rows(db, [("SELECT substr(value, 1, 65536) FROM meta WHERE key = '0'",
                                ("meta",))])
    if not rows:
        return {}
    value = rows[0][0]
    try:
        return _object(bytes.fromhex(value) if isinstance(value, str) else value)
    except (ValueError, TypeError):
        return {}


def cursor(home: Path, known: Known) -> Found:
    found = Found()
    base = home / ".cursor"
    where = clean(str(base))

    def chat(folder: Path) -> Session | None:
        meta_file, store = folder / "meta.json", folder / "store.db"
        meta = load_json(meta_file) if meta_file.is_file() else {}
        if meta.get("hasConversation") is False:
            return None
        inner = _cursor_meta(store) if store.is_file() else {}
        if not (meta or inner):
            return None
        sub = inner.get("subagentInfo") if isinstance(inner.get("subagentInfo"), dict) else {}
        start = when(meta.get("createdAtMs") or inner.get("createdAt"))
        wal = folder / "store.db-wal"
        end = when(meta.get("updatedAtMs")) or max(mtime(store), mtime(wal), start)
        cwd = text(meta.get("cwd"))
        return Session(
            "cursor", ident_text(folder.name), parent=ident_text(sub.get("parentAgentId")),
            home=where, cwd=cwd, cwd_hash="" if cwd else f"md5:{text(folder.parent.name, 32)}",
            start_ts=start or end, end_ts=end)

    _each((p for p in base.glob("chats/*/*") if p.is_dir()), found, known, chat,
          lambda p: signature(p / "meta.json", p / "store.db", p / "store.db-wal"))
    return found


# Grok Build

def grok(home: Path, known: Known) -> Found:
    found = Found()
    base = home / ".grok"

    def summary(path: Path) -> Session:
        data = load_json(path)
        info = data.get("info") if isinstance(data.get("info"), dict) else {}
        start = when(data.get("created_at"))
        return Session(
            "grok", ident_text(info.get("id") or path.parent.name), home=clean(str(base)),
            cwd=text(info.get("cwd")) or text(unquote(path.parent.parent.name)),
            branch=text(data.get("head_branch"), 255), start_ts=start,
            end_ts=when(data.get("last_active_at") or data.get("updated_at")) or start)

    _each(base.glob("sessions/*/*/summary.json"), found, known, summary)
    return found


# opencode

def opencode(data_home: Path, known: Known) -> Found:
    found = Found()
    base = data_home / "opencode"
    db = base / "opencode.db"
    if not db.is_file():
        return found
    columns = "id, parent_id, substr(directory, 1, 4096) directory, time_created, time_updated"
    try:
        tables = sqlite_rows(db, [(f"SELECT {columns} FROM {t}", (t,))
                                  for t in ("session", "session_v2")])
    except (sqlite3.Error, OSError) as exc:
        found.failed.append((clean(str(db)), text(str(exc), 200)))
        return found
    best: dict[str, Session] = {}
    for row in (r for rows in tables for r in rows or []):
        sid = ident_text(row["id"])
        session = Session(
            "opencode", sid, parent=ident_text(row["parent_id"]), home=clean(str(base)),
            cwd=text(row["directory"]), start_ts=when(row["time_created"]),
            end_ts=when(row["time_updated"]), link=clean(str(db)))
        if sid not in best or session.end_ts > best[sid].end_ts:
            best[sid] = session
    found.sessions = list(best.values())
    return found


# pi

def pi(home: Path, known: Known) -> Found:
    found = Found()
    base = home / ".pi" / "agent"

    def transcript(path: Path) -> Session | None:
        head = next(head_objects(path, 1), {})
        if head.get("type") != "session":
            return None
        start = when(head.get("timestamp"))
        items, _ = tail_objects(path, CHUNK)
        end = next((t for t in (when(i.get("timestamp")) for i in items) if t), 0)
        return Session("pi", ident_text(head.get("id")), home=clean(str(base)),
                       cwd=text(head.get("cwd")), start_ts=start, end_ts=end or mtime(path))

    _each(base.glob("sessions/**/*.jsonl"), found, known, transcript)
    return found


# Gemini CLI

def gemini(home: Path, known: Known) -> Found:
    found = Found()
    base = home / ".gemini"

    def chat(path: Path) -> Session:
        data = load_json(path)
        project = path.parent.parent
        cwd = ""
        if (marker := project / ".project_root").is_file():
            with _open(marker) as handle:
                cwd = text(handle.read(4096).decode("utf-8", "replace").strip())
        start = when(data.get("startTime"))
        return Session(
            "gemini", ident_text(data.get("sessionId") or path.stem), home=clean(str(base)),
            cwd=cwd, cwd_hash="" if cwd else f"sha256:{text(data.get('projectHash'), 64)}",
            start_ts=start, end_ts=when(data.get("lastUpdated")) or start)

    _each(base.glob("tmp/*/chats/session-*.json"), found, known, chat)
    return found


def gemini_projects(home: Path) -> list[str]:
    """Directories Gemini knows about, to resolve its project hashes."""
    try:
        projects = load_json(home / ".gemini" / "projects.json").get("projects")
    except (OSError, ValueError):
        return []
    return [text(p) for p in projects] if isinstance(projects, dict) else []


def readers(home: Path, data_home: Path,
            claude_dirs: tuple[str, ...] = ()) -> dict[str, Callable[[Known], Found]]:
    return {
        "claude": lambda k: claude(home, k, claude_dirs),
        "codex": lambda k: codex(home, k),
        "agy": lambda k: antigravity(home, k),
        "cursor": lambda k: cursor(home, k),
        "grok": lambda k: grok(home, k),
        "opencode": lambda k: opencode(data_home, k),
        "pi": lambda k: pi(home, k),
        "gemini": lambda k: gemini(home, k),
        "qwen": lambda k: qwen(home, k),
    }


AGENTS = ("claude", "codex", "agy", "cursor", "grok", "opencode", "pi", "gemini", "qwen")

_RESUME = {
    "claude": "claude --resume {}", "codex": "codex resume {}", "agy": "agy --conversation {}",
    "cursor": "cursor-agent --resume={}", "grok": "grok --resume {}",
    "opencode": "opencode --session {}", "pi": "pi --session {}",
}


def resume_command(agent: str, session_id: str, parent: str, home: str) -> str:
    """A command that reopens the session; '' if unknown or the id is not plain."""
    if parent or agent not in _RESUME or not _ID.fullmatch(session_id):
        return ""
    command = _RESUME[agent].format(session_id)
    if agent == "claude" and home and Path(home) != Path.home() / ".claude":
        path = Path(home)
        if "?" in home or not path.is_absolute():
            return ""  # the stored name is not the real one
        if path.parent == Path.home() and re.fullmatch(r"\.?[\w.-]+", path.name):
            where = f"~/{path.name}"
        else:
            where = shlex.quote(home)
        command = f"CLAUDE_CONFIG_DIR={where} {command}"
    return command
