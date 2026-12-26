"""The web interface in a real browser; skipped without Node and Chrome."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from conftest import make_repo

from one_ring import web_auth

NODE = shutil.which("node")
CHROME = shutil.which("google-chrome") or shutil.which("chromium")


@pytest.mark.skipif(not (NODE and CHROME), reason="needs node and Chrome")
def test_navigation_keeps_the_view_and_its_address(root, ring, tmp_path):
    make_repo(root / "alpha")
    ring.scan([root], enricher=False)
    server = subprocess.Popen([sys.executable, "-m", "one_ring", "serve", "--port", "0"],
                              stderr=subprocess.PIPE, text=True)
    try:
        port = re.search(r"127\.0\.0\.1:(\d+)", server.stderr.readline())[1]
        url = f"http://127.0.0.1:{port}/#code={web_auth.create_code()}"
        done = subprocess.run(
            [NODE, str(Path(__file__).with_name("webqa.mjs")), url, CHROME,
             str(tmp_path / "chrome")], capture_output=True, text=True, timeout=90, check=True)
        result = json.loads(done.stdout)
        assert result["skipKeepsView"]
        assert re.fullmatch(r"\?id=[0-9a-f]{12}", result["repoQuery"])
    finally:
        server.terminate()
        server.wait(timeout=10)
