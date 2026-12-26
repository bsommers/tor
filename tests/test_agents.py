"""Agent session readers, mapping and the activity queue. All data is made up."""

import hashlib
import json
import sqlite3

import pytest
from conftest import git, make_repo

from one_ring import activity, agents
from one_ring.cli import main
from one_ring.core import OneRing

SECRET = "PRIVATE-PROMPT-TEXT"
T0 = 1_900_000_000  # later than any commit made by these tests


def iso(ts):
    from datetime import datetime, timezone
    return datetime.fromtimestamp(ts, timezone.utc).isoformat().replace("+00:00", "Z")


def write(path, *objects):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(o) + "\n" for o in objects))
    return path


def database(path, script, *inserts, wal=False):
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path)
    if wal:
        db.execute("PRAGMA journal_mode = WAL")
    db.executescript(script)
    for sql, row in inserts:
        db.execute(sql, row)
    db.commit()
    db.close()


def turn(cwd, ts, branch=None):
    out = {"type": "user", "cwd": str(cwd), "timestamp": iso(ts), "message": SECRET}
    return out | ({"gitBranch": branch} if branch is not None else {})


def claude_session(home, sid, cwd, start, end, branch="main", profile=".claude"):
    return write(home / profile / "projects" / "p" / f"{sid}.jsonl",
                 {"type": "mode", "sessionId": sid}, turn(cwd, start, branch),
                 turn(cwd, end, branch), {"type": "last-prompt", "lastPrompt": SECRET})


def every_agent(home, cwd):
    """One session per agent, T0 + n apart."""
    data = home / "data"
    claude_session(home, "c-1", cwd, T0, T0 + 100)
    database(
        home / ".codex" / "state_5.sqlite",
        "CREATE TABLE threads (id, cwd, git_branch, created_at, updated_at, created_at_ms,"
        " updated_at_ms, thread_source, source, title, first_user_message);"
        "CREATE TABLE thread_spawn_edges (parent_thread_id, child_thread_id);",
        ("INSERT INTO threads VALUES (?,?,?,0,0,?,?,'user','cli',?,?)",
         ("x-1", str(cwd), "dev", T0 * 1000, (T0 + 200) * 1000, SECRET, SECRET)))
    database(
        home / ".gemini" / "antigravity-cli" / "conversation_summaries.db",
        "CREATE TABLE conversation_summaries (conversation_id, last_modified_time,"
        " parent_conversation_id, workspace_uris, title, preview);",
        ("INSERT INTO conversation_summaries VALUES (?,?,'',?,?,?)",
         ("a-1", iso(T0 + 300), json.dumps([cwd.as_uri()]), SECRET, SECRET)), wal=True)
    write(home / ".gemini/antigravity-cli/brain/a-1/.system_generated/logs/transcript.jsonl",
          {"created_at": iso(T0 + 1), "content": SECRET})
    chat = home / ".cursor" / "chats" / hashlib.md5(str(cwd).encode()).hexdigest() / "u-1"
    meta = json.dumps({"agentId": "u-1", "createdAt": T0 * 1000, "name": SECRET,
                       "blobEncryptionKey": SECRET}).encode().hex()
    database(chat / "store.db", "CREATE TABLE meta (key, value);",
             ("INSERT INTO meta VALUES ('0', ?)", (meta,)))
    write(home / ".grok/sessions/enc/g-1/summary.json", {
        "info": {"id": "g-1", "cwd": str(cwd)}, "head_branch": "main", "created_at": iso(T0),
        "last_active_at": iso(T0 + 500), "session_summary": SECRET})
    database(
        data / "opencode" / "opencode.db",
        "CREATE TABLE session (id, parent_id, directory, time_created, time_updated, title);"
        "CREATE TABLE session_v2 (id, parent_id, directory, time_created, time_updated);"
        "CREATE TABLE credential (value); CREATE TABLE env_secret (value);",
        ("INSERT INTO session VALUES ('o-1', NULL, ?, ?, ?, ?)",
         (str(cwd), T0 * 1000, (T0 + 1) * 1000, SECRET)),
        ("INSERT INTO session_v2 VALUES ('o-1', NULL, ?, ?, ?)",
         (str(cwd), T0 * 1000, (T0 + 600) * 1000)),
        ("INSERT INTO credential VALUES (?)", (SECRET,)))
    write(home / ".pi/agent/sessions/--p--/t_p-1.jsonl",
          {"type": "session", "id": "p-1", "cwd": str(cwd), "timestamp": iso(T0)},
          {"type": "message", "timestamp": iso(T0 + 700), "message": SECRET})
    marker = home / ".gemini/tmp/proj/.project_root"
    marker.parent.mkdir(parents=True)
    marker.write_text(str(cwd))
    (marker.parent / "chats").mkdir()
    (marker.parent / "chats" / "session-1.json").write_text(json.dumps({
        "sessionId": "m-1", "startTime": iso(T0), "lastUpdated": iso(T0 + 800),
        "messages": [{"content": SECRET}]}))
    write(home / ".qwen/projects/p/chats/q-1.jsonl", turn(cwd, T0), turn(cwd, T0 + 900))


