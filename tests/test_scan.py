import os
import shutil

from conftest import commit, git, make_repo


def branches(repo):
    return {b.name: b for b in repo.branches}


def cloned(tmp_path, root, commits=1):
    seed = make_repo(tmp_path / "seed", commits)
    remote = tmp_path / "remote.git"
    git(tmp_path, "clone", "-q", "--bare", str(seed), str(remote))
    git(tmp_path, "clone", "-q", str(remote), str(root / "app"))
    return root / "app"


def test_branches_upstream_merged_and_unpushed(tmp_path, root, ring):
    repo = cloned(tmp_path, root, 2)
    git(repo, "branch", "merged-one")
    git(repo, "checkout", "-qb", "local-only")
    commit(repo, "a")
    commit(repo, "b")
    git(repo, "checkout", "-qb", "pushed", "main")
    commit(repo, "c")
    git(repo, "push", "-qu", "origin", "pushed")
    commit(repo, "d")
    git(repo, "checkout", "-q", "main")
    commit(repo, "e")

    ring.scan([root])
    found = ring.repo("app")
    got = branches(found)
    assert found.default_branch == "main"
    assert got["merged-one"].merged and got["merged-one"].unpushed == 0
    assert got["merged-one"].base_behind == 1
    local = got["local-only"]
    assert (local.upstream, local.unpushed, local.merged, local.base_ahead) == ("", 2, False, 2)
    pushed = got["pushed"]
    assert (pushed.upstream, pushed.ahead, pushed.unpushed) == ("origin/pushed", 1, 1)
    assert got["main"].is_default and got["main"].unpushed == 1
    assert found.unpushed == 4  # a, b, d, e
    assert got["main"].worktree == found.path


def test_gone_upstream(tmp_path, root, ring):
    repo = cloned(tmp_path, root)
    git(repo, "checkout", "-qb", "topic")
    commit(repo, "a")
    git(repo, "push", "-qu", "origin", "topic")
    git(repo, "push", "-q", "origin", "--delete", "topic")
    ring.scan([root])
    topic = branches(ring.repo("app"))["topic"]
    assert topic.upstream_gone and topic.unpushed == 1


def test_dirty_counts_and_stash(root, ring):
    repo = make_repo(root / "r", 3)
    (repo / "f0").write_text("stashed\n")
    git(repo, "stash", "-q")
    (repo / "f0").write_text("changed\n")
    git(repo, "mv", "f1", "renamed file")
    (repo / "new").write_text("n\n")
    ring.scan([root])
    found = ring.repo("r")
    wt = found.worktrees[0]
    assert (wt.staged, wt.modified, wt.untracked, found.dirty) == (1, 1, 1, 3)
    assert found.stashes == 1
    assert found.remotes == 0 and found.unpushed == 3


def test_linked_and_missing_worktrees_are_one_repo(root, tmp_path, ring):
    repo = make_repo(root / "main-repo")
    git(repo, "worktree", "add", "-qb", "feature", str(root / "feature-wt"))
    git(repo, "worktree", "add", "-q", "--detach", str(root / "detached-wt"))
    commit(root / "detached-wt", "loose")
    git(repo, "worktree", "add", "-qb", "gone", str(tmp_path / "gone-wt"))
    shutil.rmtree(tmp_path / "gone-wt")
    (root / "feature-wt" / "dirt").write_text("x")

    result = ring.scan([root])
    assert result.repos == 1 and not result.errors
    found = ring.repo("main-repo")
    by_name = {w.path.rsplit("/", 1)[1]: w for w in found.worktrees}
    assert by_name["main-repo"].is_main and not by_name["main-repo"].dirty
    assert by_name["feature-wt"].untracked == 1
    assert by_name["detached-wt"].detached and by_name["detached-wt"].unpushed == 2
    assert by_name["gone-wt"].missing and by_name["gone-wt"].prunable
    assert found.unpushed == 2
    assert any(row["branch"].startswith("(detached") for row in ring.unpushed())
    assert ring.repo(str(root / "feature-wt")).name == "main-repo"


def test_repo_seen_only_through_a_linked_worktree(root, tmp_path, ring):
    repo = make_repo(tmp_path / "outside" / "home-repo")
    git(repo, "worktree", "add", "-qb", "feature", str(root / "wt"))
    ring.scan([root])
    assert [r.path for r in ring.repos()] == [str(repo)]


def test_bare_empty_detached_and_submodule(tmp_path, root, ring):
    seed = make_repo(tmp_path / "seed")
    git(tmp_path, "clone", "-q", "--bare", str(seed), str(root / "bare.git"))
    (root / "empty").mkdir()
    git(root / "empty", "init", "-q")
    (root / "empty" / "u").write_text("u")
    detached = make_repo(root / "detached", 2)
    git(detached, "checkout", "-q", "--detach", "HEAD~1")
    top = make_repo(root / "top")
    git(top, "submodule", "add", "-q", str(seed), "lib")
    git(top, "commit", "-qm", "sub")

    result = ring.scan([root])
    assert not result.errors
    got = {r.name: r for r in ring.repos()}
    assert got["bare.git"].kind == "bare" and not got["bare.git"].worktrees
    assert got["empty"].empty and got["empty"].dirty == 1 and not got["empty"].errors
    assert got["detached"].detached and got["detached"].worktrees[0].detached
    assert got["lib"].kind == "submodule" and got["lib"].path == str(top / "lib")
    assert got["lib"].worktrees[0].path == str(top / "lib")
    assert not got["lib"].errors and not got["top"].errors


def test_ignored_hidden_broken_and_permission(root, ring):
    make_repo(root / "node_modules" / "dep")
    make_repo(root / "vendor" / "dep2")
    make_repo(root / ".hidden" / "h")
    make_repo(root / "ok")
    make_repo(root / "outer")
    (root / "outer" / "broken" / ".git").mkdir(parents=True)
    locked = root / "locked"
    locked.mkdir()
    locked.chmod(0)
    try:
        result = ring.scan([root])
    finally:
        locked.chmod(0o700)
    assert sorted(r.name for r in ring.repos()) == ["ok", "outer"]
    failed = {e["path"] for e in result.errors}
    assert str(root / "outer" / "broken" / ".git") in failed  # not mistaken for its parent
    if os.geteuid() != 0:
        assert str(locked) in failed


def test_hidden_repos_and_agent_worktrees_are_found(root, ring):
    make_repo(root / "group" / ".github")
    repo = make_repo(root / "app")
    make_repo(root / "app" / ".claude" / "skills" / "vendored")
    orphan = root / "app" / ".claude" / "worktrees" / "orphan"
    orphan.mkdir(parents=True)
    (orphan / ".git").write_text(f"gitdir: {repo}-moved/.git/worktrees/orphan\n")
    result = ring.scan([root])
    assert sorted(r.name for r in ring.repos()) == [".github", "app"]
    assert [e["path"] for e in result.errors] == [str(orphan / ".git")]


def test_deleted_repos_leave_the_index_but_other_sources_stay(tmp_path, root, ring):
    make_repo(root / "a")
    make_repo(root / "b")
    other = tmp_path / "other"
    make_repo(other / "c")
    ring.scan([root])
    ring.scan([other])
    shutil.rmtree(root / "b")
    assert ring.scan([root]).removed == 1
    assert sorted(r.name for r in ring.repos()) == ["a", "c"]


def test_missing_root_reports_an_error(tmp_path, ring):
    result = ring.scan([tmp_path / "nope"])
    assert result.roots == [] and result.errors
