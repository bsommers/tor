# One Ring, phase 5: web UI specification (research only, 2026-12-25)

## 0. Sources
- The approved plan (phase 5; safety: localhost only, unused port, v1 read-only).
- A UI component kit (React, TypeScript), referred to here as "the kit". Read only.
- Modern Web Guidance (MWG), official and current:
  - https://developer.chrome.com/docs/modern-web-guidance
  - https://github.com/GoogleChrome/modern-web-guidance (Apache-2.0; source in `-src`)
  - CLI: `npx modern-web-guidance@latest search "<q>"` / `retrieve <id>` (npm 1.0.5, modified 2026-12-14)
  - Guides retrieved: sortable-table, dynamic-sort, color, dark-mode, trusted-types. Also fetched, only skimmed: responsive-table, dialog, security. The builder should read all of these, plus `accessibility`.

## 1. Stack
React 19 + TypeScript + Vite, static build in `web/dist`, served by the One Ring API process on the same origin. No SSR, no CDN, no external requests.

## 2. Using the UI kit

### How to depend on it
- Vendor a packed tarball built from a copy of the kit at a recorded commit; check the
  licence allows it. Never install a registry package just because the name matches.
- Import its stylesheet once.
- Themes live in One Ring as the kit's theme objects. The kit keeps only sample themes in its own tree.

### What to use
Use its theme root, theme variables and layout primitives. Prefer native elements with
our CSS variables wherever a kit widget lacks theming, sorting, focus trapping or a
visible focus indicator; check each before use. Do not patch the kit from One Ring.

## 3. Views
Shell: skip link; header with product name, source selector, last scan time, Refresh (re-read, or ask for a rescan), theme select; `<nav>` with Activity, Repos, Branches, PRs; `<main>` with one `h1`. Each view has its own URL and `document.title`.

All list state (filters, sort, direction, N, page) lives in the query string, so views can be bookmarked and Back works.

Common filters: text search, source/root, owner or org, repo.

### 3.1 Activity queue (default, `/`)
- Columns: Time, Agent, Repo, Branch, Kind, State (dirty/unpushed/clean), PR, Session link.
- Window control: N = 25, 50 (default), 100, 500, custom, All.
- **Semantics:** filters apply first, then the latest N by time, then the chosen sort orders rows inside that window. Say so in the caption: "Latest 50 of 1,234 entries, sorted by Repo ascending". The server does this, identically for CLI, TUI, API and MCP.
- Filters: agent (multi), kind, time range.
- No live reordering under the user. Poll, show "12 new entries", apply on click.
- Unattributed branch or time shows "unknown", never a guess.

### 3.2 Repos (`/repos`, `/repos/:id`)
- Columns: Repo, Owner, Location (local, GitHub only, both), Current branch, Dirty, Unpushed, Branches, Worktrees, Open PRs, Last activity, Agents.
- Detail: facts as `<dl>`, then branches, worktrees, PRs and recent activity.

### 3.3 Branches (`/branches`)
- Columns: Branch, Repo, Local/remote, Ahead, Behind, Unpushed, Merged, Worktree, PR, Last commit, Last agent.
- Quick filters: unpushed, dirty worktree, merged but not deleted, stale (age configurable), no PR.

### 3.4 PRs (`/prs`)
- Columns: Number + title, Repo, Head to base, Author, Draft/open, Review, Checks, Updated. Open PRs by default.
- Show data age and "GitHub unavailable" or "rate limited" states, keeping cached rows.

### 3.5 States
Each view: loading, empty, filtered-to-nothing (with Clear filters), API error, partial scan (list failed roots). Disabled v1 actions are either absent or shown as "Not enabled in this version" text; no dead buttons.

### 3.6 API needs (assumed; confirm against phase 4)
`GET /api/{repos,branches,prs,activity,meta}` with `q, source, repo, agent, sort, dir, limit=N|all, offset`, returning `{items, total, window, scanned_at, warnings}`. Sort keys are allowlisted on the server, with a stable tie-break on time then id.

