"""Command line. Formatting only; all behaviour lives in core."""

from __future__ import annotations

import argparse
import json
import socket
import sys
import webbrowser
import time
from dataclasses import asdict
from pathlib import Path

from rich.console import Console
from rich.table import Table
from rich.text import Text

from . import __version__, actions
from . import config as config_mod
from .activity import SORTS as ACTIVITY_SORTS
from .agents import AGENTS
from .core import REPO_SORTS, LookupFailed, OneRing, repo_dict
from .gh import GhError

EXIT_USAGE, EXIT_DISABLED = 2, 3
DEFAULT_PORT = 47821  # the same as api.DEFAULT_PORT


def age(ts: int) -> str:
    if ts <= 0:
        return "-"
    seconds = max(0, int(time.time()) - ts)
    for size, unit in ((31536000, "y"), (86400, "d"), (3600, "h"), (60, "m")):
        if seconds >= size:
            return f"{seconds // size}{unit}"
    return f"{seconds}s"


def short(path: str) -> str:
    home = str(Path.home())
    return "~" + path[len(home):] if path == home or path.startswith(home + "/") else path


def table(console: Console, columns: list[str], rows: list[list], empty: str) -> None:
    if not rows:
        console.print(Text(empty))
        return
    grid = Table(box=None, pad_edge=False, header_style="bold")
    for column in columns:
        grid.add_column(column, overflow="fold")
    for row in rows:
        # Text() so repo-controlled strings are never read as Rich markup.
        grid.add_row(*(Text(str(cell)) for cell in row))
    console.print(grid)


ACTIVITY_COLUMNS = ["last", "agent", "repo", "branch", "session", "started", "took"]


def span(seconds: int) -> str:
    for size, unit in ((86400, "d"), (3600, "h"), (60, "m")):
        if seconds >= size:
            return f"{seconds // size}{unit}"
    return f"{seconds}s" if seconds else "-"


def _activity_rows(entries):
    return [[age(e["end_ts"]), e["agent"] + (" (sub)" if e["parent"] else ""),
             e["repo"] or f"(unmapped) {short(e['cwd'])}".rstrip(),
             e["branch"] + (" (inferred)" if e["branch_source"] == "inferred" else ""),
             e["session_id"] + (f" +{e['subagents']}" if e["subagents"] else ""),
             age(e["start_ts"]), span(e["duration"])] for e in entries]


def run_agents(args, ring: OneRing, console: Console, emit) -> int:
    if args.command == "agents":
        rows = ring.agent_summary()
        emit(rows, lambda: table(
            console, ["agent", "sessions", "subagents", "mapped", "unmapped", "br rec",
                      "br inf", "latest"],
            [[r["agent"], r["sessions"], r["subagents"], r["mapped"], r["unmapped"],
              r["branch_recorded"], r["branch_inferred"], age(r["latest_ts"])]
             for r in rows], "no agents"))
        return 0
    if args.refresh:
        ring.index_agents()
    entries = ring.activity(
        limit=0 if args.all else args.limit, sort=args.sort, reverse=args.reverse,
        agent=args.agent, repo=args.repo, branch=args.branch, unmapped=args.unmapped,
        subagents=args.subagents)

    def render():
        columns, rows = ACTIVITY_COLUMNS, _activity_rows(entries)
        if args.links:
            columns = [*columns, "resume", "link"]
            rows = [[*r, e["resume"], short(e["link"])] for r, e in zip(rows, entries)]
        table(console, columns, rows, "no agent sessions (run: one-ring scan)")
    emit(entries, render)
    return 0


def _limit(value: str) -> int:
    number = int(value)
    if number < 0:
        raise argparse.ArgumentTypeError("must be 0 (all) or more")
    return number


REPO_COLUMNS = ["repo", "head", "dirty", "unpushed", "br", "wt", "age", "flags", "path"]
BRANCH_COLUMNS = ["repo", "branch", "age", "unpushed", "upstream", "up +/-",
                  "base +/-", "merged", "github", "subject"]
WORKTREE_COLUMNS = ["repo", "head", "kind", "staged", "mod", "untracked", "conflict",
                    "flags", "path"]


def _repo_rows(repos):
    return [[r.name, r.head_branch or "(detached)", r.dirty or "", r.unpushed or "",
             len(r.branches), len(r.worktrees), age(r.last_commit_ts),
             " ".join(filter(None, [r.kind if r.kind != "normal" else "",
                                    "empty" if r.empty else "",
                                    "no-remote" if not r.remotes else "",
                                    f"stash:{r.stashes}" if r.stashes else "",
                                    "ERR" if r.errors else ""])),
             short(r.path)] for r in repos]


