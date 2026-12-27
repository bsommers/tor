# One Ring

See every git repository, branch and worktree on a machine from one place: what is
dirty, what was never pushed, what is already merged, and which AI coding agent
worked where. Other AI agents can ask it over MCP.

Status: **phases 1 to 6** (scanner, index, GitHub cache, agent activity, CLI, read-only
MCP server and HTTP API, web interface, terminal interface). Version 1 changes nothing.
See [docs/CHECKPOINT.md](docs/CHECKPOINT.md).

## License

Apache-2.0, see `LICENSE`. The vendored framekit files are MIT, see
`src/one_ring/webui/vendor/framekit/LICENSE`.

## Quickstart

Needs Python 3.11+, [uv](https://docs.astral.sh/uv/) and git 2.36 or newer. GitHub features
also need the [`gh`](https://cli.github.com/) CLI, logged in.

```sh
uv sync
uv run one-ring config init          # writes ~/.config/one-ring/config.toml
uv run one-ring scan                 # configured directories (default: current directory)
uv run one-ring summary
uv run one-ring activity             # the latest 25 agent sessions

# after setting [github] users in the config, with `gh auth login` done:
uv run one-ring sync
uv run one-ring prs
```

To put `one-ring` on your PATH: `uv tool install --editable .`

## Commands

| Command | Shows |
|---|---|
| `scan [PATH...] [--home] [--enrich] [--no-agents]` | refresh the index |
| `activity [-n N\|--all] [--sort COLUMN] [-r] [--refresh]` | agent sessions: the activity queue |
| `agents` | sessions per agent, mapped and unmapped |
| `summary` | totals |
| `repos [TEXT] [--dirty] [--unpushed] [--sort activity\|name\|unpushed\|dirty] [-n N]` | repositories |
| `show REPO` | one repo: branches and worktrees |
| `branches [REPO] [--unpushed] [--merged\|--unmerged] [-n N]` | local branches, newest first |
| `worktrees [REPO] [--dirty] [--linked]` | worktrees and their dirty state |
| `unpushed` | branches and detached HEADs with commits no remote has |
| `sync [--full] [--owner NAME]` | refresh the GitHub cache |
| `owners` | GitHub users and orgs, with the last sync's outcome |
| `prs [REPO] [--owner] [--author] [--draft\|--ready] [-n N]` | open pull requests and matching local branches |
| `remote-branches [REPO] [--owner] [--not-local] [-n N]` | branches on GitHub |
| `github-repos [TEXT] [--owner] [--uncloned\|--cloned] [-n N]` | GitHub repos and where they are cloned |
| `config [show\|init]` | settings |
| `mcp` | the MCP server on stdio |
| `serve [--port N]` | web interface, HTTP API and MCP on 127.0.0.1 (default port 47821) |
| `web [--port N] [--open]` | a one-time login link for the web interface |
| `token [show\|path\|rotate]` | the bearer token of `serve` |
| `tui [--theme NAME]` | terminal interface; see below |
| `action NAME` | always refuses; see below |

Every command takes `--json`. `REPO` is a name, path or path suffix; the GitHub
commands also accept `owner/name`. Only `scan`, `sync` and `activity --refresh`
refresh anything: `scan` reads local repos and agent session stores, `sync` queries
GitHub. Everything else reads the index.

## MCP server

Read-only, over the index: run `one-ring scan` (and `sync`) to refresh it. One Ring
never registers itself; run the command for your agent. Use the absolute path of
`one-ring` (`command -v one-ring`, or `.venv/bin/one-ring` in the checkout).

```sh
BIN="$(command -v one-ring)"
claude mcp add --scope user one-ring -- "$BIN" mcp
codex mcp add one-ring -- "$BIN" mcp
agy mcp add one-ring -- "$BIN" mcp
grok mcp add -s user one-ring "$BIN" -- mcp
opencode mcp add --global one-ring -- "$BIN" mcp
pi mcp add one-ring -- "$BIN" mcp
gemini mcp add -s user one-ring "$BIN" mcp     # unverified syntax
```

Cursor (unverified), in `~/.cursor/mcp.json`:

```json
{"mcpServers": {"one-ring": {"command": "/absolute/path/to/one-ring", "args": ["mcp"]}}}
```

The `claude` and `codex` syntax was checked against their `--help`; the others come
from the [design note](docs/design/phase4-mcp-api.md) and were not run. With several
Claude config directories, repeat with each `CLAUDE_CONFIG_DIR`.

Over HTTP instead (needs `one-ring serve` running):

```sh
claude mcp add --scope user --transport http one-ring http://127.0.0.1:47821/mcp \
  --header "Authorization: Bearer $(one-ring token)"
export ONE_RING_TOKEN="$(one-ring token)"
codex mcp add one-ring --url http://127.0.0.1:47821/mcp --bearer-token-env-var ONE_RING_TOKEN
```

### Tools

| Tool | Answers |
|---|---|
| `get_overview` | totals, scan and sync freshness, sessions per agent |
| `list_repos` | repositories; filter by text, root, owner, dirty, unpushed, open PRs, agent, since |
| `get_repo` | one repo: worktrees, branches, PRs, recent sessions |
| `list_branches` | local, GitHub or both; filter by merged, unpushed, stale, agent |
| `list_worktrees` | worktrees and uncommitted changes |
| `list_pull_requests` | open PRs; filter by repo, owner, author, draft, checks |
| `list_activity` | the activity queue: `latest` N or `"all"`, then `sort` |

`latest` picks the newest N sessions after filtering and `sort` orders those;
`limit` is the page size. Lists return `total` and `next_cursor`; pass the cursor
back with the same filters. An MCP response holds at most 40,000 characters and 200
rows per page. Unknown parameters are errors. `detail="full"` adds paths, resume
commands and commit subjects. No tool returns conversation text, and none changes
anything. Branch names, PR titles and the like are **untrusted data**; the tool
descriptions tell the calling agent so.

## HTTP API

`one-ring serve` answers `GET /api/v1/` `overview`, `repos`, `repos/{repo_id}`,
`branches`, `worktrees`, `pull-requests` and `activity`, with the same parameters as
the tools (repeat `agent=` for several). Pages hold 100 rows by default, 1000 at
most. The schema is at `/openapi.json`; errors are `application/problem+json`.

```sh
curl -H "Authorization: Bearer $(one-ring token)" \
  "http://127.0.0.1:47821/api/v1/activity?latest=50&sort=repo"
```

It binds 127.0.0.1 only. Every API and MCP request, reads included, needs the token
(`~/.config/one-ring/token`, mode 0600), an expected `Host` header and no foreign
`Origin`; no CORS headers are sent. The token keeps out web pages and other users,
not programs running as you.

## Web interface

```sh
uv run one-ring serve          # leave it running
uv run one-ring web --open     # in another terminal; or open the printed link
```

Views: the activity queue (latest 25, 50, 100, 500, any number or all, sortable by
column), repositories and one page per repository, branches, pull requests and
worktrees. Filters, sort and N are kept in the URL. It shows what the index holds: run
`scan` and `sync`, then Refresh. Themes: System (light or dark), Mordor, Lord of the
Rings (bold forest and gold), Light and Dark; the art is our own SVG.

The link carries a one-time code (two minutes, one use) after `#`, which browsers do not
send to servers. The page trades it for a session token that can only read the API,
lives 12 hours at most, is kept in the tab's `sessionStorage`, and ends when the server
restarts or the token is rotated. The bearer token never reaches the browser. A new tab
opened by hand needs a new link. With `--open` the link is visible in the process list
until used, so on a shared machine paste it instead.

No Node or build step is needed: the files in `src/one_ring/webui` are served as they
are, including a vendored copy of [framekit](src/one_ring/webui/vendor/framekit/VENDORED.md)
(MIT). The page makes no request to any other host and runs under a strict Content
Security Policy with Trusted Types.

## Terminal interface

`one-ring tui` shows activity, repos, branches and pull requests from the index (keys
`1` to `4`; `?` lists the rest). Themes: `mordor`, `fellowship`, `plain-light`,
`plain-dark` (`t` cycles; the choice and N are remembered). It is read-only and does
not scan or sync: run those commands, then press `r`.

## Agent activity

`activity` takes the newest N sessions by last activity (`-n`, default 25; `0` or
`--all` for every one), then orders them by `--sort`: `time` (default), `start`,
`duration`, `agent`, `repo`, `branch` or `session`. `-r` reverses. Filters (`--agent`,
`--repo`, `--branch`, `--unmapped`) apply before the newest N are taken. Subagents are
counted on their parent (`+3`); `--subagents` lists them. `--links` adds the resume
command and the file holding the session.

| Agent | Read from | Branch recorded by the agent |
|---|---|---|
| Claude Code | `~/.claude`, `~/.claude-*` | yes |
| Codex | `~/.codex` | usually |
| Antigravity (`agy`) | `~/.gemini/antigravity-cli`, `~/.gemini/antigravity` | no |
| Cursor agent | `~/.cursor/chats` | no |
| Grok Build | `~/.grok/sessions` | yes |
| opencode | `$XDG_DATA_HOME/opencode` | no |
| pi | `~/.pi/agent/sessions` | no |
| Gemini CLI | `~/.gemini/tmp` | no |
| Qwen Code | `~/.qwen/projects` | no |

A missing branch is worked out from the worktree's reflog at the session's last
activity and shown as `(inferred)`; it is left blank if the reflog cannot tell.
Sessions whose directory is not in a repository are listed as `(unmapped)`.

Only agent, session and parent ids, directory, branch, times and the location of the
session are stored. Titles, prompts, messages and credentials are never selected from
a store or kept. Stores are opened read-only; a SQLite database with an empty
write-ahead log is opened `immutable`, so nothing is created beside it. With a live
log it is opened `mode=ro`, which may touch the shared-memory (`-shm`) file.

## GitHub

`sync` covers each configured user, the organizations they belong to, and
`extra_owners`, using the `gh` login of the same name when there is one. An owner that
is not found or not accessible is listed as `not_found`; the rest still sync. Branches
are relisted only for repos that changed, or after a day. Open pull requests are
refetched every time.

The `github` column of `branches` compares each local branch with GitHub as of the
last sync:

| State | Meaning |
|---|---|
| `same`, `ahead`, `behind`, `diverged` | against the matching GitHub branch |
| `differs` | GitHub has a commit this clone has not fetched |
| `local-only` | no branch of that name on GitHub |
| `gone` | it tracks a GitHub branch that no longer exists |
| `repo-gone` | a configured owner no longer has that repository |
| (blank) | not a GitHub remote, or a repo outside the configured owners |

## Configuration

`config init` writes a commented file; [config.example.toml](config.example.toml) is
the same content. Real settings live only under `$XDG_CONFIG_HOME/one-ring/`. The index
is `$XDG_DATA_HOME/one-ring/index.db` (mode 0600). `ONE_RING_CONFIG` and `ONE_RING_DB`
override both. The index describes your repositories: treat it as private.

## Safety

Scanned repositories are treated as untrusted and are never modified.
GitHub access is read-only.

- Only GraphQL *queries* can be sent (`src/one_ring/gh.py`); the only other `gh`
  command is `gh auth token`. No fetch, pull or push is ever run.
- Tokens stay in memory and in the `gh` child's environment. They are not stored or
  logged.

- Only a short allow-list of read-only git commands can run (`src/one_ring/git.py`).
- `core.fsmonitor`, hooks, signature verification, network transports, lazy fetch and
  content filters defined in a repo's own config are switched off.
- `GIT_OPTIONAL_LOCKS=0`, so `status` never rewrites an index.
- The MCP server, HTTP server and TUI open the index read-only and never run git or
  `gh`.
- Credentials in remote URLs are stripped; control characters are removed from
  branch subjects and names.
- Delete-merged-branches, prune-worktrees and post-to-Plane are stubs that always
  refuse. No code performs them.

## What the numbers mean

- **unpushed**: commits not reachable from any remote-tracking ref, as of your last
  fetch. One Ring never fetches. With no remote, every commit is unpushed.
- **merged**: the branch tip is contained in the default branch (local or
  `origin/`). Squash and rebase merges are not detected.
- **base +/-**: commits ahead of and behind the default branch.
- **dirty**: staged plus modified plus untracked plus conflicted entries, over all
  worktrees. An untracked directory counts once.

## Limits

- Agent store formats are undocumented and can change; a store that cannot be read
  keeps its last records and is reported.
- A session is filed under one directory and branch: its latest. An inferred branch
  is a best guess, and a recorded one is whatever the agent wrote.
- Antigravity start times come from its transcript; without one, start equals end.
  Cursor end times can come from file times. Gemini and Cursor store only a hash of
  the directory, which is resolved against directories One Ring already knows.
- Deleted directories stay unmapped, except agent worktrees inside an indexed repo.
- Web: tested in headless Chrome only, not with Firefox, Safari or a screen reader. A
  repository page shows at most 20 worktrees and 10 branches, pull requests and
  sessions. The queue has no pull request or dirty-state columns.
- MCP, HTTP and web results are as old as the last `scan` and `sync`. A cursor walk over a
  changing index can repeat or skip an entry that moved.
- GitHub only (not Enterprise hosts). Only open pull requests are cached.
- Branches that exist only on GitHub have no ahead/behind counts.
- After a rate limit, that account stops; run `sync` again after the reset.
- `node_modules`, `vendor`, `venv`, `target`, `dist`, `build`, `site-packages` and
  caches are skipped, including any repo inside them.
- Hidden directories are skipped, except hidden repos (such as `.github`),
  `.claude/worktrees` and `.worktrees`. Set `include_hidden = true` for everything.
- Symlinked directories are not followed.
- If a repo uses its own content filter (for example a repo-local LFS install) or
  defines `lfs.extension.*`, the filter is not run, so files it would normalise can
  show as modified.
- Your global or system filters (such as git-lfs) do run inside scanned repos. Those
  programs read the repo's config themselves; One Ring blocks the known LFS extension
  case, but cannot vouch for every filter.
- Changes inside a submodule show on the submodule's entry, not on its parent.

## Development

```sh
uv run pytest
```

Tests build temporary repositories under a throwaway HOME and git config, and use a
fake `gh`: they never reach GitHub. Design notes are in [docs/design](docs/design).

## Before publishing

`scripts/check_publishable.py [TERMS_FILE]` checks all history for home paths,
private terms and non-noreply commit emails.
