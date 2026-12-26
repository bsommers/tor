"""The only place One Ring runs ``gh``.

GitHub access is read-only. Two command shapes exist: reading a logged-in account's
token, and sending a GraphQL *query*. Mutations cannot be expressed.

Tokens live only in memory and in the ``gh`` child's environment: they are never
logged, stored, or put in an error message.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
from typing import Callable, Mapping, Sequence

from .scanner import clean

# (argv, extra environment) -> (exit code, stdout, stderr)
Runner = Callable[[Sequence[str], Mapping[str, str]], "tuple[int, str, str]"]

TIMEOUT = 60
HOST = "github.com"
_LOGIN = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]{0,38}(_[A-Za-z0-9]+)?")
_TOKEN = re.compile(r"\b(gh[opsur]_[A-Za-z0-9]{8,}|github_pat_[A-Za-z0-9_]{8,})")
# Inherited variables that would change which host or identity is used, or make gh
# print request headers.
_DROP_ENV = ("GH_HOST", "GH_DEBUG", "DEBUG", "GH_ENTERPRISE_TOKEN", "GITHUB_ENTERPRISE_TOKEN",
             "GH_REPO", "GH_FORCE_TTY")


class GhError(RuntimeError):
    """A gh call failed. ``kind`` is 'login', 'rate', 'transient' or 'error'."""

    def __init__(self, message: str, kind: str = "error"):
        super().__init__(message)
        self.kind = kind


def valid_login(name: str) -> bool:
    return bool(_LOGIN.fullmatch(name))


def subprocess_runner(argv: Sequence[str], env_extra: Mapping[str, str]) -> tuple[int, str, str]:
    env = {k: v for k, v in os.environ.items() if k not in _DROP_ENV}
    env.update(env_extra)
    env.update(GH_PROMPT_DISABLED="1", NO_COLOR="1", GH_NO_UPDATE_NOTIFIER="1")
    try:
        done = subprocess.run(list(argv), env=env, capture_output=True, timeout=TIMEOUT,
                              stdin=subprocess.DEVNULL, check=False)
    except FileNotFoundError:
        return 127, "", "gh is not installed"
    except subprocess.TimeoutExpired:
        return 124, "", f"gh timed out after {TIMEOUT}s"
    return (done.returncode, done.stdout.decode("utf-8", "replace"),
            done.stderr.decode("utf-8", "replace"))


def scrub(text: str, secrets: Sequence[str] = (), limit: int = 200) -> str:
    for secret in secrets:
        if secret:
            text = text.replace(secret, "[redacted]")
    return clean(" ".join(_TOKEN.sub("[redacted]", text).split()))[:limit]


class Gh:
    def __init__(self, runner: Runner = subprocess_runner):
        self._run = runner
        self._tokens: dict[str, str] = {}

    def token(self, account: str) -> str:
        """The stored token of a logged-in account.

        Raises GhError of kind 'login' only when gh says there is no such login; any
        other failure is 'error', so it is never mistaken for a logged-out account.
        """
        if not valid_login(account):
            raise GhError("not a valid GitHub login", "login")
        if account not in self._tokens:
            code, out, err = self._run(
                ["gh", "auth", "token", "--hostname", HOST, "--user", account], {})
            if code == 127:
                raise GhError("gh is not installed")
            if code != 0 or not out.strip():
                if "no oauth token" in err.lower():
                    raise GhError(f"no gh login for {account} (run: gh auth login)", "login")
                raise GhError(f"cannot read the gh token of {account}: "
                              f"{scrub(err) or f'exit {code}'}")
            self._tokens[account] = out.strip()
        return self._tokens[account]

    def has_login(self, account: str) -> bool:
        try:
            self.token(account)
        except GhError as exc:
            if exc.kind != "login":
                raise
            return False
        return True

    def query(self, text: str, account: str = "", variables: Mapping[str, str] | None = None
              ) -> tuple[dict, list[dict]]:
        """Run one GraphQL query as ``account``. Returns (data, errors); data may be partial."""
        if not text.lstrip().startswith("query") or re.search(r"\b(mutation|subscription)\b",
                                                              text):
            raise GhError("refusing to send anything but a GraphQL query")
        env = {"GH_TOKEN": self.token(account)} if account else {}
        argv = ["gh", "api", "graphql", "--hostname", HOST, "-f", f"query={text}"]
        for key, value in (variables or {}).items():
            argv += ["-f", f"{key}={value}"]  # -f is always a literal string, never a file
        code, out, err = self._run(argv, env)
        if code == 127:
            raise GhError("gh is not installed")
        try:
            payload = json.loads(out) if out.strip() else {}
        except ValueError:
            payload = {}
        if not isinstance(payload, dict):
            payload = {}
        data = payload.get("data")
        errors = [e for e in payload.get("errors") or [] if isinstance(e, dict)]
        messages = " ".join([err, *(str(e.get("message", "")) for e in errors),
                             str(payload.get("message", ""))])
        low = messages.lower()
        limited = code != 0 and ("rate limit" in low or "abuse detection" in low)
        limited = limited or any(e.get("type") == "RATE_LIMITED" for e in errors)
        # Partial data is usable; a response of only nulls is only usable when the
        # errors all say "not found".
        if isinstance(data, dict) and not limited and (
                any(v is not None for k, v in data.items() if k != "rateLimit")
                or all(e.get("type") == "NOT_FOUND" for e in errors) and (errors or code == 0)):
            return data, errors
        if limited:
            kind = "rate"
        elif code == 124 or any(s in low for s in ("502", "503", "504", "timeout", "timed out",
                                                   "something went wrong")):
            kind = "transient"
        else:
            kind = "error"
        raise GhError(f"GitHub query failed: {scrub(messages, list(env.values()))}", kind)
