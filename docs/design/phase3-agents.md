# Phase 3: agent session stores (inspected structure only, 2026-12-25)

[U] = unverified (inferred from names, or not checked). Open sqlite with `mode=ro`.

| Agent | Source | session id | cwd | branch | start / end |
|---|---|---|---|---|---|
| Claude (`~/.claude*`) | `projects/<slug>/<uuid>.jsonl`; subagents in `<uuid>/subagents/*.jsonl` | file stem / `sessionId` | `cwd` | `gitBranch` (present in all sampled; may change mid-session [U]) | first / last line `timestamp` [U]; mtime as fallback |
| Claude live | `sessions/<pid>.json` | `sessionId` | `cwd` | none | `startedAt` / `updatedAt`; `pid` for liveness |
| Codex | `state_5.sqlite` table `threads` | `id` | `cwd` | `git_branch` (not always set), also `git_origin_url`, `git_sha` | `created_at_ms` / `updated_at_ms` |
| Codex fallback | `sessions/Y/M/D/rollout-*.jsonl`, line 1 `session_meta.payload` | `session_id`/`id` | `cwd` | `git.branch` (optional) | `timestamp` / last line or mtime |
| Antigravity CLI | `~/.gemini/antigravity-cli/conversation_summaries.db` | `conversation_id` (`parent_conversation_id`) | `workspace_uris` (JSON array of file:// URIs) | none found | start: first `created_at` in `brain/<id>/.system_generated/logs/transcript*.jsonl` [U] / `last_modified_time` |
| Antigravity IDE | `~/.gemini/antigravity/conversation_summaries.db` (overlap with CLI [U], dedupe by id) | same | same | none found | same |
| Cursor | `~/.cursor/chats/<hash>/<uuid>/meta.json` | dir name | `cwd` | none per session | `createdAtMs` / `updatedAtMs` |
| Cursor (no meta.json) | `chats/*/*/store.db`, `meta` row 0 = hex JSON; `projects/<slug>/agent-transcripts/<id>/` | `agentId` | slug only, lossy [U] | none | `createdAt` / mtime |
| Grok Build | `~/.grok/sessions/<url-encoded cwd>/<uuid>/summary.json` | `info.id` | `info.cwd` (`git_root_dir`) | `head_branch` (`git_remotes`, `head_commit`) | `created_at` / `last_active_at` |
| Grok other | `active_sessions.json` (live: `session_id,cwd,pid,opened_at`); `sessions/session_search.sqlite` `session_docs(session_id,cwd,updated_at)`; `<cwd>/prompt_history.jsonl` (`session_id,timestamp`) | | | none | |
| opencode | `~/.local/share/opencode/opencode.db` `session` and `session_v2`; union and dedupe by id [U] | `id` (`parent_id`) | `directory` | none | `time_created` / `time_updated` (ms) |
| pi | `~/.pi/agent/sessions/--<cwd slug>--/<ts>_<uuid>.jsonl`, line 1 `type=session` | `id` | `cwd` | none | `timestamp` / last line `timestamp` [U] |
| Gemini CLI | `~/.gemini/tmp/<project>/chats/session-*.json` | `sessionId` | not in file; `projectHash`, `.project_root`, `~/.gemini/projects.json` mapping [U] | none | `startTime` / `lastUpdated` |

Notes
- Cursor IDE `~/.config/Cursor*/.../state.vscdb`: not present. `~/.cursor/ai-tracking/ai-code-tracking.db` has `scored_commits(commitHash,branchName)` and `conversation_summaries(conversationId,model,updatedAt)`; no verified session-to-branch link.
- Where branch is missing, infer from repo reflog for the session time window and label it "inferred".
- Repo = git root of cwd; worktrees need `git rev-parse --git-common-dir`; deleted dirs stay unresolved.
- Do not read/emit: opencode `account`/`credential`/`env_secret` tables; any auth/token files; titles/previews/first-message columns may hold conversation text.

## Reuse
An existing local tracker already parses Claude and Antigravity sessions (home
discovery, path jail, workspace and time normalisers); port those ideas.

## As built (checked against real stores)

- [U] items confirmed: Claude first and last line timestamps; Antigravity transcript
  `created_at` for the start; the two Antigravity databases overlap (CLI copy wins);
  opencode `session` and `session_v2` are united by id.
- Cursor chat folders are named by the MD5 of the working directory, so `meta.json`
  is not needed for the directory. `store.db` `subagentInfo.parentAgentId` marks
  subagents. `agent-transcripts` repeats the chats and is not read.
- Gemini `projectHash` is the SHA-256 of the directory.
- Qwen Code was added; it writes Claude-like JSONL without a branch.
