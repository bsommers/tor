"""Read the GitHub cache, joined to local clones. No network access."""

from __future__ import annotations

from .link import clone_remotes, renames
from .store import Store


class GitHubView:
    """One consistent view of the cache for the duration of a query."""

    def __init__(self, store: Store, aliases: tuple[str, ...]):
        self.store = store
        renamed = renames(store)
        repos = store.repos()
        self.paths = {r.git_dir: r.path for r in repos}
        self.clones: dict[str, list[str]] = {}  # 'owner/name' -> clone paths
        for repo in repos:
            keys = clone_remotes(repo, aliases).values()
            for key in sorted({renamed.get(k, k) for k in keys}):
                self.clones.setdefault(key, []).append(repo.path)
        self.links: dict[tuple[str, str], list[dict]] = {}
        for link in store.rows("SELECT * FROM gh_link"):
            self.links.setdefault((link["key"], link["remote_branch"]), []).append(link)

    def knows(self, key: str) -> bool:
        return key in self.clones or bool(self.store.rows(
            "SELECT 1 FROM gh_repo WHERE key = ? UNION SELECT 1 FROM gh_pr WHERE key = ? "
            "LIMIT 1", (key, key)))

    def keys_of(self, path: str) -> set[str]:
        return {k for k, paths in self.clones.items() if path in paths}

    def repos(self, keys: set[str] | None, owner: str, match: str, uncloned: bool,
              cloned: bool) -> list[dict]:
        out = []
        for row in self.store.rows("SELECT * FROM gh_repo ORDER BY pushed_at DESC, key"):
            paths = self.clones.get(row["key"], [])
            if ((keys is not None and row["key"] not in keys)
                    or (owner and row["owner"].lower() != owner.lower())
                    or match.lower() not in row["key"]
                    or (uncloned and paths) or (cloned and not paths)):
                continue
            out.append({
                "repo": f"{row['owner']}/{row['name']}", "url": row["url"],
                "private": bool(row["private"]), "fork": bool(row["fork"]),
                "archived": bool(row["archived"]), "pushed_ts": row["pushed_at"],
                "default_branch": row["default_branch"], "branches": row["branch_count"],
                "open_prs": row["open_prs"], "clones": paths})
        return out

    def pull_requests(self, keys: set[str] | None, owner: str, author: str,
                      draft: bool | None, from_heads: bool = False) -> list[dict]:
        """``from_heads`` also keeps PRs opened *from* ``keys`` (a fork's branches)."""
        out = []
        for row in self.store.rows("SELECT * FROM gh_pr ORDER BY updated_ts DESC, key, number"):
            if ((keys is not None and row["key"] not in keys
                    and not (from_heads and row["head_repo"] in keys))
                    or (owner and row["owner"].lower() != owner.lower())
                    or (author and row["author"].lower() != author.lower())
                    or (draft is not None and bool(row["draft"]) != draft)):
                continue
            pr = {k: row[k] for k in (
                "repo", "number", "title", "author", "head_repo", "head_ref", "base_ref",
                "head_oid", "review", "mergeable", "checks", "created_ts", "updated_ts",
                "url", "synced_at")}
            pr["draft"] = bool(row["draft"])
            pr["clones"] = self.clones.get(row["key"], [])
            pr["local_branches"] = [
                {"path": self.paths.get(h["git_dir"], ""), "branch": h["branch"],
                 "at_head": h["sha"] == row["head_oid"]}
                for h in self.links.get((row["head_repo"], row["head_ref"]), [])]
            out.append(pr)
        return out

    def branches(self, keys: set[str] | None, owner: str, not_local: bool) -> list[dict]:
        out = []
        for row in self.store.rows(
                "SELECT r.key, r.owner, r.name AS repo_name, r.default_branch, b.* "
                "FROM gh_branch b JOIN gh_repo r ON r.id = b.repo_id "
                "ORDER BY b.committed_ts DESC, r.key, b.name"):
            links = self.links.get((row["key"], row["name"]), [])
            if ((keys is not None and row["key"] not in keys)
                    or (owner and row["owner"].lower() != owner.lower())
                    or (not_local and (links or row["key"] not in self.clones))):
                continue
            out.append({
                "repo": f"{row['owner']}/{row['repo_name']}", "name": row["name"],
                "oid": row["oid"], "committed_ts": row["committed_ts"],
                "author": row["author"], "is_default": row["name"] == row["default_branch"],
                "cloned": row["key"] in self.clones,
                "local_branches": [
                    {"path": self.paths.get(x["git_dir"], ""), "branch": x["branch"],
                     "state": x["state"], "ahead": x["ahead"], "behind": x["behind"]}
                    for x in links]})
        return out