def _branch_rows(rows):
    return [[b["repo"], b["name"], age(b["last_commit_ts"]), b["unpushed"] or "",
             (b["upstream"] + (" (gone)" if b["upstream_gone"] else "")) or "-",
             f"+{b['ahead']}/-{b['behind']}" if b["upstream"] and not b["upstream_gone"] else "",
             f"+{b['base_ahead']}/-{b['base_behind']}" if b["base"] else "",
             "default" if b["is_default"] else ("yes" if b["merged"] else ""),
             _state(b["github"]) if b["github"] else "",
             b["subject"][:60]] for b in rows]


def _state(link: dict) -> str:
    if link["state"] in ("ahead", "behind", "diverged"):
        counts = [f"+{link['ahead']}" if link["ahead"] else "",
                  f"-{link['behind']}" if link["behind"] else ""]
        return f"{link['state']} {'/'.join(filter(None, counts))}"
    return "" if link["state"] == "unknown" else link["state"]


def _local(entries: list[dict]) -> str:
    return ", ".join(
        f"{Path(e['path']).name}:{e['branch']}"
        + ("" if e.get("at_head", True) else " (not at PR head)")
        + (f" ({_state(e)})" if e.get("state") else "") for e in entries)


def run_github(args, ring: OneRing, console: Console, emit) -> int:
    if args.command == "sync":
        def progress(message: str) -> None:
            if not getattr(args, "json", False):
                print(f"  {message}...", file=sys.stderr)

        result = ring.sync(full=args.full, owners=tuple(args.owner), progress=progress)

        def render():
            table(console, ["owner", "kind", "account", "status", "repos", "error"],
                  [[o["owner"], o["kind"], o["account"], o["status"], o["repos"], o["error"]]
                   for o in result.owners], "no owners")
            print(f"{result.repos} repos listed; branches refreshed for "
                  f"{result.branch_repos} repos ({result.branches} branches); "
                  f"{result.pull_requests} open PRs; {result.queries} queries, "
                  f"cost {result.cost} points, {result.seconds}s")
            for rate in result.rate:
                print(f"  {rate['account']}: {rate['remaining']} points left")
            for warning in result.warnings:
                console.print(Text(f"  warning: {warning}"))
        emit(asdict(result), render)
        return 0 if any(o["status"] in ("ok", "partial") for o in result.owners) else 1

    synced = ring.owners()
    if args.command == "owners":
        emit(synced, lambda: table(
            console, ["owner", "kind", "account", "status", "repos", "age", "error"],
            [[o["owner"], o["kind"], o["account"], o["status"], o["repos"],
              age(o["synced_at"]), o["error"]] for o in synced],
            "GitHub not synced yet (run: one-ring sync)"))
        return 0
    if args.command == "prs":
        rows = ring.pull_requests(repo=args.repo, owner=args.owner, author=args.author,
                                  draft=args.draft, limit=args.limit)
        columns = ["repo", "#", "title", "state", "checks", "age", "local"]
        cells = [[p["repo"], p["number"], p["title"][:60],
                  "draft" if p["draft"] else p["review"].replace("_", " ") or "open",
                  p["checks"], age(p["updated_ts"]), _local(p["local_branches"])]
                 for p in rows]
        empty = "no open pull requests in the cache"
    elif args.command == "remote-branches":
        rows = ring.remote_branches(repo=args.repo, owner=args.owner,
                                    not_local=args.not_local, limit=args.limit)
        columns = ["repo", "branch", "age", "author", "default", "local"]
        cells = [[b["repo"], b["name"], age(b["committed_ts"]), b["author"],
                  "yes" if b["is_default"] else "",
                  _local(b["local_branches"]) or ("" if b["cloned"] else "not cloned")]
                 for b in rows]
        empty = "no remote branches in the cache"
    else:  # github-repos
        rows = ring.github_repos(match=args.match, owner=args.owner, uncloned=args.uncloned,
                                 cloned=args.cloned, limit=args.limit)
        columns = ["repo", "pushed", "br", "PRs", "flags", "clones"]
        cells = [[r["repo"], age(r["pushed_ts"]), r["branches"], r["open_prs"] or "",
                  " ".join(k for k in ("private", "fork", "archived") if r[k]),
                  ", ".join(short(p) for p in r["clones"])] for r in rows]
        empty = "no GitHub repos in the cache"

    def render():
        table(console, columns, cells, empty)
        ok = [o["synced_at"] for o in synced if o["synced_at"]]
        bad = [o["owner"] for o in synced if o["status"] != "ok"]
        note = (f"GitHub data is {age(max(ok))} to {age(min(ok))} old" if ok
                else "GitHub not synced yet (run: one-ring sync)")
        print(note + (f"; not ok: {', '.join(bad)}" if bad else ""), file=sys.stderr)
    emit(rows, render)
    return 0


