"""Index agent sessions, map them to repos and branches, and query the queue."""

from __future__ import annotations

import hashlib
import os
import re
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path
from typing import Callable

from . import agents, git
from .agents import Session
from .git import GitError
from .model import Repo
from .scanner import clean, common_dir, ident
from .store import Store

SORTS = ("time", "start", "duration", "agent", "repo", "branch", "session")
MAX_REFLOG = 2 * 1024 * 1024
_REFLOG = re.compile(r"\S+ \S+ .*> (\d+) [+-]\d{4}\t(.*)")
_CHECKOUT = re.compile(r"checkout: moving from (\S+) to (\S+)")
_SHA = re.compile(r"[0-9a-f]{40}([0-9a-f]{24})?")
_AGENT_WORKTREES = ("/.claude/worktrees/", "/.worktrees/")
_COLUMNS = [f.name for f in fields(Session)]


@dataclass
class AgentResult:
    agents: list[dict] = field(default_factory=list)
    sessions: int = 0
    errors: list[dict[str, str]] = field(default_factory=list)


class Mapper:
    """Which repo and worktree a directory belongs to."""

    def __init__(self, repos: list[Repo]):
        self.repos = {r.git_dir: r for r in repos}
        self.known: dict[str, Repo] = {}  # every indexed worktree path -> its repo
        for repo in repos:
            for path in [repo.path, *(w.path for w in repo.worktrees)]:
                self.known.setdefault(path, repo)
        self.cache: dict[str, tuple] = {}

    def locate(self, cwd: str) -> tuple[str, str, str, str, str]:
        """(repo name, repo path, worktree, git_dir, mapping); all '' when unmapped."""
        if cwd not in self.cache:
            self.cache[cwd] = self._locate(cwd)
        return self.cache[cwd]

    def _found(self, repo: Repo, worktree: str, how: str):
        return repo.name, repo.path, worktree, repo.git_dir, how

    def _locate(self, cwd: str):
        none = ("", "", "", "", "")
        if not cwd.startswith("/"):
            return none
        path = Path(os.path.normpath(cwd))
        try:
            if path.is_dir():
                return self._on_disk(path) or none
        except OSError:
            pass
        # Gone: trust only what the index saw, or an agent worktree inside a repo.
        for parent in (path, *path.parents):
            if repo := self.known.get(str(parent)):
                inside = any(mark in f"{path}/" for mark in _AGENT_WORKTREES)
                linked = str(parent) != repo.path
                if parent == path or linked or inside:
                    return self._found(repo, "", "index")
                return none
        return none

    def _on_disk(self, path: Path):
        for folder in (path, *path.parents):
            entry = folder / ".git"
            try:
                if not os.path.lexists(entry):
                    continue
                git_dir = common_dir(entry)
            except (GitError, OSError):
                return None
            if repo := self.repos.get(ident(git_dir)):
                return self._found(repo, str(folder), "git")
            root = git_dir.parent if git_dir.name in (".git", ".bare") else folder
            return clean(root.name), clean(str(root)), str(folder), ident(git_dir), "git"
        if repo := self.known.get(str(path)):  # a bare repo
            return self._found(repo, "", "index")
        return None


def _git_dir(worktree: Path) -> Path | None:
    entry = worktree / ".git"
    if entry.is_dir():
        return entry
    if entry.is_file():
        line = entry.read_bytes()[:4096].decode("utf-8", "surrogateescape").strip()
        if line.startswith("gitdir:"):
            return (worktree / line[7:].strip()).resolve()
    return None


def reflog(worktree: str) -> tuple[list[tuple[int, str]], str]:
    """([(time, message)] oldest first, current branch) of a worktree's HEAD."""
    try:
        git_dir = _git_dir(Path(worktree))
        if git_dir is None:
            return [], ""
        log, head = git_dir / "logs" / "HEAD", git_dir / "HEAD"
        if not (log.is_file() and head.is_file()):
            return [], ""
        with log.open("rb") as handle:
            size = os.fstat(handle.fileno()).st_size
            handle.seek(max(0, size - MAX_REFLOG))
            lines = handle.read(MAX_REFLOG).decode("utf-8", "replace").split("\n")
        ref = head.read_bytes()[:4096].decode("utf-8", "replace").strip()
    except OSError:
        return [], ""
    entries = [(int(m[1]), m[2]) for line in lines[1 if size > MAX_REFLOG else 0:]
               if (m := _REFLOG.fullmatch(line))]
    return entries, ref.removeprefix("ref: refs/heads/") if ref.startswith("ref: ") else ""


