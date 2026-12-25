# Checkpoint

## State

Phases 1 and 2 are complete; phase 2 awaits review. Scanner, SQLite index, GitHub
cache (repos, branches, open pull requests), matching to local clones, CLI with
`--json`, disabled action stubs, tests. Phases 3 to 6 are not started.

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
| `cli.py` | formatting only |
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
- This repository is meant to become public: no real config, scan output or names of
  private repositories are committed.

## Next: phase 3 (after review)

Agent activity with a sortable latest-N queue (see `design/phase3-agents.md`), then the
read-only API and MCP server, web interface, TUI, and actions (disabled until approved).

## Open points

- Squash and rebase merges are still not detected for local branches: only open pull
  requests are cached.
- Remote-tracking facts (`unpushed`) are only as fresh as the last fetch; the `github`
  branch state is as fresh as the last sync.
- Unverified: whether deleting a branch moves a repo's push time (branches are relisted
  daily in case).
- git-lfs behaviour is tested with a stand-in filter only.
