#!/usr/bin/env python3
"""Check all git history for things that must not be published.

Usage: scripts/check_publishable.py [TERMS_FILE]
TERMS_FILE (keep it outside the repo) lists private words, one per line.
Fails on home-directory paths, non-noreply commit emails and any listed term.
"""

import re
import subprocess
import sys
from pathlib import Path

HOME_PATH = r"(/home/|/Users/|[A-Z]:\\Users\\)[A-Za-z0-9_]"


def git(*args: str) -> str:
    return subprocess.run(["git", *args], capture_output=True, text=True,
                          errors="replace").stdout


def problems(terms: list[str]) -> list[str]:
    found = set()
    for email in git("log", "--all", "--format=%ae%n%ce").split():
        if not email.endswith("@users.noreply.github.com"):
            found.add(f"commit email: {email}")
    pattern = "|".join([HOME_PATH, *map(re.escape, terms)])
    for line in git("log", "--all", "--format=%H %B").splitlines():
        if re.search(pattern, line, re.IGNORECASE):
            found.add(f"commit message: {line}")
    for rev in git("rev-list", "--all").split():
        for hit in git("grep", "-IinE", pattern, rev).splitlines():
            found.add(hit.split(":", 1)[1])
    return sorted(found)


if __name__ == "__main__":
    words = Path(sys.argv[1]).read_text().split() if len(sys.argv) > 1 else []
    result = problems(words)
    print("\n".join(result) or "clean")
    sys.exit(bool(result))
