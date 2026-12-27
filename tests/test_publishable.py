import subprocess
import sys
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "check_publishable.py"


def test_flags_private_history(tmp_path):
    def git(*args, email="1+a@users.noreply.github.com"):
        subprocess.run(["git", "-C", str(tmp_path), *args], check=True, capture_output=True,
                       env={"PATH": "/usr/bin:/bin", "GIT_AUTHOR_NAME": "a",
                            "GIT_AUTHOR_EMAIL": email, "GIT_COMMITTER_NAME": "a",
                            "GIT_COMMITTER_EMAIL": email})

    def check(*args):
        return subprocess.run([sys.executable, str(SCRIPT), *args], cwd=tmp_path,
                              capture_output=True, text=True)

    git("init", "-q")
    (tmp_path / "f").write_text("fine\n")
    git("add", "f")
    git("commit", "-qm", "ok")
    assert check().returncode == 0
    # built at runtime so this file does not trip the check itself
    (tmp_path / "f").write_text("/".join(["", "home", "someone", "x"]) + "\n")
    git("commit", "-qam", "bad", email="a@example.com")
    out = check()
    assert out.returncode == 1 and "home" in out.stdout and "a@example.com" in out.stdout
