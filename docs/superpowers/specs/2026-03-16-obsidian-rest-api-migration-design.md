# Obsidian REST API Migration Design

## Summary

Replace the SQLite sync pipeline with direct Obsidian vault access via the Local REST API plugin. Rewrite the Zoom transcript sync to use the REST API, and add a new Google Meet transcript sync that pulls transcripts from Google Drive API and writes them through the same REST API.

## Goals

- Claude reads/writes notes directly through `mcp-obsidian` — no intermediate database
- All transcript syncs write through the Obsidian REST API (unified write path)
- New Google Meet transcript ingestion via Google Drive API
- Remove the SQLite sync layer entirely

## Non-Goals

- Migrating existing data from SQLite (it's a read cache, nothing unique)
- Supporting offline/Obsidian-not-running scenarios (accepted constraint)
- Syncing from other meeting tools beyond Zoom and Google Meet

## Architecture

```
┌─────────────┐     ┌──────────────────────┐     ┌──────────────┐
│ Claude Code  │────▶│ mcp-obsidian (MCP)   │────▶│              │
└─────────────┘     └──────────────────────┘     │  Obsidian    │
                                                  │  Local REST  │
┌─────────────┐     ┌──────────────────────┐     │  API Plugin  │
│ Zoom (local) │────▶│ zoom_to_obsidian.py  │────▶│  :27124      │
└─────────────┘     └──────────────────────┘     │              │
                                                  │              │
┌─────────────┐     ┌──────────────────────┐     │              │
│ Google Drive │────▶│ gmeet_to_obsidian.py │────▶│              │
│ API          │     └──────────────────────┘     └──────────────┘
└─────────────┘
```

## Components

### 1. MCP Server Swap

Replace `mcp-server-sqlite` with `mcp-obsidian` in `.mcp.json`.

**Target `.mcp.json`:**
```json
{
  "mcpServers": {
    "obsidian": {
      "command": "uvx",
      "args": ["mcp-obsidian"],
      "env": {
        "OBSIDIAN_API_KEY": "${OBSIDIAN_REST_API_KEY}"
      }
    }
  }
}
```

Note: The exact env var name and args may need adjustment based on `mcp-obsidian` docs. The API key is read from the `OBSIDIAN_REST_API_KEY` environment variable — never hardcoded.

**Removed:**
- `obsidian_to_sqlite.py`
- SQLite database at `~/.local/share/obsidian-db/obsidian.db`
- Cron entry for `obsidian_to_sqlite.py`

### 2. Shared REST API Client (`obsidian_rest.py`)

Small module encapsulating Obsidian REST API calls. Used by both sync scripts.

**Functions:**
- `get_note(path) -> str` — read a note's content (GET `/vault/{path}`)
- `create_note(path, content) -> None` — create a new note (PUT `/vault/{path}`)
- `update_note(path, content) -> None` — replace a note's full content (PUT `/vault/{path}`)
- `append_to_note(path, content) -> None` — append content to an existing note (PATCH `/vault/{path}`)
- `note_exists(path) -> bool` — check if a note exists (HEAD `/vault/{path}`)
- `find_note(folder, date_prefix, title_keywords) -> str | None` — search-based fuzzy matching. Uses the REST API search endpoint to find notes in `folder` matching `date_prefix`, then applies word-overlap scoring (75% threshold) against `title_keywords`. Returns the path of the best match, or `None`.

**Connectivity check:**
- `check_connection() -> bool` — verifies Obsidian REST API is reachable. Called once at startup by both sync scripts. If unreachable, logs a warning and the script exits cleanly (no crash, no retry). This is the single place where "Obsidian not running" is handled.

**Configuration:**
- Reads `OBSIDIAN_REST_API_KEY` from env
- Reads `OBSIDIAN_REST_URL` from env (default `http://localhost:27124`)

**Dependencies:** `requests`

### 3. Zoom Sync Rewrite (`zoom_to_obsidian.py`)

Same behavior as current script with the write path changed.

**Unchanged:**
- Scans `~/Documents/Zoom/` for meeting folders
- Parses `meeting_saved_closed_caption.txt` transcripts
- Formats markdown with frontmatter (`source: zoom`, `type: meeting`)
- State tracking via `~/.local/share/obsidian-sync/zoom_sync_state.json`
- Runs on cron

**Changed:**
- Calls `obsidian_rest.check_connection()` at startup; exits if unreachable
- Writes via `obsidian_rest.create_note()` / `obsidian_rest.update_note()` instead of `Path.write_text()`
- For existing notes: uses `obsidian_rest.find_note("Meetings", date, title_words)` for fuzzy matching (preserves current 75%-overlap behavior), then `obsidian_rest.get_note()` to read content, replaces transcript section, writes back via `update_note()`
- If no fuzzy match found, creates new note via `create_note()`
- Note path prefix `Meetings/` is hardcoded (matches current behavior)

**Removed:**
- Direct filesystem writes to the vault folder
- `find_existing_note()` filesystem scan — replaced by `obsidian_rest.find_note()`

### 4. Google Meet Sync (`gmeet_to_obsidian.py` — new)

**Auth:**
- OAuth 2.0 with offline access (refresh token)
- Credentials file path from `GOOGLE_CREDENTIALS_FILE` env var
- Token stored at `~/.local/share/obsidian-sync/gmeet_token.json`
- First-run auth is a manual one-time step: run `python3 gmeet_to_obsidian.py --auth` to open browser and complete OAuth consent. This must be done before cron can run the script.
- If the refresh token expires or is revoked, the script logs an error and exits. Re-run `--auth` manually to re-authorize.
- Scopes: `drive.readonly` (read transcripts only)

**Discovery:**
- Uses Google Drive API v3 `files.list` to find Meet transcript files
- Searches both "My Drive" and "Shared with me" (`sharedWithMe = true` in query)
- Filters by: MIME type (Google Doc), name pattern (Meet transcript naming convention), modified time > last sync time
- Pagination for large result sets
- On Drive API errors (403/429 rate limits, 5xx), logs warning and exits cleanly (same pattern as Obsidian-unreachable)

**Parsing:**
- Exports Google Doc as plain text via Drive API `files.export`
- Transcript format (confirmed from sample):
  - Header line: `<Title> - <YYYY>/<MM>/<DD> <HH>:<MM> <TZ> - Transcript`
  - `Attendees` section: comma-separated full names
  - `Transcript` section: lines of `Speaker Name: text`, with occasional bare timestamp markers (e.g. `00:05:00`) interspersed
  - Footer: `Meeting ended after HH:MM:SS`
- Parser extracts: title, date/time, attendees list, and speaker/text segments
- Timestamp markers and empty lines are stripped; consecutive segments from the same speaker are merged (same logic as Zoom parser)
- Falls back to raw text if parsing fails

**Note creation:**
- Calls `obsidian_rest.check_connection()` at startup
- Writes to `Meetings/` folder in vault via `obsidian_rest.create_note()`
- Frontmatter: `date`, `time`, `type: meeting`, `source: google-meet`, `tags: [google-meet, meeting]`
- Same markdown structure as zoom notes (Meeting Details + Transcript sections)
- For updates: uses `find_note()` for fuzzy matching, then reads and replaces transcript section via `update_note()`

**State tracking:**
- `~/.local/share/obsidian-sync/gmeet_sync_state.json`
- Maps Google Drive file ID → last synced modified time
- Prevents re-processing unchanged transcripts

**Cron:** Separate cron entry, runs every 2 minutes (same as zoom sync).

**Dependencies:** `google-auth-oauthlib`, `google-api-python-client`

### 5. Dependency Management

- `requirements.txt` with: `requests`, `google-auth-oauthlib`, `google-api-python-client`
- Installed in a project venv (not global pyenv)
- Cron entries must use the venv Python:
  ```
  */2 * * * * /Users/jordan/src/obsidian-db/.venv/bin/python3 /Users/jordan/src/obsidian-db/zoom_to_obsidian.py
  */2 * * * * /Users/jordan/src/obsidian-db/.venv/bin/python3 /Users/jordan/src/obsidian-db/gmeet_to_obsidian.py
  ```

## File Changes

| Action | File |
|--------|------|
| Create | `obsidian_rest.py` |
| Rewrite | `zoom_to_obsidian.py` |
| Create | `gmeet_to_obsidian.py` |
| Rewrite | `.mcp.json` |
| Create | `requirements.txt` |
| Delete | `obsidian_to_sqlite.py` |
| Remove | Cron entry for `obsidian_to_sqlite.py` |
| Rename | State dir from `~/.local/share/obsidian-db/` to `~/.local/share/obsidian-sync/` |

## Open Questions

1. **`mcp-obsidian` exact config** — the `.mcp.json` shape above is approximate. Need to verify the exact command, args, and env var names from the `mcp-obsidian` package docs before implementing.
