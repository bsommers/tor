"""The one core layer. CLI today; API, MCP, web and TUI later. All return plain data."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from pathlib import Path

from . import activity as activity_mod
from . import agents as agents_mod
from . import config as config_mod
from . import integrations
from .discover import discover
from .gh import Gh
from .github import Syncer, SyncResult
from .link import clone_remotes, relink
from .model import Repo
from .remote_query import GitHubView
from .scanner import clean, common_dir, ident, scan_repo
from .store import Store

REPO_SORTS = ("name", "activity", "unpushed", "dirty")


@dataclass
class ScanResult:
    roots: list[str]
    repos: int = 0
    branches: int = 0
    worktrees: int = 0
    removed: int = 0
    errors: list[dict[str, str]] = field(default_factory=list)


class LookupFailed(LookupError):
    pass


class NoGitHubRemote(LookupFailed):
    pass


def repo_dict(repo: Repo, detail: bool = False) -> dict:
    data = asdict(repo)
    data["branch_count"] = len(repo.branches)
    data["worktree_count"] = len(repo.worktrees)
    if detail:
        for item, wt in zip(data["worktrees"], repo.worktrees):
            item["dirty"] = wt.dirty
    else:
        del data["branches"], data["worktrees"], data["remote_list"]
    return data


def _within(path: str, root: str | Path) -> bool:
    return Path(path).is_relative_to(root)


class OneRing:
    def __init__(self, config: config_mod.Config | None = None, db: Path | None = None,
                 gh: Gh | None = None, readonly: bool = False):
        self.gh = gh
        self.readonly = readonly
        self.config = config or config_mod.load()
        self.db_path = db or config_mod.db_path()

    def _with_store(self, fn):
        store = Store(self.db_path, readonly=self.readonly)
        try:
            return fn(store)
        finally:
            store.close()

    def _all(self) -> list[Repo]:
        return self._with_store(lambda s: s.repos())

    # scanning

    def scan(self, paths: list[Path] | None = None, enrich: bool | None = None) -> ScanResult:
        cfg = self.config
        wanted = [Path(p).expanduser().resolve() for p in (paths or cfg.roots())]
        errors: list[dict[str, str]] = []
        roots: list[Path] = []
        for root in sorted(set(wanted)):
            if not root.is_dir():
                errors.append({"path": clean(str(root)), "error": "not a directory"})
            elif not any(root.is_relative_to(r) for r in roots):
                roots.append(root)

        # git dir -> (main worktree seen or None, source root)
        targets: dict[Path, tuple[Path | None, str]] = {}
        unidentified: list[Path] = []  # entries git could not resolve to a repo
        for root in roots:
            found, walk_errors = discover(root, cfg.ignore, cfg.include_hidden, cfg.max_depth)
            errors += [{"path": clean(p), "error": e} for p, e in walk_errors]
            for entry, work_tree in found:
                try:
                    git_dir = common_dir(entry)
                    # Only a main worktree's .git identifies the main worktree.
                    is_main = work_tree is not None and (
                        entry.resolve() == git_dir or _gitfile_target(entry) == git_dir)
                except Exception as exc:  # one broken repo must not stop the scan
                    errors.append({"path": clean(str(entry)), "error": clean(str(exc))})
                    unidentified.append(entry)
                    continue
                previous = targets.get(git_dir)
                if previous is None or (previous[0] is None and is_main):
                    targets[git_dir] = (work_tree if is_main else None, clean(str(root)))

        def one(item):
            git_dir, (work_tree, source) = item
            try:
                return scan_repo(git_dir, work_tree, source)
            except Exception as exc:  # same: report and carry on
                errors.append({"path": clean(str(git_dir)), "error": clean(str(exc))})
                return None

        with ThreadPoolExecutor(max_workers=cfg.workers) as pool:
            repos = [r for r in pool.map(one, targets.items()) if r is not None]

        if bool(cfg.enrich_command) if enrich is None else enrich:
            if warning := integrations.annotate(repos, cfg.enrich_command):
                errors.append({"path": "enrich_command", "error": warning})

        seen = {ident(g) for g in targets}  # includes repos that failed to scan
        unreadable = [e["path"] for e in errors if Path(e["path"]).is_absolute()]

        # An unreadable repo keeps its last record instead of looking deleted.
        failed_ids = {ident(e.resolve()) for e in unidentified}
        failed_paths = {clean(str(p)) for e in unidentified for p in (e, e.parent)
                        if p == e or e.name == ".git"}

        def save(store: Store) -> int:
            gone = [
                r.git_dir for r in store.repos()
                if r.git_dir not in seen and r.git_dir not in failed_ids
                and failed_paths.isdisjoint([r.path, *(w.path for w in r.worktrees)])
                and any(_within(r.source, root) or _within(r.path, root) for root in roots)
                and not any(_within(r.path, bad) for bad in unreadable)
            ]
            store.save(repos, gone)
            relink(store, cfg.github.host_aliases)
            return len(gone)

        removed = self._with_store(save)
        return ScanResult(
            roots=[clean(str(r)) for r in roots], repos=len(repos),
            branches=sum(len(r.branches) for r in repos),
            worktrees=sum(len(r.worktrees) for r in repos),
            removed=removed, errors=errors,
        )

    # agent activity

    def index_agents(self) -> activity_mod.AgentResult:
        """Re-read the agents' session stores (read-only) and map them to repos."""
        cfg = self.config
        readers = agents_mod.readers(Path.home(), config_mod.data_home(), cfg.claude_dirs)
        for name in cfg.agents_skip:
            readers.pop(name, None)
        return self._with_store(
            lambda s: activity_mod.index(s, readers, Path.home(), s.repos()))

    def _sessions(self) -> list[dict]:
        return self._with_store(lambda s: s.rows("SELECT * FROM agent_session"))

    def activity(self, **options) -> list[dict]:
        """The activity queue; see activity.queue for the options."""
        return activity_mod.queue(self._sessions(), **options)

    def agent_summary(self) -> list[dict]:
        return activity_mod.summarize(self._sessions(), agents_mod.AGENTS)

    # GitHub

    def sync(self, *, full: bool = False, owners: tuple[str, ...] = (),
             progress=lambda _: None) -> SyncResult:
        """Refresh the GitHub cache with read-only queries."""
        settings = self.config.github
        if not (settings.users or settings.extra_owners):
            raise config_mod.ConfigError(
                f"no GitHub users or extra_owners configured in {config_mod.config_path()}")

        def work(store: Store) -> SyncResult:
            keys = {k for r in store.repos()
                    for k in clone_remotes(r, settings.host_aliases).values()}
            syncer = Syncer(settings, store, self.gh or Gh(), progress)
            result = syncer.run(full=full, only=owners, remote_keys=keys)
            progress("matching local clones")
            relink(store, settings.host_aliases)
            return result

        return self._with_store(work)

    def owners(self) -> list[dict]:
        """Configured users and orgs, with the outcome of their last sync."""
        return self._with_store(lambda s: s.rows(
            "SELECT name AS owner, kind, account, status, repo_count AS repos, synced_at, "
            "attempted_at, error FROM gh_owner ORDER BY login"))

    def _github(self, repo: str, fn) -> list[dict]:
        """Run ``fn(view, keys, local)``; ``repo`` is 'owner/name' or a local repo."""
        def work(store: Store):
            view = GitHubView(store, self.config.github.host_aliases)
            keys, local = None, False
            if repo and view.knows(repo.lower()):
                keys = {repo.lower()}
            elif repo:
                keys, local = view.keys_of(self.repo(repo).path), True
                if not keys:
                    raise NoGitHubRemote(f"'{repo}' has no GitHub remote")
            return fn(view, keys, local)

        return self._with_store(work)

    def github_repos(self, *, match: str = "", owner: str = "", uncloned: bool = False,
                     cloned: bool = False, limit: int = 0) -> list[dict]:
        """Repositories on GitHub, most recently pushed first."""
        rows = self._github("", lambda v, k, _: v.repos(k, owner, match, uncloned, cloned))
        return rows[:limit] if limit > 0 else rows

    def pull_requests(self, *, repo: str = "", owner: str = "", author: str = "",
                      draft: bool | None = None, limit: int = 0) -> list[dict]:
        """Open pull requests, most recently updated first, with their local branches."""
        rows = self._github(repo, lambda v, k, local: v.pull_requests(k, owner, author, draft, local))
        return rows[:limit] if limit > 0 else rows

    def remote_branches(self, *, repo: str = "", owner: str = "", not_local: bool = False,
                        limit: int = 0) -> list[dict]:
        """Branches on GitHub, newest commit first.

        ``not_local`` keeps those of cloned repositories that no local branch matches.
        """
        rows = self._github(repo, lambda v, k, _: v.branches(k, owner, not_local))
        return rows[:limit] if limit > 0 else rows

    def github_summary(self) -> dict:
        repos = self.github_repos()
        owners = self.owners()
        return {
            "github_repos": len(repos),
            "github_repos_not_cloned": sum(not r["clones"] for r in repos),
            "remote_branches": len(self.remote_branches()),
            "open_pull_requests": len(self.pull_requests()),
            "owners_not_ok": sum(o["status"] != "ok" for o in owners),
            "oldest_sync": min((o["synced_at"] for o in owners if o["synced_at"]), default=0),
        }

    # queries

    def repos(self, *, dirty: bool = False, unpushed: bool = False, match: str = "",
              sort: str = "name", limit: int = 0) -> list[Repo]:
        if sort not in REPO_SORTS:
            raise ValueError(f"sort must be one of {REPO_SORTS}")
        out = [r for r in self._all()
               if (not dirty or r.dirty) and (not unpushed or r.unpushed)
               and match.lower() in r.path.lower()]
        keys = {
            "name": lambda r: (r.name.lower(), r.path),
            "activity": lambda r: (-r.last_commit_ts, r.path),
            "unpushed": lambda r: (-r.unpushed, r.path),
            "dirty": lambda r: (-r.dirty, r.path),
        }
        out.sort(key=keys[sort])
        return out[:limit] if limit > 0 else out

    def repo(self, query: str) -> Repo:
        """Find one repo by path, name or path suffix."""
        repos = self._all()
        for r in repos:
            if r.git_dir == query:
                return r
        as_path = str(Path(query).expanduser().resolve())
        for test in (
            lambda r: as_path in (r.path, r.git_dir)
            or any(w.path == as_path and not w.missing for w in r.worktrees),
            lambda r: r.name == query,
            lambda r: r.path.endswith("/" + query.strip("/")),
        ):
            hits = [r for r in repos if test(r)]
            if len(hits) == 1:
                return hits[0]
            if hits:
                paths = "\n  ".join(r.path for r in hits)
                raise LookupFailed(f"'{query}' is ambiguous:\n  {paths}")
        raise LookupFailed(f"no repo matching '{query}' in the index (run: one-ring scan)")

    def _selected(self, repo: str) -> list[Repo]:
        return [self.repo(repo)] if repo else self._all()

    def branches(self, *, repo: str = "", unpushed: bool = False, merged: bool | None = None,
                 limit: int = 0) -> list[dict]:
        """Branches across repos, newest commit first."""
        links = {(x["git_dir"], x["branch"]): x for x in self._with_store(
            lambda s: s.rows("SELECT * FROM gh_link"))}
        rows = [
            {"repo": r.name, "repo_path": r.path, **asdict(b),
             "github": _github_state(links.get((r.git_dir, b.name)))}
            for r in self._selected(repo) for b in r.branches
            if (not unpushed or b.unpushed)
            and (merged is None or (not b.is_default and b.base and b.merged == merged))
        ]
        rows.sort(key=lambda b: (-b["last_commit_ts"], b["repo_path"], b["name"]))
        return rows[:limit] if limit > 0 else rows

    def worktrees(self, *, repo: str = "", dirty: bool = False,
                  linked: bool = False) -> list[dict]:
        return [
            {"repo": r.name, "repo_path": r.path, **asdict(w), "dirty": w.dirty}
            for r in self._selected(repo) for w in r.worktrees
            if (not dirty or w.dirty) and (not linked or not w.is_main)
        ]

    def unpushed(self) -> list[dict]:
        """Every place holding commits no remote has: branches and detached HEADs."""
        rows = []
        for r in self._all():
            for b in r.branches:
                if b.unpushed:
                    rows.append({"repo": r.name, "repo_path": r.path, "branch": b.name,
                                 "commits": b.unpushed, "upstream": b.upstream,
                                 "upstream_gone": b.upstream_gone, "remotes": r.remotes,
                                 "last_commit_ts": b.last_commit_ts})
            for w in r.worktrees:
                if w.detached and w.unpushed:
                    rows.append({"repo": r.name, "repo_path": r.path,
                                 "branch": f"(detached at {w.path})", "commits": w.unpushed,
                                 "upstream": "", "upstream_gone": False, "remotes": r.remotes,
                                 "last_commit_ts": 0})
        rows.sort(key=lambda x: (-x["last_commit_ts"], x["repo_path"]))
        return rows

    def summary(self) -> dict:
        repos = self._all()
        branches = [b for r in repos for b in r.branches]
        worktrees = [w for r in repos for w in r.worktrees]
        return {
            "repos": len(repos),
            "bare": sum(r.kind == "bare" for r in repos),
            "submodules": sum(r.kind == "submodule" for r in repos),
            "empty": sum(r.empty for r in repos),
            "no_remote": sum(not r.remotes for r in repos),
            "branches": len(branches),
            "branches_without_upstream": sum(not b.upstream for b in branches),
            "branches_merged": sum(b.merged for b in branches),
            "branches_unpushed": sum(bool(b.unpushed) for b in branches),
            "repos_unpushed": sum(bool(r.unpushed) for r in repos),
            "repos_dirty": sum(bool(r.dirty) for r in repos),
            "linked_worktrees": sum(not w.is_main for w in worktrees),
            "stashes": sum(r.stashes for r in repos),
            "repos_with_errors": sum(bool(r.errors) for r in repos),
            "oldest_scan": min((r.scanned_at for r in repos), default=0),
            **self.github_summary(),
            "agent_sessions": sum(not r["parent"] for r in self._sessions()),
        }


def _github_state(link: dict | None) -> dict | None:
    """What GitHub had for a local branch at the last sync."""
    if link is None:
        return None
    return {"repo": link["key"], "branch": link["remote_branch"], "state": link["state"],
            "ahead": link["ahead"], "behind": link["behind"]}


def _gitfile_target(entry: Path) -> Path | None:
    """Where a `.git` file points (submodules and separate git dirs)."""
    if not entry.is_file():
        return None
    text = entry.read_text(encoding="utf-8", errors="surrogateescape")
    if not text.startswith("gitdir:"):
        return None
    return (entry.parent / text[7:].strip()).resolve()
