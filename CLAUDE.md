# obsidian-db

Python tools for syncing meeting transcripts into Obsidian and accessing notes via MCP.

## Project Structure
- `obsidian_rest.py` — shared REST API client for the Obsidian Local REST API plugin
- `zoom_to_obsidian.py` — syncs Zoom meeting transcripts into Obsidian
- `gmeet_to_obsidian.py` — syncs Google Meet transcripts from Drive into Obsidian
- `.mcp.json` — MCP server config using mcp-obsidian for Claude access

## Vault Path
`/Users/jordan/Library/CloudStorage/GoogleDrive-jordan.shaw@sproutsocial.com/My Drive/Obsidian/jordan-sprout-vault`

Note: Claude Code's sandbox cannot access Google Drive paths directly. The user runs the sync scripts manually from their terminal.

## Stack
- Python 3 (requests, google-auth-oauthlib, google-api-python-client)
- Obsidian Local REST API plugin (HTTPS on localhost:27124)
- mcp-obsidian MCP server
