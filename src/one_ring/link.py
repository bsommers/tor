"""Match local clones and their branches to GitHub.

Derived from the index and rebuilt after every scan and sync. Runs only read-only
git commands, and only where the two tips differ.
"""

from __future__ import annotations

from . import git
from .git import GitError
from .model import Branch, Repo
from .remotes import GITHUB, parse_remote
from .scanner import ident_path
from .store import Store


def clone_remotes(repo: Repo, aliases: tuple[str, ...]) -> dict[str, str]:
    """{remote name: 'owner/name'} for the remotes of one clone that are on GitHub."""
    out = {}
    for remote in repo.remote_list:
        host, owner, name = parse_remote(remote.url, aliases)
        if host == GITHUB:
            out[remote.name] = f"{owner}/{name}".lower()
    return out


def renames(store: Store) -> dict[str, str]:
    return {r["old"]: r["new"] for r in store.rows("SELECT * FROM gh_alias") if r["new"]}


def _upstream(branch: Branch, names: list[str]) -> tuple[str, str]:
    """('remote', 'branch') of a remote upstream, else ('', '')."""
    for name in sorted(names, key=len, reverse=True):  # remote names may contain '/'
        if branch.upstream.startswith(name + "/"):
            return name, branch.upstream[len(name) + 1:]
    return "", ""


def _compare(git_dir: str, local: str, remote: str) -> tuple[str, int, int]:
    try:
        ahead, behind = (int(n) for n in git.run(
            ident_path(git_dir), "rev-list", "--left-right", "--count",
            f"{local}...{remote}", "--").split())
    except (GitError, ValueError):
        return "differs", 0, 0  # the remote tip has not been fetched
    state = "diverged" if ahead and behind else "ahead" if ahead else "behind"
    return state, ahead, behind


def link_repo(repo: Repo, aliases: tuple[str, ...], renamed: dict[str, str],
              heads: dict[str, dict[str, str]], missing: set[str] = frozenset()) -> list[dict]:
    """``heads``: {key: {branch: oid}} for repos whose branches have been listed."""
    remotes = {n: renamed.get(k) or k for n, k in clone_remotes(repo, aliases).items()}
    if not remotes:
        return []
    fallback = "origin" if "origin" in remotes else sorted(remotes)[0]
    rows = []
    for branch in repo.branches:
        remote, target = _upstream(branch, [r.name for r in repo.remote_list])
        tracked = bool(remote)
        if not tracked:
            remote, target = fallback, branch.name
        elif target != branch.name and target == repo.default_branch:
            # `checkout -b x origin/main` then `push origin x` leaves main as upstream.
            for other in dict.fromkeys((remote, fallback)):
                if branch.name in heads.get(remotes.get(other), {}):
                    remote, target = other, branch.name
                    break
        key = remotes.get(remote)
        if key is None:
            continue  # tracks a remote that is not on GitHub
        state, ahead, behind = "unknown", 0, 0  # unknown: not a synced repo
        if key in missing:
            state = "repo-gone"  # a configured owner no longer has it
        elif key in heads:
            oid = heads[key].get(target)
            if oid is None:
                state = "gone" if tracked else "local-only"
            elif oid == branch.sha:
                state = "same"
            else:
                state, ahead, behind = _compare(repo.git_dir, branch.sha, oid)
        rows.append({"git_dir": repo.git_dir, "branch": branch.name, "remote": remote,
                     "key": key, "remote_branch": target, "state": state,
                     "ahead": ahead, "behind": behind, "sha": branch.sha})
    return rows


def relink(store: Store, aliases: tuple[str, ...]) -> None:
    renamed = renames(store)
    heads: dict[str, dict[str, str]] = {
        r["key"]: {} for r in store.rows("SELECT key FROM gh_repo WHERE branches_at > 0")}
    for row in store.rows("SELECT r.key, b.name, b.oid FROM gh_branch b "
                          "JOIN gh_repo r ON r.id = b.repo_id"):
        if row["key"] in heads:
            heads[row["key"]][row["name"]] = row["oid"]
    missing = {r["old"] for r in store.rows("SELECT old FROM gh_alias WHERE new = ''")}
    rows = [row for repo in store.repos()
            for row in link_repo(repo, aliases, renamed, heads, missing)]
    store.replace("gh_link", "1", (), rows)
