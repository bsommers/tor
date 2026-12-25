"""Parse git remote URLs. Pure functions; nothing is run."""

from __future__ import annotations

import re
from urllib.parse import urlsplit

GITHUB = "github.com"
_GITHUB_HOSTS = (GITHUB, "www.github.com", "ssh.github.com")
_PART = re.compile(r"[A-Za-z0-9_.-]+")
_SCP = re.compile(r"(?:[^@/:]+@)?([^/:]{2,}):(?!//)(.+)")


def apply_insteadof(url: str, config: list[tuple[str, str, str]]) -> str:
    """Rewrite ``url`` with git's ``url.<base>.insteadOf`` settings (longest match wins)."""
    best, base = "", ""
    for _, key, value in config:
        if key.startswith("url.") and key.endswith(".insteadof") and value:
            if url.startswith(value) and len(value) > len(best):
                best, base = value, key[len("url."):-len(".insteadof")]
    return base + url[len(best):] if best else url


def parse_remote(url: str, host_aliases: tuple[str, ...] = ()) -> tuple[str, str, str]:
    """(host, owner, name), or ('', '', '') when the URL is not owner/name on a host."""
    host, path = "", ""
    if "://" in url:
        try:
            parts = urlsplit(url)
            if parts.scheme in ("http", "https", "ssh", "git", "git+ssh"):
                host, path = parts.hostname or "", parts.path
        except ValueError:
            pass
    elif match := _SCP.fullmatch(url):
        host, path = match.group(1), match.group(2)
    host = host.lower()
    if host in _GITHUB_HOSTS or host in (a.lower() for a in host_aliases):
        host = GITHUB
    pieces = path.strip("/").removesuffix(".git").split("/")
    if not host or len(pieces) != 2 or not all(
            _PART.fullmatch(p) and p not in (".", "..") for p in pieces):
        return "", "", ""
    return host, pieces[0], pieces[1]