def _worktree_rows(rows):
    return [[w["repo"], w["branch"] or f"(detached {w['head'][:8]})",
             "main" if w["is_main"] else "linked", w["staged"] or "", w["modified"] or "",
             w["untracked"] or "", w["conflicted"] or "",
             " ".join([k for k in ("locked", "prunable", "missing") if w[k]]
                      + (["ERR"] if w["error"] else [])),
             short(w["path"])] for w in rows]


def build_parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--json", action="store_true", default=argparse.SUPPRESS,
                        help="machine-readable output")
    parser = argparse.ArgumentParser(prog="one-ring", description=__doc__, parents=[common])
    parser.add_argument("--version", action="version", version=__version__)
    sub = parser.add_subparsers(dest="command", required=True)

    def add(name, help_):
        return sub.add_parser(name, help=help_, description=help_, parents=[common])

    p = add("scan", "scan sources and update the index (read-only on repos)")
    p.add_argument("paths", nargs="*", type=Path, help="default: configured sources")
    p.add_argument("--home", action="store_true", help="scan the whole home folder")
    p.add_argument("--enricher", action=argparse.BooleanOptionalAction, default=None,
                   help="attach status from the enricher tool")
    p.add_argument("--agents", action=argparse.BooleanOptionalAction, default=True,
                   help="also read AI agent session stores (default: yes)")
    add("summary", "totals over the index")
    p = add("activity", "latest AI agent sessions: repo, branch, times")
    group = p.add_mutually_exclusive_group()
    group.add_argument("-n", "--limit", type=_limit, default=25,
                       help="the newest N by last activity (default 25; 0 = all)")
    group.add_argument("--all", action="store_true")
    p.add_argument("--sort", choices=ACTIVITY_SORTS, default="time",
                   help="order of those N entries")
    p.add_argument("-r", "--reverse", action="store_true")
    p.add_argument("--agent", choices=AGENTS, default="")
    p.add_argument("--repo", default="", help="path substring")
    p.add_argument("--branch", default="", help="branch substring")
    p.add_argument("--unmapped", action="store_true", help="only sessions with no repo")
    p.add_argument("--subagents", action="store_true", help="list subagent sessions too")
    p.add_argument("--links", action="store_true", help="show resume command and file")
    p.add_argument("--refresh", action="store_true", help="re-read session stores first")
    add("agents", "session counts per agent")
    p = add("repos", "list repositories")
    p.add_argument("match", nargs="?", default="", help="path substring")
    p.add_argument("--dirty", action="store_true")
    p.add_argument("--unpushed", action="store_true")
    p.add_argument("--sort", choices=REPO_SORTS, default="activity")
    p.add_argument("-n", "--limit", type=int, default=0)
    p = add("show", "one repository in detail")
    p.add_argument("repo", help="name, path or path suffix")
    p = add("branches", "local branches, newest first")
    p.add_argument("repo", nargs="?", default="")
    p.add_argument("--unpushed", action="store_true")
    group = p.add_mutually_exclusive_group()
    group.add_argument("--merged", dest="merged", action="store_true", default=None)
    group.add_argument("--unmerged", dest="merged", action="store_false")
    p.add_argument("-n", "--limit", type=int, default=0)
    p = add("worktrees", "worktrees and their dirty state")
    p.add_argument("repo", nargs="?", default="")
    p.add_argument("--dirty", action="store_true")
    p.add_argument("--linked", action="store_true", help="only linked worktrees")
    add("unpushed", "work that no remote has")
    p = add("sync", "fetch repos, branches and open PRs from GitHub (read-only)")
    p.add_argument("--full", action="store_true", help="relist every repo's branches")
    p.add_argument("--owner", action="append", default=[], help="only this owner (repeatable)")
    add("owners", "GitHub users and orgs, with the result of the last sync")
    p = add("prs", "open pull requests, recently updated first")
    p.add_argument("repo", nargs="?", default="", help="owner/name, or a local repo")
    p.add_argument("--owner", default="")
    p.add_argument("--author", default="")
    group = p.add_mutually_exclusive_group()
    group.add_argument("--draft", dest="draft", action="store_true", default=None)
    group.add_argument("--ready", dest="draft", action="store_false")
    p.add_argument("-n", "--limit", type=int, default=0)
    p = add("remote-branches", "branches on GitHub, newest first")
    p.add_argument("repo", nargs="?", default="", help="owner/name, or a local repo")
    p.add_argument("--owner", default="")
    p.add_argument("--not-local", action="store_true",
                   help="of cloned repos, branches with no local counterpart")
    p.add_argument("-n", "--limit", type=int, default=0)
    p = add("github-repos", "repositories on GitHub and where they are cloned")
    p.add_argument("match", nargs="?", default="", help="owner/name substring")
    p.add_argument("--owner", default="")
    group = p.add_mutually_exclusive_group()
    group.add_argument("--uncloned", action="store_true", help="on GitHub only")
    group.add_argument("--cloned", action="store_true")
    p.add_argument("-n", "--limit", type=int, default=0)
    p = add("config", "show settings or write a starter config file")
    p.add_argument("action", choices=["show", "init"], nargs="?", default="show")
    add("mcp", "run the read-only MCP server on stdio")
    p = add("serve", "run the read-only HTTP API and MCP server on 127.0.0.1")
    p.add_argument("--port", type=int, default=DEFAULT_PORT, help=f"default {DEFAULT_PORT}")
    p = add("web", "print a one-time login link for the web interface of 'serve'")
    p.add_argument("--port", type=int, default=DEFAULT_PORT, help=f"default {DEFAULT_PORT}")
    p.add_argument("--open", action="store_true", help="also open it in the default browser")
    p = add("token", "the bearer token of the HTTP server")
    p.add_argument("action", choices=["show", "path", "rotate"], nargs="?", default="show")
    p = add("tui", "terminal interface (read-only)")
    p.add_argument("--theme", default="", help="mordor, fellowship, plain-light or plain-dark")
    p = add("action", "changing actions (all disabled)")
    p.add_argument("name", choices=list(actions.ACTIONS))
    return parser


