"""The bearer token of the local HTTP server."""

from __future__ import annotations

import os
import secrets
import stat
from pathlib import Path

from .config import ConfigError, config_home


def token_path() -> Path:
    return config_home() / "one-ring" / "token"


def _write(path: Path, replace: bool) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    temp = path.with_name(f".{path.name}.{secrets.token_hex(6)}")
    handle = os.open(temp, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    try:
        with os.fdopen(handle, "w") as out:
            out.write(secrets.token_urlsafe(32) + "\n")
        if replace:
            os.replace(temp, path)
        else:
            try:
                os.link(temp, path)  # whole file or nothing; the first writer wins
            except FileExistsError:
                pass
    finally:
        temp.unlink(missing_ok=True)


def read() -> str:
    """The current token; refuses a file others can read."""
    path = token_path()
    try:
        if stat.S_IMODE(path.stat().st_mode) & 0o077:
            raise ConfigError(
                f"{path} is readable by others (chmod 600, or: one-ring token rotate)")
        token = path.read_text(encoding="ascii").strip()
    except (OSError, UnicodeDecodeError) as exc:
        raise ConfigError(f"cannot read {path}: {exc}") from exc
    if len(token) < 32:
        raise ConfigError(f"{path} holds no usable token (run: one-ring token rotate)")
    return token


def ensure() -> str:
    if not token_path().exists():
        _write(token_path(), replace=False)
    return read()


def rotate() -> str:
    _write(token_path(), replace=True)
    return read()
