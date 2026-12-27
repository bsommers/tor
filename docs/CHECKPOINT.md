# Checkpoint

## State

Phases 1 to 6 are built: scanner, SQLite index, GitHub cache, agent activity with the
latest-N queue, CLI with `--json`, read-only MCP server (stdio and HTTP) and HTTP API,
web interface (phase 5), Textual TUI (phase 6), disabled action stubs, tests. The review
findings of phases 2, 3, 4 and 6 are fixed. Phase 5 awaits review. Phase 7 (actions) is
not started: it needs the user's approval.

## Layout

| File (`src/one_ring/`) | Role |
|---|---|
| `core.py` | the single layer every interface calls (`OneRing`) |
| `discover.py`, `scanner.py`, `git.py` | find repos; read them; the only git runner |
| `gh.py` | the only `gh` runner: queries only |
| `github.py` | sync: owners, repos, branches, pull requests |
| `remotes.py`, `link.py` | parse remote URLs; match clones and branches to GitHub |
| `remote_query.py` | read the GitHub cache |
| `store.py`, `model.py` | SQLite cache and its records |
| `query.py` | filtering, sorting, cursors and size caps for API and MCP |
| `mcp_server.py`, `api.py`, `auth.py` | MCP tools; guarded HTTP app; token |
| `cli.py` | formatting only |
| `web.py`, `web_auth.py`, `webui/` | web routes, login codes and sessions, static page |
| `tui/`, `themes.py` | terminal interface; theme tokens shared with the web |
| `agents.py` | read-only readers of the agents' session stores |
| `activity.py` | map sessions to repos and branches; the activity queue |
| `actions.py` | refusing stubs |
| `integrations.py` | optional enrichment from a configured command |

## Decisions

- A repo is identified by its common git dir, so linked worktrees are one repo.
  Submodules are separate repos.
- The index is a cache: a schema version change drops and rebuilds it (run `scan` and
  `sync` afterwards).
- A scan replaces what it saw and removes vanished repos under the scanned roots only.
  A repo that cannot be read keeps its last record.
- GitHub rows are replaced only after a complete listing.
- GitHub users and orgs have no built-in default; they are set in the local config.
- `enrich_command` is optional and off by default.
- Agent data kept: ids, directory, branch, times, store location. Never text.
- The queue takes the newest N by last activity, then sorts. Subagents are folded into
  their parent unless asked for.
- Schema 4 only adds the session table, so a version 3 index keeps its GitHub cache.
- A token lookup failure is never treated as "not logged in", and a listing by a
  different account than last time prunes nothing.
- This repository is meant to become public: no real config, scan output or names of
  private repositories are committed.

## Web interface decisions (differences from the phase 5 design note)

- No React, Vite or Node: hand-written ES modules, so nothing has to be built to install.
  framekit's framework-agnostic core is vendored and supplies themes and frames.
- Themes are the four of `themes.py` plus System; no "Illuminated" theme, no web fonts.
- Login: one-time code from `one-ring web`, traded for a read-only in-memory session.
- "All" loads 500 rows at a time with a Load more button.
- Not built: source selector, rescan button, PR and state columns in the queue, custom
  time ranges, activity kind filter.

## Next

Review of phase 5. Then actions (phase 7), only with approval: POST, preview and
per-action confirmation.

## Open points

- The MCP server is not registered in any agent's config; see the README commands.
- Differences from the phase 4 design: `latest` and `limit` are separate; no `state`
  or `kind` filters (only open PRs are cached); HTTP "all" is capped at 1000 rows per
  page and there is no NDJSON; no `[::1]` host (IPv4 bind only).
- The CLI and TUI still filter and sort through `core`, not `query.py`.
- Web: checked in headless Chrome only; no axe run, screen reader or other browser.
- Squash and rebase merges are still not detected for local branches: only open pull
  requests are cached.
- Remote-tracking facts (`unpushed`) are only as fresh as the last fetch; the `github`
  branch state is as fresh as the last sync.
- Unverified: whether deleting a branch moves a repo's push time (branches are relisted
  daily in case).
- git-lfs behaviour is tested with a stand-in filter only.
- Agents: no resume command for Gemini or Qwen; none of the others was actually run.
  Cursor projects without a chat folder, Copilot and Aider are not read.