@pytest.fixture
def repo(root):
    return make_repo(root / "app")


@pytest.fixture
def scanned(isolated, root, repo, ring):
    every_agent(isolated, repo)
    ring.scan([root])
    result = ring.index_agents()
    assert result.errors == []
    return ring


def by_agent(ring, **kw):
    return {e["agent"]: e for e in ring.activity(limit=0, **kw)}


def test_every_agent_is_read_and_mapped(scanned, repo):
    found = by_agent(scanned)
    assert set(found) == set(agents.AGENTS)
    for entry in found.values():
        assert entry["repo"] == "app" and entry["repo_path"] == str(repo), entry
        assert entry["branch"] and entry["start_ts"] and entry["link"]
    assert found["codex"]["branch"] == "dev" and found["codex"]["branch_source"] == "recorded"
    assert found["pi"]["branch"] == "main" and found["pi"]["branch_source"] == "inferred"
    assert found["opencode"]["end_ts"] == T0 + 600  # the newer of the two tables
    assert found["agy"]["start_ts"] == T0 + 1
    assert found["cursor"]["cwd"] == str(repo)  # recovered from the folder's hash
    assert found["claude"]["resume"] == "claude --resume c-1"


def test_no_conversation_text_or_secret_reaches_the_index(scanned, capsys):
    main(["activity", "--all", "--json"])
    main(["agents", "--json"])
    assert SECRET not in capsys.readouterr().out
    for path in scanned.db_path.parent.glob("index.db*"):
        assert SECRET.encode() not in path.read_bytes()


def test_session_stores_are_not_modified(isolated, root, repo, ring):
    every_agent(isolated, repo)

    def snapshot():
        return {str(p): (p.stat().st_mtime_ns, p.stat().st_size)
                for d in (".claude", ".codex", ".gemini", ".cursor", ".grok", ".pi", ".qwen",
                          "data/opencode")
                for p in (isolated / d).rglob("*") if p.is_file()}

    before = snapshot()
    ring.scan([root])
    ring.index_agents()
    assert snapshot() == before  # no -wal or -shm files appear either


def test_newest_n_then_sorted_by_column(scanned):
    newest = [e["agent"] for e in scanned.activity(limit=3)]
    assert newest == ["qwen", "gemini", "pi"]
    assert [e["agent"] for e in scanned.activity(limit=3, sort="agent")] == [
        "gemini", "pi", "qwen"]
    assert [e["agent"] for e in scanned.activity(limit=3, sort="agent", reverse=True)] == [
        "qwen", "pi", "gemini"]
    assert [e["agent"] for e in scanned.activity(limit=3, reverse=True)] == [
        "pi", "gemini", "qwen"]
    assert len(scanned.activity(limit=0)) == len(agents.AGENTS)
    for column in activity.SORTS:
        assert len(scanned.activity(limit=4, sort=column)) == 4
    with pytest.raises(ValueError):
        scanned.activity(sort="nope")


def test_cli(scanned, capsys):
    assert main(["activity", "-n", "2", "--sort", "agent", "--json"]) == 0
    assert [e["agent"] for e in json.loads(capsys.readouterr().out)] == ["gemini", "qwen"]
    for argv in (["activity"], ["activity", "--all", "--links", "--refresh"], ["agents"],
                 ["activity", "--agent", "pi", "--branch", "ma", "--repo", "app"]):
        assert main(argv) == 0
    with pytest.raises(SystemExit):
        main(["activity", "-n", "-1"])


def test_unmapped_sessions_are_shown(isolated, tmp_path, ring):
    plain = tmp_path / "notes"
    plain.mkdir()
    claude_session(isolated, "n-1", plain, T0, T0 + 1, branch="HEAD")
    claude_session(isolated, "n-2", tmp_path / "deleted", T0, T0 + 2)
    ring.index_agents()
    entries = ring.activity(unmapped=True)
    assert [(e["session_id"], e["repo"], e["cwd"]) for e in entries] == [
        ("n-2", "", str(tmp_path / "deleted")), ("n-1", "", str(plain))]
    assert entries[1]["branch"] == ""
    assert ring.agent_summary()[0]["unmapped"] == 2


