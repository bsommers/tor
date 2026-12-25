# Checkpoint

## State

Phase 1 is complete and awaiting review: scanner, SQLite index, CLI with `--json`,
disabled action stubs, tests. Later phases are not started.

## Layout

| File (`src/one_ring/`) | Role |
|---|---|
| `core.py` | the single layer every interface calls (`OneRing`) |
| `discover.py`, `scanner.py`, `git.py` | find repos; read them; the only git runner |
| `store.py`, `model.py` | SQLite cache and its records |
| `cli.py` | formatting only |
| `actions.py` | refusing stubs |
| `integrations.py` | optional `enricher --json` enrichment |

## Decisions

- A repo is identified by its common git dir, so linked worktrees are one repo.
  Submodules are separate repos.
- The index is a cache: a schema version change drops and rebuilds it.
- A scan replaces what it saw and removes vanished repos under the scanned roots only.
- GitHub users and orgs have no built-in default. They are set in the local config and
  stored only; nothing uses them yet.
- `enricher` is optional and off by default.
- This repository is meant to become public: no real config, scan output or names of
  private repositories are committed.

## Next: phase 2 (after review)

Open pull requests, remote branches and GitHub-only repos through `gh`, using the
`[github]` settings. Then agent activity (with a sortable latest-N queue in every
interface), read-only API and MCP server, web interface, TUI, and actions (disabled
until approved).

## Open points

- Squash and rebase merges are not detected; pull request state in phase 2 can cover it.
- Remote facts are only as fresh as the last fetch.
