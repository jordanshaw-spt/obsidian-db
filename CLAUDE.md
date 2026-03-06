# obsidian-db

Python tool to load an Obsidian vault into a SQLite database with full-text search.

## Project Structure
- `obsidian_to_sqlite.py` — main script that parses vault and loads into SQLite
- Database output: `~/.local/share/obsidian-db/obsidian.db` (configurable via `--db`)

## Vault Path
`/Users/jordan/Library/CloudStorage/GoogleDrive-jordan.shaw@sproutsocial.com/My Drive/Obsidian/jordan-sprout-vault`

Note: Claude Code's sandbox cannot access Google Drive paths directly. The user runs the sync script manually from their terminal.

## Stack
- Python 3 (stdlib only — sqlite3, pathlib, re)
- SQLite with FTS5 for full-text search