def _not_a_branch(worktree: str) -> Callable[[str], bool]:
    """Whether a checkout target is a tag or a remote ref rather than a local branch."""
    try:
        git_dir = _git_dir(Path(worktree))
        common = git_dir / "commondir" if git_dir else None
        if common and common.is_file():
            git_dir = (git_dir / common.read_text(errors="replace").strip()).resolve()
        packed = git_dir / "packed-refs" if git_dir else None
        refs = set()
        if packed and packed.is_file():
            with packed.open("rb") as handle:
                text = handle.read(MAX_REFLOG).decode("utf-8", "replace")
            refs = {line.partition(" ")[2] for line in text.split("\n")}
        config = (git_dir / "config").read_bytes()[:MAX_REFLOG].decode("utf-8", "replace")
    except (OSError, AttributeError):
        return lambda _name: False
    remotes = set(re.findall(r'^\[remote "(.+)"\]', config, re.M))

    def exists(ref: str) -> bool:
        try:
            return ref in refs or (git_dir / ref).is_file()
        except (OSError, ValueError):
            return False

    def check(name: str) -> bool:
        if exists(f"refs/heads/{name}"):
            return False
        return (exists(f"refs/tags/{name}") or exists(f"refs/remotes/{name}")
                or name.startswith(("refs/", "remotes/"))
                or name.partition("/")[0] in remotes and "/" in name)

    return check


def branch_at(entries: list[tuple[int, str]], current: str, ts: int,
              not_a_branch: Callable[[str], bool] = lambda _name: False) -> str:
    """The branch checked out at ``ts``; '' when the reflog cannot tell."""
    if not entries or entries[0][0] > ts:
        return ""  # the log does not reach back that far
    switches = [(t, m) for t, message in entries if (m := _CHECKOUT.match(message))]
    before = [m for t, m in switches if t <= ts]
    after = [m for t, m in switches if t > ts]
    name = before[-1][2] if before else after[0][1] if after else current
    # Revision syntax (HEAD~1, main^, @{-1}) is never a branch name.
    if (name == "HEAD" or _SHA.fullmatch(name) or any(c in name for c in "~^:{")
            or name and not_a_branch(name)):
        return ""
    return clean(name)[:255]


def map_sessions(sessions: list[Session], repos: list[Repo], extra_dirs: list[str],
                 home: str) -> None:
    mapper = Mapper(repos)
    candidates = {home, "/", "/tmp", *mapper.known, *extra_dirs,
                  *(s.cwd for s in sessions if s.cwd)}
    hashed: dict[str, str] = {}
    for kind in {s.cwd_hash.partition(":")[0] for s in sessions if s.cwd_hash and not s.cwd}:
        if kind in ("md5", "sha256"):
            for path in candidates:
                digest = hashlib.new(kind, path.encode("utf-8", "replace"),
                                     usedforsecurity=False).hexdigest()
                hashed[f"{kind}:{digest}"] = path
    logs: dict[str, tuple] = {}
    for s in sessions:
        cwd = s.cwd or hashed.get(s.cwd_hash, "")
        s.cwd = cwd
        recorded = s.branch
        place = mapper.locate(cwd)
        if not place[4] and s.alt_cwd and mapper.locate(s.alt_cwd)[4]:
            place, recorded = mapper.locate(s.alt_cwd), s.alt_branch
        s.repo, s.repo_path, s.worktree, s.git_dir, s.mapping = place
        if recorded == "HEAD":
            recorded = ""  # what agents write for a detached or unborn HEAD
        s.branch_name, s.branch_source = recorded, "recorded" if recorded else ""
        if not recorded and s.worktree and s.end_ts:
            if s.worktree not in logs:
                logs[s.worktree] = (*reflog(s.worktree), _not_a_branch(s.worktree))
            entries, current, check = logs[s.worktree]
            if name := branch_at(entries, current, s.end_ts, check):
                s.branch_name, s.branch_source = name, "inferred"


def stored(store: Store) -> list[Session]:
    return [Session(**{c: row[c] for c in _COLUMNS})
            for row in store.rows("SELECT * FROM agent_session")]


