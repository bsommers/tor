"""Records shared by the scanner, the index and every interface."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class Branch:
    name: str
    sha: str
    last_commit_ts: int = 0
    author: str = ""
    subject: str = ""
    is_default: bool = False
    merged: bool = False          # tip is contained in the default branch
    base: str = ""                # what base_ahead / base_behind compare against
    base_ahead: int = 0
    base_behind: int = 0
    upstream: str = ""
    upstream_gone: bool = False
    ahead: int = 0                # versus upstream
    behind: int = 0               # versus upstream
    unpushed: int = 0             # commits on no remote-tracking ref
    worktree: str = ""            # where it is checked out, if anywhere


@dataclass
class Worktree:
    path: str
    head: str = ""
    branch: str = ""
    is_main: bool = False
    detached: bool = False
    locked: bool = False
    prunable: bool = False
    missing: bool = False
    staged: int = 0
    modified: int = 0
    untracked: int = 0
    conflicted: int = 0
    unpushed: int = 0             # only counted for a detached HEAD
    error: str = ""

    @property
    def dirty(self) -> int:
        return self.staged + self.modified + self.untracked + self.conflicted


@dataclass
class Remote:
    name: str
    url: str                      # after insteadOf, credentials removed


@dataclass
class Repo:
    git_dir: str                  # common git dir: the identity of a repo
    path: str                     # main worktree, or the git dir when bare
    name: str
    kind: str = "normal"          # normal | bare | submodule
    source: str = ""              # scan root it was found under
    head_branch: str = ""
    detached: bool = False
    empty: bool = False
    shallow: bool = False
    default_branch: str = ""
    remote_url: str = ""
    remotes: int = 0
    stashes: int = 0
    dirty: int = 0                # changed paths over all worktrees
    unpushed: int = 0             # distinct commits on no remote
    last_commit_ts: int = 0
    scanned_at: int = 0
    status_note: str = ""         # from enrich_command, optional
    next_step: str = ""           # from enrich_command, optional
    errors: list[str] = field(default_factory=list)
    branches: list[Branch] = field(default_factory=list)
    worktrees: list[Worktree] = field(default_factory=list)
    remote_list: list[Remote] = field(default_factory=list)
