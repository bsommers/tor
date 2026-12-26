# Checkpoint

## State

Phases 1 to 4 are complete; phase 4 awaits review. Scanner, SQLite index, GitHub
cache, agent activity with the latest-N queue, CLI with `--json`, read-only MCP server
(stdio and HTTP) and HTTP API, disabled action stubs, tests. The review findings of
phases 2 and 3 are fixed. Phases 5 and 6 are not started.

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
| `agents.py` | read-only readers of the agents' session stores |
| `activity.py` | map sessions to repos and branches; the activity queue |
| `actions.py` | refusing stubs |
| `integrations.py` | optional `enricher --json` enrichment |

## Decisions

- A repo is identified by its common git dir, so linked worktrees are one repo.
  Submodules are separate repos.
- The index is a cache: a schema version change drops and rebuilds it (run `scan` and
  `sync` afterwards).
- A scan replaces what it saw and removes vanished repos under the scanned roots only.
  A repo that cannot be read keeps its last record.
- GitHub rows are replaced only after a complete listing.
- GitHub users and orgs have no built-in default; they are set in the local config.
- `enricher` is optional and off by default.
- Agent data kept: ids, directory, branch, times, store location. Never text.
- The queue takes the newest N by last activity, then sorts. Subagents are folded into
  their parent unless asked for.
- Schema 4 only adds the session table, so a version 3 index keeps its GitHub cache.
- A token lookup failure is never treated as "not logged in", and a listing by a
  different account than last time prunes nothing.
- This repository is meant to become public: no real config, scan output or names of
  private repositories are committed.

## Next: phase 5 (after review)

Web interface, then TUI, and actions (disabled until approved). The web UI needs a
browser login in place of the bearer header (the design proposes a one-time code).

## Open points

- The MCP server is not registered in any agent's config; see the README commands.
- Differences from the phase 4 design: `latest` and `limit` are separate; no `state`
  or `kind` filters (only open PRs are cached); HTTP "all" is capped at 1000 rows per
  page and there is no NDJSON; no `[::1]` host (IPv4 bind only).
- The CLI still filters and sorts through `core`, not `query.py`.
- Squash and rebase merges are still not detected for local branches: only open pull
  requests are cached.
- Remote-tracking facts (`unpushed`) are only as fresh as the last fetch; the `github`
  branch state is as fresh as the last sync.
- Unverified: whether deleting a branch moves a repo's push time (branches are relisted
  daily in case).
- git-lfs behaviour is tested with a stand-in filter only.
- Agents: no resume command for Gemini or Qwen; none of the others was actually run.
  Cursor projects without a chat folder, Copilot and Aider are not read.
