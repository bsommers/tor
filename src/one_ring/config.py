"""Settings and XDG paths.

Config:  $XDG_CONFIG_HOME/one-ring/config.toml   (override: ONE_RING_CONFIG)
Index:   $XDG_DATA_HOME/one-ring/index.db        (override: ONE_RING_DB)
"""

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass
from pathlib import Path

DEFAULT_IGNORE = (
    "node_modules", "vendor", "venv", ".venv", "__pycache__", "site-packages",
    "target", "dist", "build", ".cache", ".tox",
)
DEFAULT_DIRECTORIES: tuple[str, ...] = ()  # none set: the current directory

# Written by `config init`. Placeholders only; config.example.toml is a copy.
TEMPLATE = """\
# Copy to ~/.config/one-ring/config.toml (or run `one-ring config init`).

[sources]
# Directories to scan. Empty: the current directory.
directories = []      # e.g. ["~/projects"]
# true = also scan the whole home folder.
whole_home = false

[scan]
# Extra directory names to skip, on top of the built-in list
# (node_modules, vendor, venv, target, dist, build, ...).
ignore_extra = []
# Look inside all hidden directories. When false, only hidden repos (e.g. .github)
# and agent worktrees (.claude/worktrees, .worktrees) are entered.
include_hidden = false
max_depth = 12
workers = 8

[github]
# Used by `one-ring sync`. Read-only, through your existing `gh` logins.
users = []                  # e.g. ["your-user"]
include_member_orgs = true  # also the organizations each user belongs to
extra_owners = []           # e.g. ["your-org"]
# Stop querying when fewer than this many API points remain for an account.
rate_floor = 500
# Other host names that mean github.com, e.g. SSH aliases from ~/.ssh/config.
host_aliases = []
# Which gh login to use for an owner, when the default choice is wrong.
# accounts = { "your-org" = "your-user" }

[agents]
# Agents whose session stores are not read, e.g. ["gemini"].
skip = []
# Claude Code config directories besides ~/.claude and ~/.claude-*.
claude_dirs = []

[integrations]
# A command printing a JSON list of {"path", "status", "next_step"}, used to
# annotate repos on scan. Empty: off.
enrich_command = []   # e.g. ["your-tool", "--json"]
"""


class ConfigError(ValueError):
    pass


def _xdg(var: str, fallback: str) -> Path:
    value = os.environ.get(var, "")
    # The XDG spec says relative values must be ignored.
    return Path(value) if value.startswith("/") else Path.home() / fallback


def data_home() -> Path:
    return _xdg("XDG_DATA_HOME", ".local/share")


def config_home() -> Path:
    return _xdg("XDG_CONFIG_HOME", ".config")


def config_path() -> Path:
    if env := os.environ.get("ONE_RING_CONFIG"):
        return Path(env).expanduser()
    return config_home() / "one-ring" / "config.toml"


def db_path() -> Path:
    if env := os.environ.get("ONE_RING_DB"):
        return Path(env).expanduser()
    return data_home() / "one-ring" / "index.db"


@dataclass(frozen=True)
class GitHubSettings:
    users: tuple[str, ...] = ()
    include_member_orgs: bool = True
    extra_owners: tuple[str, ...] = ()
    rate_floor: int = 500
    host_aliases: tuple[str, ...] = ()
    accounts: tuple[tuple[str, str], ...] = ()


@dataclass(frozen=True)
class Config:
    directories: tuple[str, ...] = DEFAULT_DIRECTORIES
    whole_home: bool = False
    ignore: tuple[str, ...] = DEFAULT_IGNORE
    include_hidden: bool = False
    max_depth: int = 12
    workers: int = 8
    github: GitHubSettings = GitHubSettings()
    enrich_command: tuple[str, ...] = ()
    agents_skip: tuple[str, ...] = ()
    claude_dirs: tuple[str, ...] = ()

    def roots(self) -> list[Path]:
        chosen = [Path(d).expanduser() for d in self.directories]
        if self.whole_home:
            chosen.append(Path.home())
        return chosen or [Path.cwd()]


def _strings(table: dict, key: str, default: tuple[str, ...]) -> tuple[str, ...]:
    value = table.get(key, list(default))
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise ConfigError(f"config '{key}' must be a list of strings")
    return tuple(value)


def _typed(table: dict, key: str, default):
    value = table.get(key, default)
    if type(value) is not type(default):
        raise ConfigError(f"config '{key}' must be of type {type(default).__name__}")
    return value


def _pairs(table: dict, key: str) -> tuple[tuple[str, str], ...]:
    value = table.get(key, {})
    if not isinstance(value, dict) or not all(isinstance(v, str) for v in value.values()):
        raise ConfigError(f"config '{key}' must be a table of strings")
    return tuple((k.lower(), v) for k, v in value.items())


def load(path: Path | None = None) -> Config:
    path = path or config_path()
    if not path.is_file():
        return Config()
    try:
        raw = tomllib.loads(path.read_text(encoding="utf-8"))
    except (tomllib.TOMLDecodeError, UnicodeDecodeError, OSError) as exc:
        raise ConfigError(f"cannot read {path}: {exc}") from exc
    src, scan = raw.get("sources", {}), raw.get("scan", {})
    gh, integ = raw.get("github", {}), raw.get("integrations", {})
    agents = raw.get("agents", {})
    return Config(
        agents_skip=_strings(agents, "skip", ()),
        claude_dirs=_strings(agents, "claude_dirs", ()),
        directories=_strings(src, "directories", DEFAULT_DIRECTORIES),
        whole_home=_typed(src, "whole_home", False),
        ignore=DEFAULT_IGNORE + _strings(scan, "ignore_extra", ()),
        include_hidden=_typed(scan, "include_hidden", False),
        max_depth=_typed(scan, "max_depth", 12),
        workers=max(1, _typed(scan, "workers", 8)),
        github=GitHubSettings(
            users=_strings(gh, "users", ()),
            include_member_orgs=_typed(gh, "include_member_orgs", True),
            extra_owners=_strings(gh, "extra_owners", ()),
            rate_floor=_typed(gh, "rate_floor", 500),
            host_aliases=_strings(gh, "host_aliases", ()),
            accounts=_pairs(gh, "accounts"),
        ),
        enrich_command=_strings(integ, "enrich_command", ()),
    )
