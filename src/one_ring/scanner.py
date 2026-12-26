"""Turn a git directory into a Repo record. Uses only read-only git commands."""

from __future__ import annotations

import os
import re
import time
from pathlib import Path
from urllib.parse import quote_from_bytes, unquote_to_bytes

from . import git
from .git import GitError
from .model import Branch, Remote, Repo, Worktree
from .remotes import apply_insteadof

# Control characters, and the bidirectional overrides that can disguise a name.
_CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069]")


def clean(text: str) -> str:
    """Make repo-controlled text safe to store and print."""
    text = text.encode("utf-8", "surrogateescape").decode("utf-8", "replace")
    return _CONTROL.sub("?", text)


def ident(path: Path | str) -> str:
    """A repo's identity: the path itself, or a lossless escape of an unprintable one.

    ``clean`` must not be used for identity, because different names can clean alike.
    """
    text = str(path)
    return text if clean(text) == text else "esc:" + quote_from_bytes(os.fsencode(text))


def ident_path(value: str) -> Path:
    """The real path behind an identity."""
    if value.startswith("esc:"):
        return Path(os.fsdecode(unquote_to_bytes(value[4:])))
    return Path(value)


def redact_url(url: str) -> str:
    """Drop credentials embedded in a remote URL. Safe to apply twice."""
    # The first "://" after a scheme (or "helper::scheme"); a later one is path or query.
    if found := re.match(r"([A-Za-z0-9+.:_-]*)://(.*)", url, re.DOTALL):
        head, rest = found.groups()
        authority, slash, path = rest.partition("/")
        host = authority.rsplit("@", 1)[-1]
        if head.rsplit(":", 1)[-1] != "file":
            host, mark, _ = re.sub("[?#]", "?", host).partition("?")
            if mark:  # "https://host?token=..." : what follows is all query
                slash = path = ""
            path = re.split(r"[?#]", path, maxsplit=1)[0]
        url = f"{head}://{host}{slash}{path}"
    else:  # scp-like: only a user name is kept, never "user:secret@"
        match = re.match(r"([^/]*)@(?=[^/@]*:)", url)
        if match and ":" in match[1]:
            url = url[match.end():]
    return clean(url)


def common_dir(git_entry: Path) -> Path:
    """Resolve a .git dir, .git file or bare dir to the repo's common git dir."""
    out = git.run(git_entry, "rev-parse", "--git-common-dir").rstrip("\n")
    path = Path(out)
    if not path.is_absolute():
        # Relative answers are relative to our own cwd, which git did not change.
        path = Path.cwd() / path
    return path.resolve()


def _count(git_dir: Path, *args: str) -> int:
    return int(git.run(git_dir, "rev-list", "--count", *args).strip() or 0)


def _left_right(git_dir: Path, base: str, tip: str) -> tuple[int, int]:
    behind, ahead = git.run(git_dir, "rev-list", "--left-right", "--count",
                            f"{base}...{tip}", "--").split()
    return int(ahead), int(behind)


def parse_status(out: str) -> dict[str, int]:
    """Count entries from `status --porcelain=v2 -z`."""
    counts = {"staged": 0, "modified": 0, "untracked": 0, "conflicted": 0}
    fields = iter(out.split("\0"))
    for entry in fields:
        kind = entry[:1]
        if kind in ("1", "2"):
            staged, unstaged = entry[2], entry[3]
            counts["staged"] += staged != "."
            counts["modified"] += unstaged != "."
            if kind == "2":
                next(fields, None)  # rename source path
        elif kind == "u":
            counts["conflicted"] += 1
        elif kind == "?":
            counts["untracked"] += 1
    return counts


def parse_worktrees(out: str) -> list[dict[str, str]]:
    records, current = [], {}
    for item in out.split("\0"):
        if not item:
            if current:
                records.append(current)
            current = {}
            continue
        key, _, value = item.partition(" ")
        current[key] = value
    if current:
        records.append(current)
    return records