## 4. Table behaviour (MWG sortable-table, dynamic-sort)
- Real `<table>`, `<caption>`, `<th scope="col">`, a `<tbody>`.
- Sortable header holds `<button type="button" aria-description="Sortable">`. `aria-sort` only on the sorted `<th>`; remove it elsewhere (no `"none"`).
- Sort icon is `aria-hidden`; the button label stays the column name.
- One persistent visually hidden `role="status"` announces "Sorted by Repo, ascending, 50 rows" or "50 results". Never `aria-live` on the table.
- Keep focus on the control used. Stable React keys, so rows move rather than remount.
- Wrapper: `overflow-x: auto; role="region"; aria-labelledby=<caption id>; tabindex="0"`; table has `min-inline-size`.
- Numbers and dates sort on raw values; text uses numeric, case-insensitive collation. Times use `<time datetime>`, absolute value available to all (not only in `title`).
- Deviations from MWG, on purpose: React `onClick` instead of invoker `command` events (MWG's own fallback path); no reorder animation (server sorting, large lists).
- "All": render up to 1,000 rows; above that, keep "All" as the window but page it at 500, showing the total. Avoid virtualization in v1 (it hurts screen readers and find-in-page). Measure with 10k rows before changing.

## 5. Themes
Choices: System (default: Light or Dark by `prefers-color-scheme`), Light, Dark, Mordor, Illuminated (the bold Lord of the Rings style; dark counterpart is Mordor). Native `<select>`; stored in `localStorage`; applied as `data-theme` on `<html>` by a small external script before first paint (no inline script). Set `color-scheme` per theme on `:root`, plus `<meta name="color-scheme" content="light dark">`.

### Tokens (`--or-*`)
| Token | Mordor | Illuminated | Light | Dark |
|---|---|---|---|---|
| canvas | #0E0B0A | #F1E3BF | #F7F8FA | #0F1115 |
| surface | #1A1412 | #FBF2D8 | #FFFFFF | #171A20 |
| surface-2 | #251C19 | #E9D7A8 | #EDF0F4 | #21262E |
| ink | #F2E6D8 | #1F1408 | #16191D | #E8EBF0 |
| muted | #B9A596 | #55432A | #525A66 | #A7B0BD |
| divider (decorative only) | #3A2C27 | #C9AE6E | #D8DDE4 | #303743 |
| border (controls) | #8F766A | #7D6128 | #737C8A | #737D8C |
| accent / link | #FF8A3D | #7A1C12 | #1D4ED8 | #8AB4FF |
| on-accent | #1A0A02 | #FFF6DD | #FFFFFF | #0B1526 |
| focus | #FFC24B | #14477A | #1D4ED8 | #8AB4FF |
| success | #9CCB6B | #245A2A | #166534 | #6FD08C |
| warning | #F2C14E | #6E4300 | #7A4B00 | #F0C05A |
| danger | #FF7A6E | #8E1B1B | #B42318 | #FF8F85 |
| info | #8FB8D8 | #14477A | #075985 | #7CC7F2 |

### Computed contrast (worst case over canvas, surface, surface-2)
| Pair (need) | Mordor | Illuminated | Light | Dark |
|---|---|---|---|---|
| ink (4.5) | 13.57 | 12.70 | 15.43 | 12.72 |
| muted (4.5) | 7.06 | 6.64 | 6.10 | 6.94 |
| accent (4.5) | 7.11 | 7.37 | 5.86 | 7.28 |
| lowest status color (4.5) | 6.56 | 5.74 | 5.75 | 6.89 |
| on-accent on accent (4.5) | 8.23 | 9.73 | 6.70 | 8.75 |
| border (3.0) | 3.95 | 4.08 | 3.69 | 3.65 |
| focus (3.0) | 10.38 | 6.67 | 5.86 | 7.28 |

All pass WCAG 2.2 AA. Focus ring is low-contrast against accent fills, so always use `outline: 2px solid var(--or-focus); outline-offset: 2px` to leave a gap of surface color.

### Mapping to the kit
`canvas`→`canvas`, `surface`→`panel`, `ink`→`ink`, `muted`→`mutedText`; tones `primary`=accent, `success/warning/danger/info` likewise, `neutral`=muted with `border`. Each tone needs all nine `FrameColors` slots; set `contrast`, `fg`, `surface`, `ink`, `border` explicitly. Generate the CSS variables and the TS theme objects from one token file, and add a Vitest contrast test over every pair above, including any tint a chip uses (tints are not covered by the table).

### Character
- **Mordor:** ash and basalt surfaces, ember accent, faint CSS gradient "heat" at the page top, angular corners (2-4px).
- **Illuminated:** parchment, oxblood and lapis, double-rule frames, heavier headings, drop-cap on the page title only.
- **Light / Dark:** system fonts, no ornament.
- Fonts (themed headings only): self-hosted OFL faces such as Cinzel and EB Garamond, with `font-display: swap` and the licence files. Tables and body stay in a system sans or mono.
- Textures and glow sit behind no text, and vanish under forced colors.

### Original art and naming
- Draw our own SVGs: a plain ring mark, a generic mountain silhouette, geometric and knotwork rules. Commit sources and state authorship.
- No film stills, film logo or lettering look-alikes, actor likenesses, the films' Eye or ring-inscription designs, film music, or fan assets of unknown licence. No Tengwar/Black Speech inscription.
- "The Lord of the Rings", "Mordor" and "The One Ring" are associated trademarks, and the repo is to be public. Add an unaffiliated/fan notice; consider whether theme display names need to be neutral. This is a flag, not legal advice.

## 6. Accessibility (WCAG 2.2 AA)
- Semantic landmarks, one `h1`, skip link; on route change update the title and focus the `h1`.
- Everything works by keyboard; targets at least 24x24 px; visible focus.
- Status is never color alone: text plus icon ("Dirty", "Checks failed").
- `@media (forced-colors: active)`: system color fallbacks, real borders, no reliance on shadows or gradients.
- `prefers-reduced-motion`: no glow pulses or transitions. `prefers-contrast: more`: use `ink` for muted text.
- Usable at 320px width and 200% zoom (table scrolls inside its region).
- Any dialog: native `<dialog>` with `showModal()`.
- Tests: axe on every view in all four themes, a keyboard walkthrough, one screen reader pass.

## 7. Security
Threat model: the data includes branch names, commit subjects, PR titles and paths written by other people and agents; other web pages and local programs can reach localhost.

- Bind `127.0.0.1` (and `::1` only if deliberate), never `0.0.0.0`.
- **DNS rebinding:** reject any `Host` other than `127.0.0.1:<port>` or `localhost:<port>`.
- No CORS headers. Reject a foreign `Origin` or `Sec-Fetch-Site: cross-site`.
- **Auth:** per-run random token, passed to the browser in the URL fragment, removed with `history.replaceState`, kept in `sessionStorage`, sent as `Authorization: Bearer`. Preferred over cookies, which are shared across localhost ports. Static assets need no token; all `/api` does.
- v1 is GET only; other methods return 405. When actions are enabled: POST, Origin check, token, preview, per-action confirmation.
- Headers: `Content-Security-Policy: default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; font-src 'self'; connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'; require-trusted-types-for 'script'`; `X-Content-Type-Options: nosniff`; `Referrer-Policy: no-referrer`; `Cache-Control: no-store` on API.
- React's `style` prop (used by the kit) sets styles through CSSOM, so `style-src 'self'` should hold; verify in a production build and do not add `'unsafe-inline'` without finding the cause.
- XSS: no `dangerouslySetInnerHTML`, no markdown rendering of PR or commit text in v1.
- Links: allow only `https:` (GitHub) and explicitly listed session-link schemes; `rel="noopener noreferrer"`. A web page must not launch a local command from a session link; show a copyable command instead.
- Bidi and control characters in untrusted names: strip or visibly escape, and isolate with `<bdi>`.
- Never send GitHub or Plane tokens to the browser. Redact credentials in remote URLs. No conversation text (per plan).
- The kit's CSS validation covers only values passed through the kit; pass it theme constants, never repo data.
- Dependencies: lockfile, `npm ci`, `npm audit` in the gate; no analytics.

## 8. Phase 5 done when
Tests pass; four themes plus System pass the contrast test and axe; queue sorting and N/All match CLI output on the same fixture; CSP and Host/Origin rejection tests pass; production build makes no external request.

## 9. Open items
- API shape in 3.6 depends on phase 4.
- Vendored tarball versus publishing the kit under a new npm name.
- Theme display names given the trademark point.
- Fonts listed are suggestions; confirm licences when downloading.
- Nothing here was run in a browser; kit behaviour comes from reading source.