def test_worktrees_and_reflog_inference(isolated, root, repo, ring):
    linked = root / "app-wt"
    git(repo, "worktree", "add", "-qb", "side", str(linked))
    (linked / "sub").mkdir()
    claude_session(isolated, "w-1", linked / "sub", T0, T0 + 1, branch=None)
    claude_session(isolated, "w-2", repo / ".claude/worktrees/gone", T0, T0 + 2)
    ring.scan([root])
    ring.index_agents()
    found = {e["session_id"]: e for e in ring.activity()}
    assert (found["w-1"]["repo"], found["w-1"]["branch"], found["w-1"]["branch_source"]) == (
        "app", "side", "inferred")
    assert found["w-2"]["repo_path"] == str(repo)  # a removed agent worktree
    assert found["w-2"]["mapping"] == "index"


def test_branch_at():
    log = [(10, "commit (initial): x"), (20, "checkout: moving from main to a"),
           (40, "checkout: moving from a to " + "0" * 40)]
    assert activity.branch_at(log, "", 5) == ""
    assert activity.branch_at(log, "", 15) == "main"
    assert activity.branch_at(log, "", 30) == "a"
    assert activity.branch_at(log, "", 50) == ""      # detached
    assert activity.branch_at(log[:1], "trunk", 30) == "trunk"


def test_subagents_fold_into_their_parent(isolated, repo, ring):
    claude_session(isolated, "s-1", repo, T0, T0 + 10, profile=".claude-work")
    write(isolated / ".claude-work/projects/p/s-1/subagents/agent-7.jsonl",
          turn(repo, T0, "x"), turn(repo, T0 + 99, "x"))
    ring.index_agents()
    (entry,) = ring.activity()
    assert (entry["session_id"], entry["subagents"], entry["end_ts"]) == ("s-1", 1, T0 + 99)
    assert entry["resume"] == "CLAUDE_CONFIG_DIR=~/.claude-work claude --resume s-1"
    child, parent = ring.activity(subagents=True)
    assert (child["session_id"], child["parent"]) == ("s-1:agent-7", "s-1")
    assert parent["parent"] == ""


def test_only_changed_files_are_read_again(isolated, repo, ring, monkeypatch):
    path = claude_session(isolated, "i-1", repo, T0, T0 + 1)
    claude_session(isolated, "i-2", repo, T0, T0 + 2)
    ring.index_agents()
    read = []
    real = agents._transcript
    monkeypatch.setattr(agents, "_transcript", lambda p, *a: read.append(p) or real(p, *a))
    with path.open("a") as handle:
        handle.write(json.dumps(turn(repo, T0 + 50, "main")) + "\n")
    ring.index_agents()
    assert read == [path]
    assert ring.activity()[0]["end_ts"] == T0 + 50
    path.unlink()
    ring.index_agents()
    assert [e["session_id"] for e in ring.activity()] == ["i-2"]


def test_bad_stores_and_hostile_values(isolated, tmp_path, ring):
    database(isolated / ".codex/state_5.sqlite",
             "CREATE TABLE threads (id, cwd, git_branch, created_at, updated_at,"
             " created_at_ms, updated_at_ms, thread_source, source);",
             ("INSERT INTO threads VALUES (?,?,?,0,0,1,?,'', '')",
              ("$(boom)", "relative\x1b[2J", "b\u202e", 2**62)))
    bad = isolated / ".grok/sessions/e/u/summary.json"
    bad.parent.mkdir(parents=True)
    bad.write_text("{" * 100_000)
    fifo = isolated / ".claude/projects/p/f.jsonl"
    fifo.parent.mkdir(parents=True)
    __import__("os").mkfifo(fifo)
    result = OneRing().index_agents()
    assert {e["agent"] for e in result.errors} == {"grok", "claude"}
    (entry,) = OneRing().activity()
    assert entry["cwd"] == "relative?[2J" and entry["branch"] == "b?" and entry["end_ts"] == 0
    assert entry["resume"] == ""

    # a store that stops being readable keeps its last records
    (isolated / ".codex/state_5.sqlite").write_bytes(b"not a database" * 100)
    result = OneRing().index_agents()
    assert "codex" in {e["agent"] for e in result.errors}
    assert [e["agent"] for e in OneRing().activity()] == ["codex"]


def test_an_older_index_keeps_its_github_cache(ring):
    ring.repos()
    with sqlite3.connect(ring.db_path) as db:
        db.execute("DROP TABLE agent_session")
        db.execute("INSERT INTO gh_alias VALUES ('a/b', 'c/d')")
        db.execute("PRAGMA user_version = 3")
    assert ring.activity() == []
    with sqlite3.connect(ring.db_path) as db:
        assert db.execute("SELECT count(*) FROM gh_alias").fetchone()[0] == 1
