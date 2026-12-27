import json
import os
from pathlib import Path

import pytest
from conftest import git, make_repo

from one_ring import config
from one_ring.cli import main
from one_ring.core import OneRing


def out_json(capsys, *argv):
    assert main(list(argv)) == 0
    return json.loads(capsys.readouterr().out)


def test_commands_text_and_json(root, capsys):
    repo = make_repo(root / "app")
    git(repo, "checkout", "-qb", "topic")
    git(repo, "commit", "-qm", "[bold]not markup[/]\x1b[31m", "--allow-empty")
    (repo / "x").write_text("x")

    assert out_json(capsys, "scan", str(root), "--json")["repos"] == 1
    assert out_json(capsys, "--json", "repos")[0]["unpushed"] == 2
    assert out_json(capsys, "summary", "--json")["repos_dirty"] == 1
    assert out_json(capsys, "show", "app", "--json")["worktrees"][0]["dirty"] == 1
    assert [b["name"] for b in out_json(capsys, "branches", "--unmerged", "--json")] == ["topic"]
    assert out_json(capsys, "branches", "--merged", "--json") == []
    assert len(out_json(capsys, "worktrees", "--dirty", "--json")) == 1
    assert len(out_json(capsys, "unpushed", "--json")) == 2
    for argv in (["repos"], ["show", "app"], ["branches"], ["worktrees"], ["unpushed"],
                 ["summary"], ["config"]):
        assert main(argv) == 0
    text = capsys.readouterr().out
    assert "\x1b" not in text


def test_unknown_repo_and_disabled_actions(capsys):
    assert main(["show", "nothing"]) == 2
    for name in ("delete-merged", "prune-worktrees", "plane-post"):
        assert main(["action", name]) == 3
    assert "disabled" in capsys.readouterr().err


def test_default_config_and_init(isolated):
    cfg = config.load()
    assert cfg.directories == () and not cfg.enrich_command
    assert cfg.roots() == [Path.cwd()]
    assert cfg.github.users == () and cfg.github.extra_owners == ()
    assert main(["config", "init"]) == 0
    assert config.config_path().is_relative_to(isolated)
    assert config.load() == cfg
    assert main(["config", "init"]) == 1


def test_example_config_matches_template():
    example = Path(__file__).resolve().parents[1] / "config.example.toml"
    assert example.read_text() == config.TEMPLATE


def test_config_file_drives_scan(isolated):
    make_repo(isolated / "work" / "a")
    make_repo(isolated / "work" / "skipme" / "b")
    path = config.config_path()
    path.parent.mkdir(parents=True)
    path.write_text('[sources]\ndirectories=["~/work"]\n[scan]\nignore_extra=["skipme"]\n'
                    '[github]\nusers=["someone"]\n')
    ring = OneRing()
    assert ring.config.github.users == ("someone",)
    assert ring.scan().repos == 1
    assert ring.db_path.is_relative_to(isolated)
    assert ring.db_path.stat().st_mode & 0o077 == 0
    path.write_text("[sources]\nwhole_home = true\ndirectories = []\n")
    assert OneRing().scan().repos == 2


def test_bad_config(capsys):
    path = config.config_path()
    path.parent.mkdir(parents=True)
    path.write_text("[sources]\ndirectories = 'x'\n")
    assert main(["repos"]) == 2


@pytest.mark.parametrize("payload,warns", [("ok", False), ("garbage", True)])
def test_enrich_command_is_optional(tmp_path, root, monkeypatch, payload, warns):
    repo = make_repo(root / "r")
    body = (json.dumps([{"path": str(repo), "status": "building", "next_step": "test it"}])
            if payload == "ok" else "not json")
    fake = tmp_path / "bin" / "enricher"
    fake.parent.mkdir()
    fake.write_text(f"#!/bin/sh\ncat <<'END'\n{body}\nEND\n")
    fake.chmod(0o755)
    path = config.config_path()
    path.parent.mkdir(parents=True)
    path.write_text(f'[integrations]\nenrich_command = ["{fake}"]\n')
    ring = OneRing()
    result = ring.scan([root])
    assert bool(result.errors) == warns and result.repos == 1
    assert ring.repo("r").next_step == ("" if warns else "test it")
