"""Command line. Formatting only; all behaviour lives in core."""

from __future__ import annotations

import argparse
import json
import sys
import time
from dataclasses import asdict
from pathlib import Path

from rich.console import Console
from rich.table import Table
from rich.text import Text

from . import __version__, actions
from . import config as config_mod
from .core import REPO_SORTS, LookupFailed, OneRing, repo_dict

EXIT_USAGE, EXIT_DISABLED = 2, 3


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


REPO_COLUMNS = ["repo", "head", "dirty", "unpushed", "br", "wt", "age", "flags", "path"]
BRANCH_COLUMNS = ["repo", "branch", "age", "unpushed", "upstream", "up +/-",
                  "base +/-", "merged", "subject"]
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
             b["subject"][:60]] for b in rows]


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
    add("summary", "totals over the index")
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
    p = add("config", "show settings or write a starter config file")
    p.add_argument("action", choices=["show", "init"], nargs="?", default="show")
    p = add("action", "changing actions (all disabled)")
    p.add_argument("name", choices=list(actions.ACTIONS))
    return parser


def run(args, console: Console) -> int:
    as_json = getattr(args, "json", False)

    def emit(data, render):
        if as_json:
            print(json.dumps(data, indent=2))
        else:
            render()

    if args.command == "action":
        actions.ACTIONS[args.name]()  # always raises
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

    ring = OneRing()
    if args.command == "config":
        data = {"config_file": str(config_mod.config_path()), "database": str(ring.db_path),
                **asdict(ring.config)}
        emit(data, lambda: table(console, ["setting", "value"],
                                 [[k, v] for k, v in data.items()], ""))
    elif args.command == "scan":
        paths = list(args.paths)
        if args.home:
            paths.append(Path.home())
        if not as_json:
            print("scanning...", file=sys.stderr)
        result = ring.scan(paths or None, enricher=args.enricher)

        def render():
            print(f"{result.repos} repos, {result.branches} branches, "
                  f"{result.worktrees} worktrees indexed; {result.removed} removed; "
                  f"{len(result.errors)} errors")
            for error in result.errors[:20]:
                console.print(Text(f"  {short(error['path'])}: {error['error']}"))
            if len(result.errors) > 20:
                print(f"  ... {len(result.errors) - 20} more (see --json)")
        emit(asdict(result), render)
        return 0 if result.roots else 1
    elif args.command == "summary":
        totals = ring.summary()
        emit(totals, lambda: table(
            console, ["measure", "value"],
            [[k, age(v) if k == "oldest_scan" else v] for k, v in totals.items()], ""))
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
    except (LookupFailed, config_mod.ConfigError) as exc:
        print(exc, file=sys.stderr)
        return EXIT_USAGE
    except BrokenPipeError:
        sys.stderr.close()
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
