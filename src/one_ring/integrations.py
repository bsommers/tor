"""Optional enrichment from a command of your choosing. Never required, never fatal."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

from .model import Repo
from .scanner import clean


def annotate(repos: list[Repo], command: tuple[str, ...]) -> str:
    """Attach status / next step by path. Returns a warning or ''.

    The command must print a JSON list of {"path", "status", "next_step"}.
    """
    if not command:
        return "no enrich_command configured; skipped"
    argv = [str(Path(command[0]).expanduser()), *command[1:]]
    try:
        proc = subprocess.run(argv, capture_output=True, text=True, timeout=60,
                              stdin=subprocess.DEVNULL)
        if proc.returncode != 0:
            return f"enrich command exited {proc.returncode}; skipped"
        projects = {str(Path(p["path"]).resolve()): p for p in json.loads(proc.stdout)}
    except (OSError, subprocess.TimeoutExpired, ValueError, KeyError, TypeError) as exc:
        return f"enrich command unusable ({type(exc).__name__}); skipped"
    for repo in repos:
        if project := projects.get(repo.path):
            repo.status_note = clean(str(project.get("status") or ""))[:300]
            repo.next_step = clean(str(project.get("next_step") or ""))[:300]
    return ""