def _resolves(git_dir: Path, ref: str) -> bool:
    try:
        git.run(git_dir, "rev-parse", "-q", "--verify", f"{ref}^{{commit}}")
        return True
    except GitError:
        return False


def _default_refs(git_dir: Path, names: set[str], head_branch: str) -> tuple[str, str, str]:
    """(default branch name, ref to compare with, remote default ref or '')."""
    remote_ref = git.run(git_dir, "symbolic-ref", "-q", "refs/remotes/origin/HEAD").strip()
    if remote_ref and not _resolves(git_dir, remote_ref):
        remote_ref = ""
    if remote_ref:  # the remote's answer beats guessing by name
        name = remote_ref.removeprefix("refs/remotes/origin/")
        return name, f"refs/heads/{name}" if name in names else remote_ref, remote_ref
    for name in ("main", "master", "trunk", "develop"):
        if name in names:
            ref = f"refs/remotes/origin/{name}"
            if _resolves(git_dir, ref):
                remote_ref = ref
            return name, f"refs/heads/{name}", remote_ref
    if head_branch in names:
        return head_branch, f"refs/heads/{head_branch}", ""
    return "", "", ""


_REF_FORMAT = "%00".join((
    "%(refname)", "%(objectname)", "%(committerdate:unix)", "%(authorname)",
    "%(upstream:short)", "%(upstream:track,nobracket)", "%(contents:subject)",
))


def _branches(git_dir: Path, repo: Repo, head_branch: str) -> list[Branch]:
    out = git.run(git_dir, "for-each-ref", f"--format={_REF_FORMAT}", "refs/heads")
    rows = [line.split("\0") for line in out.split("\n") if line]
    raw_names = {r[0].removeprefix("refs/heads/") for r in rows}
    default, base_ref, remote_ref = _default_refs(git_dir, raw_names, head_branch)
    repo.default_branch = clean(default)
    branches = []
    for ref, sha, ts, author, upstream, track, subject in rows:
        name = ref.removeprefix("refs/heads/")
        branch = Branch(
            name=clean(name), sha=sha, last_commit_ts=int(ts or 0), author=clean(author),
            subject=clean(subject)[:200], upstream=clean(upstream),
            upstream_gone=track == "gone", is_default=name == default,
        )
        for part in track.split(", "):
            word, _, number = part.partition(" ")
            if word in ("ahead", "behind"):
                setattr(branch, word, int(number))
        try:
            branch.unpushed = _count(git_dir, sha, "--not", "--remotes", "--")
            if base_ref and not branch.is_default:
                branch.base = clean(base_ref.removeprefix("refs/heads/")
                                    .removeprefix("refs/remotes/"))
                branch.base_ahead, branch.base_behind = _left_right(git_dir, base_ref, sha)
                branch.merged = branch.base_ahead == 0 or bool(
                    remote_ref and _count(git_dir, sha, f"^{remote_ref}", "--") == 0)
        except (GitError, ValueError) as exc:
            repo.errors.append(clean(f"branch {name}: {exc}"))
        branches.append(branch)
    return branches


def _worktree(record: dict[str, str], path: Path, is_main: bool, git_dir: Path) -> Worktree:
    ref = record.get("branch", "")
    wt = Worktree(
        path=clean(str(path)), head=record.get("HEAD", ""), is_main=is_main,
        branch=clean(ref.removeprefix("refs/heads/")), detached="detached" in record,
        locked="locked" in record, prunable="prunable" in record,
    )
    entry = path / ".git"
    try:
        # The path may since have been reused by an unrelated repository.
        if not entry.exists() or common_dir(entry) != git_dir:
            wt.missing = True
            return wt
        # Read config through this worktree: config.worktree can add filters.
        overrides = git.filter_overrides(git.read_config(entry))
        out = git.run(entry, "status", "--porcelain=v2", "-z", "--untracked-files=normal",
                      "--ignore-submodules=dirty", work_tree=path, overrides=overrides)
        for key, value in parse_status(out).items():
            setattr(wt, key, value)
    except (GitError, OSError) as exc:
        wt.error = clean(str(exc))
    return wt


