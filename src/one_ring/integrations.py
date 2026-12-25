"""Optional helpers from other local tools. Never required, never fatal."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

from .model import Repo
from .scanner import clean


def enricher_annotate(repos: list[Repo]) -> str:
    """Attach enricher status / next step by path. Returns a warning or ''."""
    exe = shutil.which("enricher")
    if not exe:
        return "enricher not on PATH; skipped"
    try:
        proc = subprocess.run([exe, "--json", "list", "--horizon", "all", "--top", "0"],
                              capture_output=True, text=True, timeout=60,
                              stdin=subprocess.DEVNULL)
        if proc.returncode != 0:
            return f"enricher exited {proc.returncode}; skipped"
        projects = {str(Path(p["path"]).resolve()): p for p in json.loads(proc.stdout)}
    except (OSError, subprocess.TimeoutExpired, ValueError, KeyError, TypeError) as exc:
        return f"enricher output unusable ({type(exc).__name__}); skipped"
    for repo in repos:
        if project := projects.get(repo.path):
            repo.status_note = clean(str(project.get("status") or ""))[:300]
            repo.next_step = clean(str(project.get("next_step") or ""))[:300]
    return ""
