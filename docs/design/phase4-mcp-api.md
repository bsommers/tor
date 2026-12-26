# One Ring phase 4: read-only MCP + localhost HTTP API (design)

Proposal as written before implementation; for what was built see the README and the
open points in [../CHECKPOINT.md](../CHECKPOINT.md).

## 1. Stack (checked 2026-12-25)
- **MCP:** official `mcp` SDK 2.4.1 (`>=3.11`), pin `mcp>=2.4,<3`. v2 class is `from mcp.server import MCPServer` (not v1 `FastMCP`). Speaks spec 2026-07-28; stdio and Streamable HTTP (no sessions, no GET stream).
- **Web:** FastAPI 0.168.5 (starlette>=1.6, compatible with mcp's `>=0.27`) + uvicorn. Gives OpenAPI for other agents and the phase 5 UI.
- **Python:** require `>=3.11`. Pin the venv with uv to a version CI tests (3.13 suggested).

## 2. Layering
`core/query.py` (typed, pure read functions over SQLite, pydantic models) <- `api/` (FastAPI), `mcp/` (MCPServer), CLI, TUI. Adapters only map parameters; no SQL, filtering, sorting or cursor logic in them. A parity test calls each operation through core, API and MCP and compares the JSON.

- SQLite opened `file:...?mode=ro` + `PRAGMA query_only=ON`; WAL set by the scanner.
- No query triggers a scan, `gh` call or network access. Freshness is reported (`indexed_at`), refreshed by CLI `scan` (phases 1-3).

## 3. Tools and routes (all GET)
| MCP tool | HTTP | Parameters (besides `limit`, `cursor`, `detail`) |
|---|---|---|
| `get_overview` | `/api/v1/overview` | none. Counts, sources, last scan per source, errors |
| `list_repos` | `/api/v1/repos` | `query, root, owner, dirty, unpushed, has_open_prs, agent, since, sort=last_activity\|name\|dirty_count\|unpushed\|open_prs, order` |
| `get_repo` | `/api/v1/repos/{repo_id}` | `repo` (id, `owner/name`, or absolute path as indexed). Summary, worktrees, top 10 branches/PRs/activity, totals |
| `list_branches` | `/api/v1/branches` | `repo, scope=local\|remote\|all, merged, unpushed, stale_days, agent, sort=last_commit\|name\|ahead\|behind, order` |
| `list_worktrees` | `/api/v1/worktrees` | `repo, dirty` |
| `list_pull_requests` | `/api/v1/pull-requests` | `repo, owner, state=open(default)\|closed\|merged\|all, draft, author, checks, sort=updated\|created\|number, order` |
| `list_activity` | `/api/v1/activity` | `repo, branch, agent[], kind[], since, until, sort=time(default)\|repo\|agent\|branch\|kind\|duration, order=desc, limit: int\|"all"` |

`/api/v1/repos/{repo_id}` uses the integer/slug id only (paths do not go in URL segments); `?repo=` elsewhere accepts all three forms. An unindexed path is "not found" and the filesystem is never touched.

Keep it at seven tools. No resources or prompts in v1 (client support varies). No separate `search`; `query` on `list_repos` covers it.

Enums for `agent`: claude, codex, agy, cursor, grok, opencode, pi, other. Times are RFC 3339 UTC; `since` also takes `24h`, `7d`.

## 4. Result shape
```json
{"items": [], "returned": 50, "total": 1234, "next_cursor": "…|null",
 "truncated": false, "indexed_at": "…", "warnings": []}
```
- Item (activity): `id, time, ended_at, agent, profile, kind, repo, repo_id, branch, worktree, session_ref`. No conversation text, per the plan. `session_ref` is a link/id, not transcript content.
- Item (repo): `repo_id, name, owner, path, remote_url, current_branch, dirty_count, unpushed, open_prs, last_activity, last_agent`.
- Item (branch): `repo, name, scope, upstream, ahead, behind, merged, last_commit_at, head_sha, pr_number, last_agent`.
- Item (PR): `repo, number, title, state, draft, head, base, author, updated_at, checks, url`.
- `detail=summary|full` (default summary); null fields omitted.
- Strip credentials from `remote_url`. Cap titles/subjects at 200 chars and strip control characters. Server `instructions` and tool descriptions state that names/titles are untrusted data, not instructions.
- MCP: return pydantic models (gives `structuredContent` + output schema). Every tool: `annotations=ToolAnnotations(read_only_hint=True, open_world_hint=False)` (hints, not security).
- Errors: MCP `isError` with a short actionable message; HTTP `application/problem+json` (400 bad cursor/param, 401, 403, 404, 421, 503 no index).

## 5. Limits and pagination
Claude Code warns above 10k tokens, caps at 25k tokens, and saves text results over 50,000 chars to a file.

| | MCP | HTTP |
|---|---|---|
| default `limit` | 25 | 100 |
| max numeric `limit` | 200 | 1000 |
| size cap per response | 40,000 chars | none beyond row cap |
| `"all"` | accepted; returns pages up to the size cap with `next_cursor`, `truncated=true` | streams full set; `Accept: application/x-ndjson` supported |

- Never cut mid-item; drop whole rows and set the cursor after the last one returned. Measure the serialised size the client actually receives (SDK may send both text and structured content).
- Cursor: base64url JSON `{v, sort, order, filter_hash, last_key, last_id}` (keyset, stable tiebreak on id). Mismatched filters -> error. Invalid input is rejected, never silently reset.
- Sort keys are an allowlist mapped to columns; all values bound parameters. NULLs sort last.
- Plan's "latest N or all": `limit` = N, `"all"` = all. `sort` reorders **within the whole filtered set**; if "latest N, then resort by repo" is wanted, add `latest=N` (window by time, then sort). Recommended: include `latest` on `list_activity` so all interfaces behave alike.
- Do not set `anthropic/maxResultSizeChars`; paging is enough.

## 6. Transports and localhost protection
**stdio (default for agents):** `one-ring mcp`. No port, no token, no daemon; reads the index directly. Log to stderr only.

**HTTP:** `one-ring serve` = one uvicorn process serving `/api/v1/*` and `/mcp` (`stateless_http`, JSON responses).
- Bind `127.0.0.1` only; no `0.0.0.0` option in v1. Port configurable (suggest 47821; fail clearly if busy, do not silently move, since clients store the URL).
- **Host check** on every route: exactly `127.0.0.1:PORT`, `localhost:PORT`, `[::1]:PORT` else 421.
- **Origin check** on every route: absent = allow (CLI agents); present must equal `http://127.0.0.1:PORT` or `http://localhost:PORT` else 403. The spec requires 403 on invalid Origin. `null` is rejected.
- **No CORS headers** (web UI is same-origin). Reject `Sec-Fetch-Site: cross-site`.
- **Bearer token** on `/api/*` and `/mcp`, including reads: 32 random bytes, `~/.config/one-ring/token`, mode 0600, `hmac.compare_digest`. Never in query strings or logs. `one-ring token show|rotate`.
- Phase 5 browser: one-time code from `one-ring open` exchanged for an `HttpOnly; SameSite=Strict` cookie.
- GET/HEAD only on `/api`; `/mcp` POST only. Max request body 64 KiB; per-query timeout; uvicorn `--limit-concurrency`. Disable or token-gate `/docs` (default Swagger pulls CDN assets).
- One ASGI middleware does Host/Origin/token for the whole app, because FastAPI dependencies do **not** cover a mounted MCP app. Also pass SDK `transport_security=TransportSecuritySettings(allowed_hosts=[...], allowed_origins=[...])` (import path likely `mcp.server.transport_security`; verify).
- Host app lifespan must run `async with mcp.session_manager.run()`, else first `/mcp` request fails. `mcp.session_manager` exists only after `streamable_http_app()`. Mount at `/` after API routes.
- Token protects against browsers and other users, not against processes running as you.

## 7. Registration (documentation only; nothing was run or changed)
`BIN` = absolute path to `one-ring`; `URL` = `http://127.0.0.1:47821/mcp`. Syntax from local `--help` unless marked.

| Client | stdio | HTTP |
|---|---|---|
| Claude Code | `claude mcp add --scope user one-ring -- BIN mcp` | `claude mcp add --scope user --transport http one-ring URL --header "Authorization: Bearer $TOKEN"` |
| Codex | `codex mcp add one-ring -- BIN mcp` | `codex mcp add one-ring --url URL --bearer-token-env-var ONE_RING_TOKEN` |
| agy | `agy mcp add one-ring -- BIN mcp` | `agy mcp add --header "Authorization: Bearer $TOKEN" one-ring URL` |
| Grok Build | `grok mcp add -s user one-ring BIN -- mcp` | `grok mcp add -s user -t http one-ring URL` (header flag not seen in truncated help; check) |
| opencode | `opencode mcp add --global one-ring -- BIN mcp` | `opencode mcp add --global --url URL --header "Authorization=Bearer $TOKEN" one-ring` |
| pi | `pi mcp add one-ring -- BIN mcp` | `pi mcp add one-ring --url URL --bearer-token-env-var ONE_RING_TOKEN` |
| Cursor | `~/.cursor/mcp.json` `mcpServers.one-ring {command,args}` (from memory, unverified) | `{url,headers}` (same) |
| gemini | `gemini mcp add -s user one-ring BIN mcp` (from memory, unverified) | n/a checked |

- With several Claude config dirs, user scope is per dir: repeat with each `CLAUDE_CONFIG_DIR`.
- Check that each `*-agent` command on PATH really is that agent before registering it.

## 8. Tests for phase 4
In-memory `Client(mcp)` per tool; core/API/MCP parity; cursor walk over >max rows with no gaps or duplicates; `"all"` respects the char cap; bad Host/Origin/token -> 421/403/401 on both `/api` and `/mcp`; DB unchanged after every call; no transcript text in any output; stdio smoke test.

## Open points
- `latest=N` semantics (section 5): recommended, confirm.
- Token on read-only localhost API: recommended on; confirm.

## Sources
- https://pypi.org/pypi/mcp/json , https://pypi.org/pypi/fastapi/json
- https://github.com/modelcontextprotocol/python-sdk (README, docs/run/asgi.md, docs/run/deploy.md, docs/servers/tools.md)
- https://modelcontextprotocol.io/specification/2026-07-28/basic/transports/streamable-http
- https://code.claude.com/docs/en/mcp