def scan_repo(git_dir: Path, work_tree: Path | None, source: str = "") -> Repo:
    """Scan one repository, identified by its common git dir.

    ``work_tree`` is a main worktree seen during discovery; git cannot report it
    for submodules and separate git dirs, so it is passed in.
    """
    config = git.read_config(git_dir)
    values = {key: value for _, key, value in config}
    records = parse_worktrees(git.run(git_dir, "worktree", "list", "--porcelain", "-z"))
    bare = bool(records) and "bare" in records[0]

    main_path: Path | None = None
    if records and not bare:
        listed = Path(records[0]["worktree"])
        if listed.resolve() != git_dir:
            main_path = listed
        elif work_tree is not None:
            main_path = work_tree
        elif configured := values.get("core.worktree"):
            main_path = (git_dir / configured).resolve()

    parts = git_dir.parts
    kind = "bare" if bare else "normal"
    if not bare and ".git" in parts and "modules" in parts[parts.index(".git") + 1:]:
        kind = "submodule"
    path = main_path or git_dir
    name = path.name
    if name in (".git", ".bare"):
        name = path.parent.name
    repo = Repo(git_dir=ident(git_dir), path=clean(str(path)), name=clean(name),
                kind=kind, source=source, scanned_at=int(time.time()))
    repo.shallow = (git_dir / "shallow").exists()

    head_ref = git.run(git_dir, "symbolic-ref", "-q", "HEAD").strip()
    head_branch = head_ref.removeprefix("refs/heads/")
    repo.head_branch = clean(head_branch)
    repo.detached = not head_ref

    remote_names = sorted({k[len("remote."):-len(".url")]
                           for k in values if k.startswith("remote.") and k.endswith(".url")})
    repo.remotes = len(remote_names)
    if remote_names:
        first: dict[str, str] = {}  # git fetches from the first url of a remote
        for _, key, value in config:
            first.setdefault(key, value)
        urls = {n: redact_url(apply_insteadof(first[f"remote.{n}.url"], config))
                for n in remote_names}
        repo.remote_list = [Remote(clean(n), url) for n, url in urls.items()]
        repo.remote_url = urls["origin" if "origin" in urls else remote_names[0]]

    repo.branches = _branches(git_dir, repo, head_branch)
    repo.empty = not repo.branches and not _resolves(git_dir, "HEAD")

    detached_heads = []
    for index, record in enumerate(records):
        if "bare" in record:
            continue
        is_main = index == 0
        location = main_path if is_main else Path(record["worktree"])
        if location is None:
            repo.errors.append("main worktree location unknown")
            continue
        wt = _worktree(record, location, is_main, git_dir)
        if wt.detached and set(wt.head) - {"0"}:
            try:
                wt.unpushed = _count(git_dir, wt.head, "--not", "--remotes", "--")
                detached_heads.append(wt.head)
            except GitError as exc:
                wt.error = clean(str(exc))
        repo.worktrees.append(wt)

    checked_out = {wt.branch: wt.path for wt in repo.worktrees if wt.branch}
    for branch in repo.branches:
        branch.worktree = checked_out.get(branch.name, "")

    try:
        if not repo.empty:
            repo.unpushed = _count(git_dir, "--branches", *detached_heads,
                                   "--not", "--remotes", "--")
        if _resolves(git_dir, "refs/stash"):
            repo.stashes = _count(git_dir, "--walk-reflogs", "refs/stash", "--")
    except GitError as exc:
        repo.errors.append(clean(str(exc)))
    repo.errors += [f"worktree {w.path}: {w.error}" for w in repo.worktrees if w.error]
    repo.dirty = sum(w.dirty for w in repo.worktrees)
    repo.last_commit_ts = max((b.last_commit_ts for b in repo.branches), default=0)
    return repo
