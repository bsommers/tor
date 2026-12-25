"""The only place One Ring runs git.

Scanned repositories are untrusted. Two guarantees are enforced here:

* Read-only: only the subcommand shapes in ``_allowed`` can be run at all.
* No repo-configured programs: fsmonitor, hooks, signature verification, network
  transports and repo-local content filters are all switched off.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

TIMEOUT = 60

_SAFE_CONFIG = (
    "core.fsmonitor=false",
    "core.hooksPath=/dev/null",
    "core.untrackedCache=false",
    "log.showSignature=false",
    "protocol.allow=never",
    "status.submodulesummary=false",
)

# Inherited variables that would redirect git to another repo or inject config.
_DROP_ENV = (
    "GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR", "GIT_NAMESPACE",
    "GIT_OBJECT_DIRECTORY", "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_CONFIG",
    "GIT_CONFIG_PARAMETERS", "GIT_CONFIG_COUNT", "GIT_EXTERNAL_DIFF",
)


class GitError(RuntimeError):
    pass


def _allowed(args: tuple[str, ...]) -> bool:
    if not args:
        return False
    cmd, rest = args[0], args[1:]
    if cmd in ("rev-parse", "rev-list", "for-each-ref", "status"):
        return True
    if cmd == "config":
        return rest == ("--list", "-z", "--show-scope")
    if cmd == "worktree":
        return rest == ("list", "--porcelain", "-z")
    if cmd == "symbolic-ref":  # the two-argument form writes; only allow reading
        return len(rest) == 2 and rest[0] == "-q" and not rest[1].startswith("-")
    return False


def _env(overrides: dict[str, str]) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items()
           if k not in _DROP_ENV and not k.startswith(("GIT_CONFIG_KEY_", "GIT_CONFIG_VALUE_"))}
    env.update(
        GIT_OPTIONAL_LOCKS="0",
        GIT_NO_LAZY_FETCH="1",
        GIT_ALLOW_PROTOCOL="none",  # beats any protocol.*.allow in repo config
        GIT_TERMINAL_PROMPT="0",
        LC_ALL="C",
    )
    if overrides:
        env["GIT_CONFIG_COUNT"] = str(len(overrides))
        for i, (key, value) in enumerate(overrides.items()):
            env[f"GIT_CONFIG_KEY_{i}"] = key
            env[f"GIT_CONFIG_VALUE_{i}"] = value
    return env


def run(git_dir: Path, *args: str, work_tree: Path | None = None,
        overrides: dict[str, str] | None = None) -> str:
    """Run a read-only git command against an explicit git dir (no upward search)."""
    if not _allowed(args):
        raise GitError(f"refusing to run non-read-only git command: {' '.join(args)}")
    cmd = ["git", "--no-pager", "--no-optional-locks"]
    for item in _SAFE_CONFIG:
        cmd += ["-c", item]
    cmd.append(f"--git-dir={git_dir}")
    if work_tree is not None:
        cmd.append(f"--work-tree={work_tree}")
    cmd += args
    try:
        proc = subprocess.run(
            cmd, capture_output=True, timeout=TIMEOUT, env=_env(overrides or {}),
            cwd=work_tree, stdin=subprocess.DEVNULL,
        )
    except subprocess.TimeoutExpired as exc:
        raise GitError(f"git {args[0]} timed out after {TIMEOUT}s") from exc
    except OSError as exc:
        raise GitError(f"git {args[0]} failed: {exc}") from exc
    if proc.returncode != 0:
        # symbolic-ref -q exits 1 silently when the ref is not symbolic.
        if args[0] == "symbolic-ref" and proc.returncode == 1:
            return ""
        message = proc.stderr.decode("utf-8", "replace").strip().splitlines()
        raise GitError(f"git {args[0]}: {message[0] if message else proc.returncode}")
    return proc.stdout.decode("utf-8", "surrogateescape")


def read_config(git_dir: Path) -> list[tuple[str, str, str]]:
    """(scope, key, value) for every setting visible to this repo."""
    fields = run(git_dir, "config", "--list", "-z", "--show-scope").split("\0")
    out = []
    for scope, entry in zip(fields[::2], fields[1::2]):
        key, _, value = entry.partition("\n")
        out.append((scope, key, value))
    return out


def filter_overrides(config: list[tuple[str, str, str]]) -> dict[str, str]:
    """Blank every content filter that the repo itself defines.

    ``git status`` runs clean filters on stat-dirty files, which would execute
    whatever the repo put in its config. Global and system filters are the user's
    own and are left alone, with one exception: git-lfs runs the programs named by
    ``lfs.extension.*`` settings, so a repo that defines any gets no LFS filter.
    """
    drivers = []
    for scope, key, _ in config:
        if scope not in ("local", "worktree"):
            continue
        if key.startswith("filter.") and key.count(".") >= 2:
            drivers.append(key.rsplit(".", 1)[0])
        elif key.startswith("lfs.extension."):
            drivers.append("filter.lfs")
    out: dict[str, str] = {}
    for driver in drivers:
        out.update({f"{driver}.clean": "", f"{driver}.smudge": "",
                    f"{driver}.process": "", f"{driver}.required": "false"})
    return out
