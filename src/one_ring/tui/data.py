"""What each table shows: rows from the core, filtering and sorting. No widgets."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

from ..cli import _local, _state, age, short, span
from ..core import NoGitHubRemote, OneRing, repo_dict
from ..scanner import clean


@dataclass
class Column:
    key: str
    label: str
    value: Callable[[dict], object]           # what is sorted
    cell: Callable[[dict], object] | None = None  # what is shown; default: value
    desc: bool = False                        # first order is largest / newest first
    low: bool = False                         # hidden on narrow terminals

    def text(self, row: dict) -> str:
        return clean(str((self.cell or self.value)(row)))


@dataclass
class Loaded:
    rows: list[dict]
    note: str = ""                            # freshness and partial failures


@dataclass
class View:
    name: str
    columns: list[Column]
    load: Callable[[OneRing, str], Loaded]    # (ring, git_dir of the scoping repo or "")
    empty: str
    sort: str                                 # default sort column
    limited: bool = False                     # has the latest-N limit
    fields: dict[str, str] = field(default_factory=dict)  # filter name -> row key


def _key(*parts) -> str:
    return "\0".join(str(p) for p in parts)


def _of(key: str, blank: str = "") -> Callable[[dict], object]:
    return lambda r: r[key] or blank


def _ago(key: str) -> Callable[[dict], str]:
    return lambda r: age(r[key])


def _scan_note(repos) -> str:
    if not repos:
        return ""
    note = f"scanned {age(min(r.scanned_at for r in repos))} ago"
    bad = sum(bool(r.errors) for r in repos)
    return note + (f"; {bad} of {len(repos)} repos with errors" if bad else "")


def _github_note(ring: OneRing) -> str:
    owners = ring.owners()
    synced = [o["synced_at"] for o in owners if o["synced_at"]]
    bad = [o["owner"] for o in owners if o["status"] != "ok"]
    note = (f"GitHub synced {age(min(synced))} ago" if synced
            else "GitHub not synced yet (run: one-ring sync)")
    return note + (f"; not ok: {', '.join(bad)}" if bad else "")


def load_activity(ring: OneRing, scope: str) -> Loaded:
    """Every session, newest first; the caller filters, limits and then sorts."""
    rows = ring.activity(limit=0)
    if scope:
        path = ring.repo(scope).path
        rows = [r for r in rows if r["repo_path"] == path]
    for r in rows:
        r["id"] = _key(r["agent"], r["session_id"])
    return Loaded(rows)


def load_repos(ring: OneRing, scope: str) -> Loaded:
    repos = ring.repos()
    prs: dict[str, int] = {}
    for pr in ring.pull_requests():
        for path in pr["clones"]:
            prs[path] = prs.get(path, 0) + 1
    last: dict[str, int] = {}
    for entry in ring.activity(limit=0):
        last[entry["repo_path"]] = max(last.get(entry["repo_path"], 0), entry["end_ts"])
    rows = []
    for repo in repos:
        row = repo_dict(repo)
        row["id"] = repo.git_dir
        row["prs"] = prs.get(repo.path, 0)
        row["agent_ts"] = last.get(repo.path, 0)
        row["flags"] = " ".join(filter(None, [
            repo.kind if repo.kind != "normal" else "", "empty" if repo.empty else "",
            "" if repo.remotes else "no-remote",
            f"stash:{repo.stashes}" if repo.stashes else "", "ERR" if repo.errors else ""]))
        rows.append(row)
    return Loaded(rows, _scan_note(repos))


def load_branches(ring: OneRing, scope: str) -> Loaded:
    rows = ring.branches(repo=scope)
    for r in rows:
        r["id"] = _key(r["repo_path"], r["name"])
        r["state"] = _state(r["github"]) if r["github"] else ""
        r["upstream_state"] = (
            "gone" if r["upstream_gone"] else
            f"+{r['ahead']} -{r['behind']}" if r["upstream"] else "none")
    repos = [ring.repo(scope)] if scope else ring.repos()
    return Loaded(rows, _scan_note(repos))


def load_prs(ring: OneRing, scope: str) -> Loaded:
    try:
        rows = ring.pull_requests(repo=scope)
    except NoGitHubRemote:  # a local-only repo simply has no pull requests
        rows = []
    for r in rows:
        r["id"] = _key(r["repo"], r["number"])
        r["state"] = "draft" if r["draft"] else r["review"].replace("_", " ") or "open"
        r["local"] = _local(r["local_branches"])
    return Loaded(rows, _github_note(ring))


def load_worktrees(ring: OneRing, scope: str) -> Loaded:
    rows = ring.worktrees(repo=scope)
    for r in rows:
        r["id"] = r["path"]
        r["flags"] = " ".join([k for k in ("locked", "prunable", "missing") if r[k]]
                              + (["ERR"] if r["error"] else []))
    return Loaded(rows)


VIEWS: dict[str, View] = {v.name: v for v in (
    View("activity", [
        Column("time", "last", _of("end_ts", 0), _ago("end_ts"), desc=True),
        Column("agent", "agent", _of("agent"),
               lambda r: r["agent"] + (" (sub)" if r["parent"] else "")),
        Column("repo", "repo", _of("repo"),
               lambda r: r["repo"] or f"(unmapped) {short(r['cwd'])}"),
        Column("branch", "branch", _of("branch"),
               lambda r: r["branch"] + (" (inferred)" if r["branch_source"] == "inferred"
                                        else "")),
        Column("session", "session", _of("session_id"),
               lambda r: r["session_id"] + (f" +{r['subagents']}" if r["subagents"] else ""),
               low=True),
        Column("start", "started", _of("start_ts", 0), _ago("start_ts"), desc=True, low=True),
        Column("duration", "took", _of("duration", 0), lambda r: span(r["duration"]),
               desc=True, low=True),
    ], load_activity, "no agent sessions (run: one-ring scan)", "time", limited=True,
        fields={"agent": "agent", "repo": "repo_path", "branch": "branch"}),
    View("repos", [
        Column("name", "repo", _of("name")),
        Column("head", "head", _of("head_branch", "(detached)")),
        Column("dirty", "dirty", _of("dirty", 0), lambda r: r["dirty"] or "", desc=True),
        Column("unpushed", "unpushed", _of("unpushed", 0), lambda r: r["unpushed"] or "",
               desc=True),
        Column("branches", "br", _of("branch_count", 0), desc=True, low=True),
        Column("prs", "PRs", _of("prs", 0), lambda r: r["prs"] or "", desc=True),
        Column("commit", "commit", _of("last_commit_ts", 0), _ago("last_commit_ts"),
               desc=True),
        Column("agent", "agent", _of("agent_ts", 0), _ago("agent_ts"), desc=True, low=True),
        Column("flags", "flags", _of("flags"), low=True),
        Column("path", "path", _of("path"), lambda r: short(r["path"]), low=True),
    ], load_repos, "no repos (run: one-ring scan)", "commit",
        fields={"repo": "path", "branch": "head_branch"}),
    View("branches", [
        Column("repo", "repo", _of("repo")),
        Column("branch", "branch", _of("name")),
        Column("age", "commit", _of("last_commit_ts", 0), _ago("last_commit_ts"), desc=True),
        Column("unpushed", "unpushed", _of("unpushed", 0), lambda r: r["unpushed"] or "",
               desc=True),
        Column("upstream", "upstream +/-", _of("upstream_state"), low=True),
        Column("base", "base +/-", _of("base_ahead", 0),
               lambda r: f"+{r['base_ahead']} -{r['base_behind']}" if r["base"] else "",
               desc=True, low=True),
        Column("merged", "merged", _of("merged", False),
               lambda r: "default" if r["is_default"] else "yes" if r["merged"] else "",
               desc=True),
        Column("github", "github", _of("state"), low=True),
        Column("worktree", "worktree", _of("worktree"), lambda r: short(r["worktree"]),
               low=True),
    ], load_branches, "no branches", "age",
        fields={"repo": "repo_path", "branch": "name", "author": "author"}),
    View("prs", [
        Column("repo", "repo", _of("repo")),
        Column("number", "#", _of("number", 0), desc=True),
        Column("title", "title", _of("title")),
        Column("author", "author", _of("author"), low=True),
        Column("state", "state", _of("state")),
        Column("checks", "checks", _of("checks"), low=True),
        Column("updated", "updated", _of("updated_ts", 0), _ago("updated_ts"), desc=True),
        Column("local", "local", _of("local"), low=True),
    ], load_prs, "no open pull requests in the cache", "updated",
        fields={"repo": "repo", "branch": "head_ref", "author": "author"}),
    View("worktrees", [
        Column("branch", "head", lambda r: r["branch"] or f"(detached {r['head'][:8]})"),
        Column("kind", "kind", lambda r: "main" if r["is_main"] else "linked"),
        Column("dirty", "dirty", _of("dirty", 0), lambda r: r["dirty"] or "", desc=True),
        Column("flags", "flags", _of("flags")),
        Column("path", "path", _of("path"), lambda r: short(r["path"])),
    ], load_worktrees, "no worktrees", "path", fields={"branch": "branch"}),
)}

_FLAGS = ("dirty", "unpushed", "draft", "merged")


def matches(view: View, row: dict, query: str) -> bool:
    """Every term must match: ``agent:x``, ``repo:x``, ``is:dirty`` or plain text."""
    for term in query.lower().split():
        name, sep, value = term.partition(":")
        if sep and name == "is":
            if value not in _FLAGS or not row.get(value):
                return False
        elif sep and name in ("agent", "repo", "branch", "author"):
            key = view.fields.get(name)
            if key is None or value not in str(row.get(key, "")).lower():
                return False
        elif not any(term in column.text(row).lower() for column in view.columns):
            return False
    return True


def order(view: View, rows: list[dict], sort: str, reverse: bool) -> list[dict]:
    """Stable sort by one column; ties keep the order given."""
    column = next(c for c in view.columns if c.key == sort)

    def key(row):
        value = column.value(row)
        return value.lower() if isinstance(value, str) else value

    return sorted(rows, key=key, reverse=column.desc != reverse)


def select(view: View, rows: list[dict], query: str, limit: int, sort: str,
           reverse: bool) -> tuple[list[dict], int]:
    """(rows to show, number matching). The limit takes the newest, then sorts those."""
    found = [r for r in rows if matches(view, r, query)]
    total = len(found)
    if view.limited and limit > 0:
        found = found[:limit]  # rows arrive newest first
    return order(view, found, sort, reverse), total


def details(row: dict) -> list[tuple[str, str]]:
    """The fields of one row, safe to print."""
    skip = {"id", "github", "local_branches", "branches", "worktrees", "remote_list"}
    out = []
    for key, value in row.items():
        if key in skip or value in ("", None, []):
            continue
        if key.endswith(("_ts", "_at")):
            value = f"{age(value)} ago" if value else "-"
        elif isinstance(value, list):
            value = ", ".join(str(v) for v in value)
        out.append((key, clean(str(value))))
    return out


