"""Find git repositories under a directory. Reads the filesystem only."""

from __future__ import annotations

import os
from pathlib import Path


def is_bare_layout(dirs: list[str], files: list[str]) -> bool:
    return "HEAD" in files and "objects" in dirs and "refs" in dirs


def _peek(hidden: Path) -> bool:
    """Hidden directories worth entering: repos (e.g. `.github`) and agent worktrees."""
    if hidden.name == ".worktrees" or os.path.lexists(hidden / ".git"):
        return True
    return hidden.name == ".claude" and (hidden / "worktrees").is_dir()


def discover(root: Path, ignore: tuple[str, ...], include_hidden: bool,
             max_depth: int) -> tuple[list[tuple[Path, Path | None]], list[tuple[str, str]]]:
    """Return ([(git_dir_entry, work_tree or None if bare)], [(path, error)]).

    Keeps walking inside work trees so that nested repos, submodules and
    worktrees are found. Symlinked directories are not followed.
    """
    found: list[tuple[Path, Path | None]] = []
    errors: list[tuple[str, str]] = []

    def onerror(exc: OSError) -> None:
        errors.append((str(exc.filename), exc.strerror or str(exc)))

    skip = set(ignore) | {".git"}
    for current, dirs, files in os.walk(root, onerror=onerror, followlinks=False):
        here = Path(current)
        if ".git" in dirs or ".git" in files:
            found.append((here / ".git", here))
        elif is_bare_layout(dirs, files):
            found.append((here, None))
            dirs[:] = []
            continue
        if len(here.relative_to(root).parts) >= max_depth:
            dirs[:] = []
            continue
        dirs[:] = sorted(d for d in dirs if d not in skip)
        if not include_hidden:
            if here.name == ".claude" and here != root:
                dirs[:] = [d for d in dirs if d == "worktrees"]
            else:
                dirs[:] = [d for d in dirs if not d.startswith(".") or _peek(here / d)]
    return found, errors