def run_server(args, emit) -> int:
    # Imported here: the other commands do not need the server libraries.
    if args.command == "mcp":
        from . import mcp_server
        mcp_server.serve_stdio()
    elif args.command == "serve":
        from . import api
        api.serve(args.port)
    elif args.command == "web":
        from . import auth, web_auth
        auth.ensure()
        url = f"http://127.0.0.1:{args.port}/#code={web_auth.create_code()}"
        emit({"url": url, "expires_in": web_auth.CODE_TTL}, lambda: print(url))
        with socket.socket() as probe:
            probe.settimeout(1)
            if probe.connect_ex(("127.0.0.1", args.port)):
                print(f"nothing is listening on port {args.port}; start: one-ring serve",
                      file=sys.stderr)
        print(f"the link works once, for {web_auth.CODE_TTL // 60} minutes", file=sys.stderr)
        if args.open:
            webbrowser.open(url)
    else:
        from . import auth
        if args.action == "path":
            emit({"path": str(auth.token_path())}, lambda: print(auth.token_path()))
        else:
            token = auth.rotate() if args.action == "rotate" else auth.ensure()
            emit({"token": token}, lambda: print(token))
    return 0


def run(args, console: Console) -> int:
    as_json = getattr(args, "json", False)

    def emit(data, render):
        if as_json:
            print(json.dumps(data, indent=2))
        else:
            render()

    if args.command == "action":
        actions.ACTIONS[args.name]()  # always raises
    if args.command in ("mcp", "serve", "web", "token"):
        return run_server(args, emit)
    if args.command == "config" and args.action == "init":
        path = config_mod.config_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            with path.open("x", encoding="utf-8") as handle:
                handle.write(config_mod.TEMPLATE)
        except FileExistsError:
            print(f"not overwriting {path}", file=sys.stderr)
            return 1
        emit({"written": str(path)}, lambda: print(f"wrote {path}"))
        return 0

    if args.command == "tui":
        from .tui import run_tui  # imports Textual only when asked for
        run_tui(OneRing(readonly=True), theme=args.theme)  # never creates or migrates
        return 0
    ring = OneRing()
    if args.command == "config":
        data = {"config_file": str(config_mod.config_path()), "database": str(ring.db_path),
                **asdict(ring.config)}
        emit(data, lambda: table(console, ["setting", "value"],
                                 [[k, v] for k, v in data.items()], ""))
    elif args.command in ("sync", "owners", "prs", "remote-branches", "github-repos"):
        return run_github(args, ring, console, emit)
    elif args.command in ("activity", "agents"):
        return run_agents(args, ring, console, emit)
    elif args.command == "scan":
        paths = list(args.paths)
        if args.home:
            paths.append(Path.home())
        if not as_json:
            print("scanning...", file=sys.stderr)
        result = ring.scan(paths or None, enricher=args.enricher)
        seen = ring.index_agents() if args.agents else None

        def render():
            print(f"{result.repos} repos, {result.branches} branches, "
                  f"{result.worktrees} worktrees indexed; {result.removed} removed; "
                  f"{len(result.errors)} errors")
            for error in result.errors[:20]:
                console.print(Text(f"  {short(error['path'])}: {error['error']}"))
            if len(result.errors) > 20:
                print(f"  ... {len(result.errors) - 20} more (see --json)")
            if seen:
                print(f"{seen.sessions} agent sessions indexed; {len(seen.errors)} errors")
                for error in seen.errors[:10]:
                    console.print(Text(f"  {error['agent']} {short(error['path'])}: "
                                       f"{error['error']}"))
        emit(asdict(result) | ({"agent_index": asdict(seen)} if seen else {}), render)
        return 0 if result.roots else 1
    elif args.command == "summary":
        totals = ring.summary()
        emit(totals, lambda: table(
            console, ["measure", "value"],
            [[k, age(v) if k.startswith("oldest_") else v] for k, v in totals.items()], ""))
    elif args.command == "repos":
        repos = ring.repos(dirty=args.dirty, unpushed=args.unpushed, match=args.match,
                           sort=args.sort, limit=args.limit)
        emit([repo_dict(r) for r in repos], lambda: table(
            console, REPO_COLUMNS, _repo_rows(repos), "no repos (run: one-ring scan)"))
    elif args.command == "show":
        repo = ring.repo(args.repo)
        detail = repo_dict(repo, detail=True)

        def render():
            facts = ["path", "git_dir", "kind", "head_branch", "default_branch", "remote_url",
                     "dirty", "unpushed", "stashes", "shallow", "status_note", "next_step"]
            table(console, ["field", "value"], [[k, detail[k]] for k in facts if detail[k]], "")
            for error in repo.errors:
                console.print(Text(f"error: {error}"))
            print()
            table(console, BRANCH_COLUMNS,
                  _branch_rows(ring.branches(repo=repo.git_dir)), "no branches")
            print()
            table(console, WORKTREE_COLUMNS,
                  _worktree_rows(ring.worktrees(repo=repo.git_dir)), "no worktrees")
        emit(detail, render)
    elif args.command == "branches":
        rows = ring.branches(repo=args.repo, unpushed=args.unpushed, merged=args.merged,
                             limit=args.limit)
        emit(rows, lambda: table(console, BRANCH_COLUMNS, _branch_rows(rows), "no branches"))
    elif args.command == "worktrees":
        rows = ring.worktrees(repo=args.repo, dirty=args.dirty, linked=args.linked)
        emit(rows, lambda: table(console, WORKTREE_COLUMNS, _worktree_rows(rows),
                                 "no worktrees"))
    elif args.command == "unpushed":
        rows = ring.unpushed()
        emit(rows, lambda: table(
            console, ["repo", "branch", "commits", "upstream", "age", "path"],
            [[x["repo"], x["branch"], x["commits"],
              x["upstream"] or ("(no remote)" if not x["remotes"] else "(none)"),
              age(x["last_commit_ts"]), short(x["repo_path"])] for x in rows],
            "nothing unpushed"))
    return 0


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return run(args, Console())
    except actions.ActionDisabledError as exc:
        print(exc, file=sys.stderr)
        return EXIT_DISABLED
    except GhError as exc:
        print(exc, file=sys.stderr)
        return 1
    except (LookupFailed, config_mod.ConfigError) as exc:
        print(exc, file=sys.stderr)
        return EXIT_USAGE
    except KeyboardInterrupt:
        return 130
    except BrokenPipeError:
        sys.stderr.close()
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
