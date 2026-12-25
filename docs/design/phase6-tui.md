# One Ring phase 6: TUI and CLI design

Textual 8.2.8 (PyPI, 2026-06-30; Python >=3.9). Pin `textual>=8.2,<9`; `rich` for CLI. Plan: read-only v1, actions stubbed and disabled, web first so the TUI reuses its theme tokens.

## Layout
```
tui/{app.py, themes.py, onering.tcss, commands.py}
tui/screens/{activity,repos,branches,prs}.py  modals.py
tui/widgets/{queue_table,filter_bar,detail_pane}.py
cli/{main.py, render.py}
```
TUI and CLI call the core only (no SQL, git or `gh` in the UI). Core needs:
`activity(limit: int|None, sort, desc, filters)`, `repos(filters)`, `branches(repo_id|None, filters)`, `prs(filters)`, `scan(progress)`, returning typed rows with stable ids and raw values (datetimes, ints).

## Screens
`MODES` = activity (default), repos, branches, prs, so each keeps its own stack. Each screen: Header, FilterBar, DataTable (`cursor_type="row"`), DetailPane, Footer.

| Screen | Columns | Enter / drill-down |
|---|---|---|
| Activity | time, agent, repo, branch, event, duration | detail with session link |
| Repos | repo, branch, dirty, unpushed, branches, open PRs, last activity, source (local/GitHub) | push RepoScreen: tabs Branches, PRs, Activity, Worktrees |
| Branches | repo, branch, ahead, behind, merged, worktree, age, agent | commits and linked PR |
| PRs | repo, #, title, author, draft, checks, review, updated | detail, `o` opens URL |

Modals: Limit (number or "all"), Help, ActionPreview (shows what would happen; confirm button disabled).
At width <100 hide the detail pane and low-priority columns.

## Queue: top-N and sorting
- Meaning: N selects the **latest N by time**; column sort then reorders that set. Label it "latest 50 of 1,204, sorted by agent". "All" removes the limit.
- Default N=50, newest first. `n` opens Limit; `a` toggles all/N. Persist N and sort.
- Sort by header click (`DataTable.HeaderSelected`) or `s` (next column) and `S` (reverse). Show an arrow in the header.
- Sort typed model values in Python and repopulate, not formatted cell strings; tie-break on id. Nulls last.
- Restore cursor by row key after sort or refresh.
- "All": load in a worker and add in chunks (`add_rows`, about 500). Measure at 10k and 50k rows; add paging only if too slow.

## Keys
| Key | Action |
|---|---|
| 1 2 3 4 | activity, repos, branches, PRs |
| j/k, arrows; g/G | move; top/bottom |
| Enter / Esc | drill in / back (Esc also clears filter) |
| / | filter (text, `agent:codex`, `repo:x`, `is:dirty`) |
| n, a | set N, toggle all |
| s, S | sort column, reverse |
| r, R | reload index, rescan sources |
| o, y | open URL or session link, copy |
| t | cycle theme |
| x | action preview (disabled) |
| ?, ctrl+p, q | help, command palette, quit |

Declare in `BINDINGS` with ids so users can remap (`App.set_keymap`). Letter keys must not fire while the filter Input has focus (the Input consumes them; test it). Palette provider: jump to repo, set theme, set N. `y` uses OSC 52 and may not work in every terminal, so also show the text.

## Themes
`Theme` objects registered in `on_mount`; `t` or palette switches; choice persisted. Keep one token file shared with the web UI and generate the Textual themes from it.

| name (label) | background | surface | foreground | primary | accent | error | success | dark |
|---|---|---|---|---|---|---|---|---|
| mordor (Mordor) | #0d0a09 | #171210 | #d8ccc0 | #ff6a1f | #e0b040 | #f0524a | #8fae5a | yes |
| fellowship (bold epic style: forest and gold) | #10170f | #1a2418 | #eadfbd | #d4af37 | #9fc0a0 | #e8685a | #8cbf6a | yes |
| plain-light | #fafafa | #ffffff | #1f2328 | #0b5cad | #8a5a00 | #b3261e | #1a6b32 | no |
| plain-dark | #121417 | #1b1f24 | #e6e8eb | #6cb0ff | #e3b341 | #ff7b72 | #6fcf7f | yes |

All listed foreground-role colors measure >=5:1 against both background and surface (computed). Derived colors (muted text, cursor row) still need checking.
- The "Lord of the Rings" theme is read as `fellowship`; web phase names win if they differ.
- Custom variables (`ring-gold`, `agent-claude`, ...) get defaults in `get_theme_variable_defaults`, so built-in themes do not break the TCSS.
- TCSS uses `$variables` only. Borders `heavy`/`double` for the LotR themes, `round` for plain. Original text banner only, no film assets or quotes.
- Never encode state by color alone: `* dirty`, `^3 v1`, `draft`, `fail`. Offer ASCII symbols.

## Behavior
- Queries and scans: `@work(thread=True, exclusive=True, group=...)`; one SQLite connection per thread; update UI through `call_from_thread`.
- States for loading, empty, partial failure ("3 of 40 repos unreadable"), stale index (show last scan time), `gh` missing or rate limited.
- Branch names, PR titles and paths are untrusted: strip control characters and pass as `rich.text.Text`, never markup strings (both TUI and CLI).
- Open only http(s) links or known local session paths; never through a shell. No conversation text shown.

## CLI (Rich)
`onering repos|branches|prs|activity` with `-n N|--all`, `--sort`, `--reverse`, `--repo`, `--agent`, `--format table|json|tsv`, `--theme`; `onering tui`. Same limit-then-sort rule as the TUI. When not a TTY: no color or truncation of ids; honor `NO_COLOR`. JSON bypasses Rich (`sys.stdout`). Build a `rich.theme.Theme` from the same tokens.

## Testing
`pytest`, `pytest-asyncio`, `pytest-textual-snapshot`. Inject a fake core with fixed data and clock; no real repos, network or `~`.
```python
async def test_limit_then_sort(fake_core):
    app = OneRing(core=fake_core)
    async with app.run_test(size=(120, 40)) as pilot:
        await app.workers.wait_for_complete()
        await pilot.press("n", "5", "enter")
        await app.workers.wait_for_complete()
        await pilot.press("s")
        await pilot.pause()
        assert app.screen.query_one("#queue").row_count == 5
```
Cover: each mode key; drill-in and back; N, all, invalid N; header click and `s`/`S`; cursor kept after sort; filter typing does not trigger bindings; theme cycle and persistence; all themes mount cleanly; markup-injection titles (`[red]`, `[/]`, ANSI); empty and error states; 80x24; action confirm stays disabled; contrast ratios from tokens.
Snapshots (`snap_compare`): activity in all four themes, other screens in mordor, one at 80x24. Review each before `--snapshot-update`; freeze time. CLI: `Console(record=True, width=100)` and JSON assertions.

## Build order (tests and commit at phase end)
1. tokens, themes, app shell, modes. 2. queue table, limit, sort. 3. repos, branches, PRs, drill-down. 4. filter, palette, modals. 5. CLI polish, snapshots, 10k-row timing.

## Open points
- Existing local TUIs were not inspected for reuse.
- Confirm core signatures against phases 1-4.

Docs: textual.textualize.io/guide/{testing,design,screens,workers}, /widgets/data_table. `wait_for_complete`, `set_keymap` and `rich` details are from prior knowledge, not re-checked.