def index(store: Store, readers: dict, home: Path, repos: list[Repo]) -> AgentResult:
    """Re-read what changed and replace the cached sessions."""
    result = AgentResult()
    old = stored(store)
    everything: list[Session] = []
    for name, read in readers.items():
        mine = [s for s in old if s.agent == name]
        try:
            found = read({s.link: s for s in mine})
        except Exception as exc:  # one broken store must not stop the others
            result.errors.append({"agent": name, "path": "", "error": clean(str(exc))[:200]})
            everything += mine
            continue
        unique: dict[str, Session] = {}
        # A store that could not be read keeps its last records.
        bad = {path for path, _ in found.failed}
        kept = {s.session_id: s for s in mine if s.link in bad}
        for s in [*kept.values(), *found.sessions]:
            # A partial re-read from elsewhere must not replace what was kept.
            if not s.session_id or (s.session_id in kept and s.link not in bad):
                continue
            prior = unique.get(s.session_id)
            if prior is None or s.end_ts >= prior.end_ts:
                unique[s.session_id] = s
        everything += unique.values()
        result.errors += [{"agent": name, "path": p, "error": e} for p, e in found.failed]
    map_sessions(everything, repos, agents.gemini_projects(home), str(home))
    rows = [{c: getattr(s, c) for c in _COLUMNS} for s in everything]
    store.replace("agent_session", "1", (), rows)
    result.sessions = len(rows)
    result.agents = summarize(rows, [n for n in readers])
    return result


def summarize(rows: list[dict], names) -> list[dict]:
    out = []
    for name in names:
        mine = [r for r in rows if r["agent"] == name]
        top = [r for r in mine if not r["parent"]]
        out.append({
            "agent": name, "sessions": len(top), "subagents": len(mine) - len(top),
            "mapped": sum(bool(r["mapping"]) for r in top),
            "unmapped": sum(not r["mapping"] for r in top),
            "branch_recorded": sum(r["branch_source"] == "recorded" for r in top),
            "branch_inferred": sum(r["branch_source"] == "inferred" for r in top),
            "latest_ts": max((r["end_ts"] for r in mine), default=0)})
    return out


def _entry(row: dict, end_ts: int, subagents: int) -> dict:
    return {
        "agent": row["agent"], "session_id": row["session_id"], "parent": row["parent"],
        "repo": row["repo"], "repo_path": row["repo_path"], "cwd": row["cwd"],
        "branch": row["branch_name"], "branch_source": row["branch_source"],
        "start_ts": row["start_ts"], "end_ts": end_ts,
        "duration": max(0, end_ts - row["start_ts"]) if row["start_ts"] else 0,
        "subagents": subagents, "mapping": row["mapping"], "link": row["link"],
        "resume": agents.resume_command(row["agent"], row["session_id"], row["parent"],
                                        row["home"]),
    }


def queue(rows: list[dict], *, limit: int = 25, sort: str = "time", reverse: bool = False,
          agent: str = "", repo: str = "", branch: str = "", unmapped: bool = False,
          subagents: bool = False, repo_path: str = "", only_agents: tuple[str, ...] = (),
          since: int = 0, until: int = 0) -> list[dict]:
    """The newest ``limit`` sessions by last activity (0 = all), then sorted by ``sort``.

    Subagents are folded into their parent unless asked for: the parent counts them
    and is at least as recent as they are.
    """
    if sort not in SORTS:
        raise ValueError(f"sort must be one of {SORTS}")
    parents = {(r["agent"], r["session_id"]): r["parent"] for r in rows}
    below: dict[tuple[str, str], list[int]] = {}  # end times of all descendants
    nested: set[tuple[str, str]] = set()  # shown only as part of an ancestor
    for row in rows:
        agent_name, node = row["agent"], row["session_id"]
        seen, above = {node}, []
        while (up := parents.get((agent_name, node))) and (agent_name, up) in parents:
            if up in seen:  # a cycle has no root: list its members
                above = []
                break
            seen.add(up)
            above.append((agent_name, up))
            node = up
        if above:
            nested.add((agent_name, row["session_id"]))
        for ancestor in above:
            below.setdefault(ancestor, []).append(row["end_ts"])
    out = []
    for row in rows:
        key_ = (row["agent"], row["session_id"])
        if key_ in nested and not subagents:
            continue
        under = below.get(key_, [])
        end = row["end_ts"] if subagents else max([row["end_ts"], *under])
        entry = _entry(row, end, len(under))
        if ((agent and entry["agent"] != agent)
                or (repo and repo.lower() not in (entry["repo_path"] or entry["cwd"]).lower())
                or (branch and branch.lower() not in entry["branch"].lower())
                or (unmapped and entry["mapping"])
                or (repo_path and entry["repo_path"] != repo_path)
                or (only_agents and entry["agent"] not in only_agents)
                or (since and end < since) or (until and end > until)):
            continue
        out.append(entry)
    out.sort(key=lambda e: (-e["end_ts"], e["agent"], e["session_id"]))
    if limit > 0:
        out = out[:limit]
    keys = {"time": "end_ts", "start": "start_ts", "duration": "duration",
            "session": "session_id"}
    key = keys.get(sort, sort)
    newest_first = key in ("end_ts", "start_ts", "duration")
    # Stable: ties keep newest first.
    out.sort(key=lambda e: e[key] if newest_first else str(e[key]).lower(),
             reverse=newest_first != reverse)
    return out
