"""Browser login: one-time codes from the CLI, traded for short-lived read-only sessions.

The persistent bearer token never reaches a browser. A code is stored (hashed) in a
file so that ``one-ring web`` can hand it to an already running server; it works once
and only briefly. Sessions live in the server's memory.
"""

from __future__ import annotations

import hashlib
import os
import secrets
import time
from pathlib import Path

from .config import config_home

CODE_TTL = 120
SESSION_TTL = 12 * 3600
MAX_SESSIONS = 32


def codes_path() -> Path:
    return config_home() / "one-ring" / "web-codes"


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8", "surrogatepass")).hexdigest()


def create_code() -> str:
    directory = codes_path()
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    for old in directory.iterdir():
        try:
            if time.time() - old.stat().st_mtime > CODE_TTL:
                old.unlink()
        except OSError:
            pass
    code = secrets.token_urlsafe(32)
    os.close(os.open(directory / _digest(code), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
    return code


def redeem(code: str) -> bool:
    """True once for a fresh code. The unlink decides, so two callers cannot both win."""
    path = codes_path() / _digest(code)
    try:
        made = path.stat().st_mtime
        path.unlink()
    except OSError:
        return False
    return time.time() - made <= CODE_TTL


class Sessions:
    """Session tokens of one server process, tied to the bearer token then current."""

    def __init__(self):
        self._live: dict[str, tuple[float, str]] = {}

    def issue(self, master: str) -> str:
        now = time.time()
        self._live = {k: v for k, v in self._live.items() if v[0] > now}
        while len(self._live) >= MAX_SESSIONS:
            del self._live[next(iter(self._live))]
        token = secrets.token_urlsafe(32)
        self._live[_digest(token)] = (now + SESSION_TTL, _digest(master))
        return token

    def valid(self, token: str, master: str) -> bool:
        found = self._live.get(_digest(token))
        return bool(found) and found[0] > time.time() and found[1] == _digest(master)

    def revoke(self, token: str) -> None:
        self._live.pop(_digest(token), None)
