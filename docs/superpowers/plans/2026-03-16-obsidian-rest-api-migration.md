# Obsidian REST API Migration Implementation Plan

> **For agentic workers:** REQUIRED: Use superpowers:subagent-driven-development (if subagents available) or superpowers:executing-plans to implement this plan. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace SQLite sync with direct Obsidian REST API access, rewrite Zoom sync, and add Google Meet transcript sync.

**Architecture:** All reads/writes go through the Obsidian Local REST API plugin (HTTPS on localhost:27124). A shared Python client (`obsidian_rest.py`) wraps the HTTP calls. Two cron scripts (zoom, gmeet) use this client to create/update meeting notes. Claude accesses notes via `mcp-obsidian` MCP server.

**Tech Stack:** Python 3, requests, google-auth-oauthlib, google-api-python-client, Obsidian Local REST API plugin, mcp-obsidian

**Spec:** `docs/superpowers/specs/2026-03-16-obsidian-rest-api-migration-design.md`

---

## File Structure

| File | Responsibility |
|------|---------------|
| `obsidian_rest.py` | Shared REST API client (auth, CRUD, search, connectivity) |
| `zoom_to_obsidian.py` | Zoom transcript sync (rewrite — REST API writes) |
| `gmeet_to_obsidian.py` | Google Meet transcript sync (new — Drive API + REST API writes) |
| `requirements.txt` | Python dependencies |
| `.mcp.json` | MCP server config (swap to mcp-obsidian) |
| `.env` | Environment variables (API keys, paths) |
| `tests/test_obsidian_rest.py` | Tests for REST client |
| `tests/test_zoom_to_obsidian.py` | Tests for Zoom sync logic |
| `tests/test_gmeet_to_obsidian.py` | Tests for Google Meet sync logic |

**Deleted:**
| `obsidian_to_sqlite.py` | Replaced by mcp-obsidian |

---

## Chunk 1: Project Setup and Shared REST Client

### Task 1: Project Setup

**Files:**
- Create: `requirements.txt`
- Modify: `.env`
- Modify: `.gitignore`

- [ ] **Step 1: Create requirements.txt**

```
requests
google-auth-oauthlib
google-api-python-client
pytest
```

- [ ] **Step 2: Create venv and install dependencies**

Run:
```bash
cd /Users/jordan/src/obsidian-db
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
```

- [ ] **Step 3: Update .gitignore**

Add these lines:
```
.venv/
.idea/
__pycache__/
gmeet_token.json
```

- [ ] **Step 4: Update .env with new variables**

Add to `.env` (keep existing `OBSIDIAN_VAULT`):
```
OBSIDIAN_REST_API_KEY=<key from Obsidian Local REST API plugin settings>
OBSIDIAN_REST_URL=https://127.0.0.1:27124
GOOGLE_CREDENTIALS_FILE=/Users/jordan/.local/share/obsidian-sync/google_credentials.json
```

Note: The API key value comes from the Obsidian plugin settings. Do not hardcode it in any Python file.

- [ ] **Step 5: Commit**

```bash
git add requirements.txt .gitignore
git commit -m "add requirements.txt and update gitignore for REST API migration"
```

Do NOT commit `.env` (it's in `.gitignore`).

---

### Task 2: Shared REST Client — Core CRUD

**Files:**
- Create: `obsidian_rest.py`
- Create: `tests/test_obsidian_rest.py`

**Important API details:**
- Base URL is HTTPS with a self-signed cert. All requests need `verify=False` (or fetch cert from `GET /obsidian-local-rest-api.crt`). Use `verify=False` for simplicity.
- Auth header: `Authorization: Bearer {API_KEY}`
- `PUT /vault/{path}` — creates or replaces a note. Body is raw markdown. Content-Type: `text/markdown`. Returns 204.
- `GET /vault/{path}` — reads a note. Accept: `text/markdown` for raw content. Returns 404 if missing.
- `POST /vault/{path}` — appends to a note. Body is content to append. Content-Type: `text/markdown`. Returns 204.
- `POST /search/simple/?query={query}&contextLength=100` — full-text search. Returns array of `{filename, matches, score}`.
- `GET /vault/{directory}/` (trailing slash) — lists files in a directory.

- [ ] **Step 1: Write failing tests for check_connection, get_note, create_note, update_note, append_to_note, note_exists**

Create `tests/__init__.py` (empty) and `tests/test_obsidian_rest.py`:

```python
import os
import pytest
from unittest.mock import patch, MagicMock
import obsidian_rest


@pytest.fixture
def mock_env():
    with patch.dict(os.environ, {
        "OBSIDIAN_REST_API_KEY": "test-key",
        "OBSIDIAN_REST_URL": "https://127.0.0.1:27124",
    }):
        yield


class TestCheckConnection:
    def test_returns_true_when_reachable(self, mock_env):
        with patch("obsidian_rest.requests.get") as mock_get:
            mock_get.return_value = MagicMock(status_code=200)
            assert obsidian_rest.check_connection() is True
            mock_get.assert_called_once_with(
                "https://127.0.0.1:27124/",
                headers={"Authorization": "Bearer test-key"},
                verify=False,
                timeout=5,
            )

    def test_returns_false_on_connection_error(self, mock_env):
        with patch("obsidian_rest.requests.get") as mock_get:
            mock_get.side_effect = obsidian_rest.requests.ConnectionError
            assert obsidian_rest.check_connection() is False


class TestGetNote:
    def test_returns_content(self, mock_env):
        with patch("obsidian_rest.requests.get") as mock_get:
            mock_get.return_value = MagicMock(status_code=200, text="# Hello")
            result = obsidian_rest.get_note("Meetings/test.md")
            assert result == "# Hello"
            mock_get.assert_called_once_with(
                "https://127.0.0.1:27124/vault/Meetings/test.md",
                headers={
                    "Authorization": "Bearer test-key",
                    "Accept": "text/markdown",
                },
                verify=False,
                timeout=10,
            )

    def test_returns_none_on_404(self, mock_env):
        with patch("obsidian_rest.requests.get") as mock_get:
            mock_get.return_value = MagicMock(status_code=404)
            result = obsidian_rest.get_note("nonexistent.md")
            assert result is None


class TestCreateNote:
    def test_creates_note(self, mock_env):
        with patch("obsidian_rest.requests.put") as mock_put:
            mock_put.return_value = MagicMock(status_code=204)
            obsidian_rest.create_note("Meetings/new.md", "# New Note")
            mock_put.assert_called_once_with(
                "https://127.0.0.1:27124/vault/Meetings/new.md",
                headers={
                    "Authorization": "Bearer test-key",
                    "Content-Type": "text/markdown",
                },
                data="# New Note".encode("utf-8"),
                verify=False,
                timeout=10,
            )


class TestUpdateNote:
    def test_updates_note(self, mock_env):
        with patch("obsidian_rest.requests.put") as mock_put:
            mock_put.return_value = MagicMock(status_code=204)
            obsidian_rest.update_note("Meetings/existing.md", "# Updated")
            mock_put.assert_called_once_with(
                "https://127.0.0.1:27124/vault/Meetings/existing.md",
                headers={
                    "Authorization": "Bearer test-key",
                    "Content-Type": "text/markdown",
                },
                data="# Updated".encode("utf-8"),
                verify=False,
                timeout=10,
            )


class TestAppendToNote:
    def test_appends_content(self, mock_env):
        with patch("obsidian_rest.requests.post") as mock_post:
            mock_post.return_value = MagicMock(status_code=204)
            obsidian_rest.append_to_note("Meetings/existing.md", "\n## New Section")
            mock_post.assert_called_once_with(
                "https://127.0.0.1:27124/vault/Meetings/existing.md",
                headers={
                    "Authorization": "Bearer test-key",
                    "Content-Type": "text/markdown",
                },
                data="\n## New Section".encode("utf-8"),
                verify=False,
                timeout=10,
            )


class TestNoteExists:
    def test_returns_true_when_exists(self, mock_env):
        with patch("obsidian_rest.requests.head") as mock_head:
            mock_head.return_value = MagicMock(status_code=200)
            assert obsidian_rest.note_exists("Meetings/test.md") is True
            mock_head.assert_called_once_with(
                "https://127.0.0.1:27124/vault/Meetings/test.md",
                headers={"Authorization": "Bearer test-key"},
                verify=False,
                timeout=10,
            )

    def test_returns_false_on_404(self, mock_env):
        with patch("obsidian_rest.requests.head") as mock_head:
            mock_head.return_value = MagicMock(status_code=404)
            assert obsidian_rest.note_exists("Meetings/test.md") is False
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `.venv/bin/pytest tests/test_obsidian_rest.py -v`
Expected: FAIL — `obsidian_rest` module not found

- [ ] **Step 3: Implement obsidian_rest.py**

Create `obsidian_rest.py`:

```python
import logging
import os
import urllib3

import requests

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

log = logging.getLogger("obsidian-rest")


def _api_key():
    key = os.environ.get("OBSIDIAN_REST_API_KEY")
    if not key:
        raise RuntimeError("OBSIDIAN_REST_API_KEY environment variable is not set")
    return key


def _base_url():
    return os.environ.get("OBSIDIAN_REST_URL", "https://127.0.0.1:27124")


def _auth_headers():
    return {"Authorization": f"Bearer {_api_key()}"}


def check_connection():
    try:
        resp = requests.get(
            f"{_base_url()}/",
            headers=_auth_headers(),
            verify=False,
            timeout=5,
        )
        return resp.status_code == 200
    except requests.ConnectionError:
        return False


def get_note(path):
    resp = requests.get(
        f"{_base_url()}/vault/{path}",
        headers={**_auth_headers(), "Accept": "text/markdown"},
        verify=False,
        timeout=10,
    )
    if resp.status_code == 404:
        return None
    resp.raise_for_status()
    return resp.text


def create_note(path, content):
    resp = requests.put(
        f"{_base_url()}/vault/{path}",
        headers={**_auth_headers(), "Content-Type": "text/markdown"},
        data=content.encode("utf-8"),
        verify=False,
        timeout=10,
    )
    resp.raise_for_status()


def update_note(path, content):
    resp = requests.put(
        f"{_base_url()}/vault/{path}",
        headers={**_auth_headers(), "Content-Type": "text/markdown"},
        data=content.encode("utf-8"),
        verify=False,
        timeout=10,
    )
    resp.raise_for_status()


def append_to_note(path, content):
    resp = requests.post(
        f"{_base_url()}/vault/{path}",
        headers={**_auth_headers(), "Content-Type": "text/markdown"},
        data=content.encode("utf-8"),
        verify=False,
        timeout=10,
    )
    resp.raise_for_status()


def note_exists(path):
    resp = requests.head(
        f"{_base_url()}/vault/{path}",
        headers=_auth_headers(),
        verify=False,
        timeout=10,
    )
    return resp.status_code != 404


def search(query):
    resp = requests.post(
        f"{_base_url()}/search/simple/",
        params={"query": query, "contextLength": 100},
        headers=_auth_headers(),
        verify=False,
        timeout=10,
    )
    resp.raise_for_status()
    return resp.json()


def find_note(folder, date_prefix, title_keywords):
    results = search(f"{date_prefix} {' '.join(title_keywords)}")
    title_words = set(w.lower() for w in title_keywords)
    best_match = None
    best_score = 0.0

    for result in results:
        filename = result.get("filename", "")
        if not filename.startswith(folder):
            continue
        if date_prefix not in filename:
            continue

        stem = filename.rsplit("/", 1)[-1]
        if stem.endswith(".md"):
            stem = stem[:-3]
        note_title_part = stem[len(date_prefix):].strip(" -").lower()
        note_words = set(note_title_part.split())

        if not note_words or not title_words:
            continue

        overlap = title_words & note_words
        score = len(overlap) / min(len(title_words), len(note_words))

        if score >= 0.75 and score > best_score:
            best_score = score
            best_match = filename

    return best_match
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `.venv/bin/pytest tests/test_obsidian_rest.py -v`
Expected: All PASS

- [ ] **Step 5: Commit**

```bash
git add obsidian_rest.py tests/__init__.py tests/test_obsidian_rest.py
git commit -m "add shared Obsidian REST API client with tests"
```

---

### Task 3: Shared REST Client — find_note fuzzy matching

**Files:**
- Modify: `tests/test_obsidian_rest.py`
- Already implemented in: `obsidian_rest.py`

- [ ] **Step 1: Write failing tests for find_note**

Add to `tests/test_obsidian_rest.py`:

```python
class TestFindNote:
    def test_finds_exact_match(self, mock_env):
        with patch("obsidian_rest.search") as mock_search:
            mock_search.return_value = [
                {"filename": "Meetings/2026-03-16 - Najee & Jordan Biweekly.md", "score": 1.0}
            ]
            result = obsidian_rest.find_note(
                "Meetings", "2026-03-16", ["Najee", "Jordan", "Biweekly"]
            )
            assert result == "Meetings/2026-03-16 - Najee & Jordan Biweekly.md"

    def test_returns_none_when_no_match(self, mock_env):
        with patch("obsidian_rest.search") as mock_search:
            mock_search.return_value = [
                {"filename": "Meetings/2026-03-16 - Unrelated Meeting.md", "score": 1.0}
            ]
            result = obsidian_rest.find_note(
                "Meetings", "2026-03-16", ["Najee", "Jordan", "Biweekly"]
            )
            assert result is None

    def test_ignores_notes_outside_folder(self, mock_env):
        with patch("obsidian_rest.search") as mock_search:
            mock_search.return_value = [
                {"filename": "Other/2026-03-16 - Najee & Jordan Biweekly.md", "score": 1.0}
            ]
            result = obsidian_rest.find_note(
                "Meetings", "2026-03-16", ["Najee", "Jordan", "Biweekly"]
            )
            assert result is None

    def test_fuzzy_match_with_75_percent_overlap(self, mock_env):
        with patch("obsidian_rest.search") as mock_search:
            mock_search.return_value = [
                {"filename": "Meetings/2026-03-16 - Najee Jordan 1on1.md", "score": 1.0}
            ]
            result = obsidian_rest.find_note(
                "Meetings", "2026-03-16", ["Najee", "Jordan"]
            )
            assert result == "Meetings/2026-03-16 - Najee Jordan 1on1.md"

    def test_returns_none_on_empty_results(self, mock_env):
        with patch("obsidian_rest.search") as mock_search:
            mock_search.return_value = []
            result = obsidian_rest.find_note(
                "Meetings", "2026-03-16", ["Najee", "Jordan"]
            )
            assert result is None
```

- [ ] **Step 2: Run tests to verify they pass**

Run: `.venv/bin/pytest tests/test_obsidian_rest.py::TestFindNote -v`
Expected: All PASS (implementation already exists from Task 2)

- [ ] **Step 3: Commit**

```bash
git add tests/test_obsidian_rest.py
git commit -m "add find_note fuzzy matching tests"
```

---

## Chunk 2: Zoom Sync Rewrite

### Task 4: Zoom Sync — Rewrite to use REST API

**Files:**
- Rewrite: `zoom_to_obsidian.py`
- Create: `tests/test_zoom_to_obsidian.py`

The current `zoom_to_obsidian.py` has these logical pieces:
1. Transcript parsing (`parse_folder_name`, `parse_transcript`) — unchanged
2. Markdown formatting (`format_transcript_section`, `format_new_note`) — unchanged
3. Note matching (`find_existing_note`) — replaced by `obsidian_rest.find_note`
4. Sync loop (`sync`) — rewritten to use REST API
5. State management (`load_state`, `save_state`) — path changes to `~/.local/share/obsidian-sync/`

- [ ] **Step 1: Write tests for the sync function with REST API calls**

Create `tests/test_zoom_to_obsidian.py`:

```python
import json
import os
import pytest
from pathlib import Path
from unittest.mock import patch, MagicMock, call
import zoom_to_obsidian


@pytest.fixture
def mock_env():
    with patch.dict(os.environ, {
        "OBSIDIAN_REST_API_KEY": "test-key",
        "OBSIDIAN_REST_URL": "https://127.0.0.1:27124",
    }):
        yield


@pytest.fixture
def zoom_dir(tmp_path):
    folder = tmp_path / "2026-03-16 11.30.00 Najee & Jordan - Biweekly 1 on 1"
    folder.mkdir()
    transcript = folder / "meeting_saved_closed_caption.txt"
    transcript.write_text(
        "[Jordan Shaw] 00:00:00\nHey how's it going\n"
        "[Najee Shuman] 00:00:05\nGood man\n"
    )
    return tmp_path


class TestParseTranscript:
    def test_parses_speakers_and_text(self):
        text = (
            "[Jordan Shaw] 00:00:00\nHey how's it going\n"
            "[Najee Shuman] 00:00:05\nGood man\n"
        )
        segments = zoom_to_obsidian.parse_transcript(text)
        assert len(segments) == 2
        assert segments[0] == ("Jordan Shaw", "Hey how's it going")
        assert segments[1] == ("Najee Shuman", "Good man")

    def test_merges_consecutive_same_speaker(self):
        text = (
            "[Jordan Shaw] 00:00:00\nFirst part\n"
            "[Jordan Shaw] 00:00:10\nSecond part\n"
        )
        segments = zoom_to_obsidian.parse_transcript(text)
        assert len(segments) == 1
        assert segments[0] == ("Jordan Shaw", "First part Second part")


class TestSyncCreatesNewNote:
    def test_creates_note_via_rest_api(self, mock_env, zoom_dir, tmp_path):
        state_file = tmp_path / "state.json"
        with (
            patch.object(zoom_to_obsidian, "ZOOM_DIR", zoom_dir),
            patch.object(zoom_to_obsidian, "STATE_FILE", state_file),
            patch("zoom_to_obsidian.obsidian_rest") as mock_rest,
        ):
            mock_rest.check_connection.return_value = True
            mock_rest.find_note.return_value = None

            zoom_to_obsidian.sync()

            mock_rest.create_note.assert_called_once()
            path_arg = mock_rest.create_note.call_args[0][0]
            assert path_arg.startswith("Meetings/")
            assert "2026-03-16" in path_arg

            content_arg = mock_rest.create_note.call_args[0][1]
            assert "source: zoom" in content_arg
            assert "Jordan Shaw" in content_arg


class TestSyncUpdatesExistingNote:
    def test_updates_existing_note_via_rest_api(self, mock_env, zoom_dir, tmp_path):
        state_file = tmp_path / "state.json"
        with (
            patch.object(zoom_to_obsidian, "ZOOM_DIR", zoom_dir),
            patch.object(zoom_to_obsidian, "STATE_FILE", state_file),
            patch("zoom_to_obsidian.obsidian_rest") as mock_rest,
        ):
            mock_rest.check_connection.return_value = True
            mock_rest.find_note.return_value = "Meetings/2026-03-16 - Najee & Jordan.md"
            mock_rest.get_note.return_value = (
                "---\ndate: 2026-03-16\n---\n\n# Najee & Jordan\n\nSome notes here\n"
            )

            zoom_to_obsidian.sync()

            mock_rest.update_note.assert_called_once()
            path_arg = mock_rest.update_note.call_args[0][0]
            assert path_arg == "Meetings/2026-03-16 - Najee & Jordan.md"


class TestSyncExitsWhenUnreachable:
    def test_exits_cleanly_when_obsidian_unreachable(self, mock_env, zoom_dir, tmp_path):
        state_file = tmp_path / "state.json"
        with (
            patch.object(zoom_to_obsidian, "ZOOM_DIR", zoom_dir),
            patch.object(zoom_to_obsidian, "STATE_FILE", state_file),
            patch("zoom_to_obsidian.obsidian_rest") as mock_rest,
        ):
            mock_rest.check_connection.return_value = False

            zoom_to_obsidian.sync()

            mock_rest.create_note.assert_not_called()
            mock_rest.update_note.assert_not_called()
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `.venv/bin/pytest tests/test_zoom_to_obsidian.py -v`
Expected: FAIL — new functions/signatures don't match yet

- [ ] **Step 3: Rewrite zoom_to_obsidian.py**

Rewrite `zoom_to_obsidian.py`. Keep the parsing and formatting functions unchanged. Replace the sync function:

```python
#!/usr/bin/env python3
"""Import Zoom meeting transcripts into an Obsidian vault as markdown notes.

Watches ~/Documents/Zoom/ for meeting folders containing transcript files
and creates corresponding notes in the vault via the Obsidian REST API.

Usage:
    python3 zoom_to_obsidian.py
"""

import json
import logging
import os
import re
import sys
from pathlib import Path

import obsidian_rest

log = logging.getLogger("zoom-to-obsidian")

ZOOM_DIR = Path.home() / "Documents" / "Zoom"
STATE_FILE = Path.home() / ".local" / "share" / "obsidian-sync" / "zoom_sync_state.json"
FOLDER_RE = re.compile(r"^(\d{4}-\d{2}-\d{2}) (\d{2}\.\d{2}\.\d{2}) (?:- )?(.+)$")
TRANSCRIPT_FILENAME = "meeting_saved_closed_caption.txt"


def load_state():
    if STATE_FILE.exists():
        state = json.loads(STATE_FILE.read_text())
        if isinstance(state.get("synced"), list):
            state["synced"] = {name: 0 for name in state["synced"]}
        return state
    return {"synced": {}}


def save_state(state):
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    STATE_FILE.write_text(json.dumps(state, indent=2))


def parse_folder_name(name):
    match = FOLDER_RE.match(name)
    if not match:
        return None
    date_str = match.group(1)
    time_str = match.group(2).replace(".", ":")
    title = match.group(3)
    return {"date": date_str, "time": time_str, "title": title}


def parse_transcript(text):
    lines = text.strip().splitlines()
    segments = []
    current_speaker = None
    current_text = []

    for line in lines:
        line = line.strip()
        if not line:
            continue

        bracket_match = re.match(r"^\[(.+?)\]\s*\d{2}:\d{2}:\d{2}", line)
        if bracket_match:
            if current_speaker and current_text:
                segments.append((current_speaker, " ".join(current_text)))
                current_text = []
            current_speaker = bracket_match.group(1)
        else:
            current_text.append(line)

    if current_speaker and current_text:
        segments.append((current_speaker, " ".join(current_text)))

    merged = []
    for speaker, text in segments:
        if merged and merged[-1][0] == speaker:
            merged[-1] = (speaker, merged[-1][1] + " " + text)
        else:
            merged.append((speaker, text))

    return merged


def format_transcript_section(meta, segments):
    speakers = sorted(set(s for s, _ in segments))
    lines = [
        "",
        "## Meeting Details",
        "",
        f"**Date:** {meta['date']} {meta['time']}",
        f"**Attendees:** {', '.join(speakers)}",
        "",
        "## Transcript",
        "",
    ]
    for speaker, text in segments:
        lines.append(f"**{speaker}:** {text}")
        lines.append("")
    return "\n".join(lines)


def format_new_note(meta, segments):
    speakers = sorted(set(s for s, _ in segments))
    lines = [
        "---",
        f"date: {meta['date']}",
        f"time: {meta['time']}",
        "type: meeting",
        "source: zoom",
        "tags: [zoom, meeting]",
        "---",
        "",
        f"# {meta['title']}",
    ]
    lines.append(format_transcript_section(meta, segments))
    return "\n".join(lines)


def sync():
    if not obsidian_rest.check_connection():
        log.warning("Obsidian REST API is unreachable, skipping sync")
        return

    if not ZOOM_DIR.exists():
        log.info("Zoom directory not found: %s", ZOOM_DIR)
        return

    state = load_state()
    synced = state["synced"]
    added = 0
    updated = 0

    for folder in sorted(ZOOM_DIR.iterdir()):
        if not folder.is_dir():
            continue

        meta = parse_folder_name(folder.name)
        if not meta:
            log.debug("Skipping unrecognized folder: %s", folder.name)
            continue

        transcript_file = folder / TRANSCRIPT_FILENAME
        if not transcript_file.exists():
            log.debug("No transcript in: %s", folder.name)
            continue

        transcript_mtime = transcript_file.stat().st_mtime
        prev_mtime = synced.get(folder.name, 0)
        if transcript_mtime == prev_mtime:
            continue

        text = transcript_file.read_text(encoding="utf-8", errors="replace")
        segments = parse_transcript(text)

        if not segments:
            log.warning("Empty transcript in: %s", folder.name)
            continue

        title_words = meta["title"].split()
        existing_path = obsidian_rest.find_note("Meetings", meta["date"], title_words)

        if existing_path:
            content = obsidian_rest.get_note(existing_path)
            transcript_section = format_transcript_section(meta, segments)
            if content and "## Meeting Details" in content:
                content = content[:content.index("## Meeting Details")].rstrip()
                content += "\n" + transcript_section
                obsidian_rest.update_note(existing_path, content)
                updated += 1
                log.info("Updated transcript in: %s", existing_path)
            elif content:
                content = content.rstrip() + "\n" + transcript_section
                obsidian_rest.update_note(existing_path, content)
                updated += 1
                log.info("Appended transcript to: %s", existing_path)
        else:
            safe_title = re.sub(r'[<>:"/\\|?*]', '-', meta['title'])
            note_path = f"Meetings/{meta['date']} - {safe_title}.md"
            obsidian_rest.create_note(note_path, format_new_note(meta, segments))
            added += 1
            log.info("Created: %s", note_path)

        synced[folder.name] = transcript_mtime

    state["synced"] = synced
    save_state(state)
    log.info("Zoom sync complete: %d added, %d updated", added, updated)


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Import Zoom transcripts into Obsidian")
    parser.add_argument("--debug", action="store_true", help="Enable debug logging")
    args = parser.parse_args()

    log_dir = Path.home() / "Library" / "Logs" / "obsidian-db"
    log_dir.mkdir(parents=True, exist_ok=True)

    level = logging.DEBUG if args.debug else logging.INFO
    logging.basicConfig(
        format="%(asctime)s [%(levelname)s] %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
        level=level,
        handlers=[
            logging.FileHandler(log_dir / "zoom_sync.log"),
            logging.StreamHandler(),
        ],
    )
    sync()
```

Key changes from original:
- Removed `vault_path` parameter (no longer writing to filesystem)
- `sync()` takes no args — uses REST API for all writes
- `find_existing_note()` replaced by `obsidian_rest.find_note()`
- `Path.write_text()` replaced by `obsidian_rest.create_note()` / `obsidian_rest.update_note()`
- `STATE_FILE` path changed to `~/.local/share/obsidian-sync/`
- `check_connection()` called at startup

- [ ] **Step 4: Run tests to verify they pass**

Run: `.venv/bin/pytest tests/test_zoom_to_obsidian.py -v`
Expected: All PASS

- [ ] **Step 5: Commit**

```bash
git add zoom_to_obsidian.py tests/test_zoom_to_obsidian.py
git commit -m "rewrite zoom sync to use Obsidian REST API"
```

---

## Chunk 3: Google Meet Sync

### Task 5: Google Meet — Transcript Parser

**Files:**
- Create: `gmeet_to_obsidian.py` (parser portion)
- Create: `tests/test_gmeet_to_obsidian.py`

Build the parser first, then add Drive API and sync loop in subsequent tasks.

**Google Meet transcript format (confirmed):**
```
Title - YYYY/MM/DD HH:MM TZ - Transcript
Attendees
Name1, Name2
Transcript
Speaker Name: text
Speaker Name: text
00:05:00
Speaker Name: text
Meeting ended after HH:MM:SS
```

- [ ] **Step 1: Write failing tests for parse_header and parse_transcript**

Create `tests/test_gmeet_to_obsidian.py`:

```python
import pytest
import gmeet_to_obsidian


SAMPLE_HEADER = "Najee & Jordan - Biweekly 1:1 - 2026/03/16 11:30 EDT - Transcript"

SAMPLE_TRANSCRIPT = """Najee & Jordan - Biweekly 1:1 - 2026/03/16 11:30 EDT - Transcript
Attendees
Jordan Shaw, Najee Shuman
Transcript
Najee Shuman: Sorry, I'm just open up a message. All right, how's it going?
Jordan Shaw: Good, man.
Jordan Shaw: How was your weekend?
Najee Shuman: It was pretty good. I played a video game all weekend. It was awesome.
00:05:00
Najee Shuman: And then there's a couple of other things.
Meeting ended after 00:27:46 👋
This editable transcript was computer generated and might contain errors. People can also change the text after it was created.
"""


class TestParseHeader:
    def test_parses_title_date_time(self):
        meta = gmeet_to_obsidian.parse_header(SAMPLE_HEADER)
        assert meta["title"] == "Najee & Jordan - Biweekly 1:1"
        assert meta["date"] == "2026-03-16"
        assert meta["time"] == "11:30"
        assert meta["timezone"] == "EDT"

    def test_returns_none_on_bad_header(self):
        assert gmeet_to_obsidian.parse_header("Not a valid header") is None


class TestParseAttendees:
    def test_parses_comma_separated_names(self):
        names = gmeet_to_obsidian.parse_attendees("Jordan Shaw, Najee Shuman")
        assert names == ["Jordan Shaw", "Najee Shuman"]


class TestParseTranscript:
    def test_parses_full_transcript(self):
        meta, attendees, segments = gmeet_to_obsidian.parse_gmeet_transcript(
            SAMPLE_TRANSCRIPT
        )
        assert meta["title"] == "Najee & Jordan - Biweekly 1:1"
        assert meta["date"] == "2026-03-16"
        assert attendees == ["Jordan Shaw", "Najee Shuman"]
        assert len(segments) >= 4

    def test_merges_consecutive_same_speaker(self):
        meta, attendees, segments = gmeet_to_obsidian.parse_gmeet_transcript(
            SAMPLE_TRANSCRIPT
        )
        speakers = [s for s, _ in segments]
        for i in range(len(speakers) - 1):
            if speakers[i] == speakers[i + 1]:
                pytest.fail(f"Consecutive segments from same speaker: {speakers[i]}")

    def test_strips_timestamp_markers(self):
        meta, attendees, segments = gmeet_to_obsidian.parse_gmeet_transcript(
            SAMPLE_TRANSCRIPT
        )
        all_text = " ".join(t for _, t in segments)
        assert "00:05:00" not in all_text

    def test_strips_footer(self):
        meta, attendees, segments = gmeet_to_obsidian.parse_gmeet_transcript(
            SAMPLE_TRANSCRIPT
        )
        all_text = " ".join(t for _, t in segments)
        assert "Meeting ended" not in all_text
        assert "editable transcript" not in all_text
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `.venv/bin/pytest tests/test_gmeet_to_obsidian.py -v`
Expected: FAIL — `gmeet_to_obsidian` module not found

- [ ] **Step 3: Implement the parser in gmeet_to_obsidian.py**

Create `gmeet_to_obsidian.py` (parser portion only — sync loop added in Task 6):

```python
#!/usr/bin/env python3
"""Import Google Meet transcripts into Obsidian via the REST API.

Pulls transcripts from Google Drive and creates meeting notes in the vault.

Usage:
    python3 gmeet_to_obsidian.py           # sync transcripts
    python3 gmeet_to_obsidian.py --auth     # first-time OAuth setup
"""

import json
import logging
import os
import re
import sys
from pathlib import Path

import obsidian_rest

log = logging.getLogger("gmeet-to-obsidian")

STATE_FILE = Path.home() / ".local" / "share" / "obsidian-sync" / "gmeet_sync_state.json"
TOKEN_FILE = Path.home() / ".local" / "share" / "obsidian-sync" / "gmeet_token.json"

HEADER_RE = re.compile(
    r"^(.+?) - (\d{4})/(\d{2})/(\d{2}) (\d{2}:\d{2}) (\w+) - Transcript$"
)
TIMESTAMP_RE = re.compile(r"^\d{2}:\d{2}:\d{2}$")
SPEAKER_RE = re.compile(r"^(.+?):\s+(.+)$")
FOOTER_RE = re.compile(r"^Meeting ended after")
DISCLAIMER_RE = re.compile(r"^This editable transcript")


def parse_header(line):
    match = HEADER_RE.match(line.strip())
    if not match:
        return None
    return {
        "title": match.group(1),
        "date": f"{match.group(2)}-{match.group(3)}-{match.group(4)}",
        "time": match.group(5),
        "timezone": match.group(6),
    }


def parse_attendees(line):
    return [name.strip() for name in line.split(",") if name.strip()]


def parse_gmeet_transcript(text):
    lines = text.strip().splitlines()
    if not lines:
        return None, [], []

    meta = parse_header(lines[0])
    if not meta:
        return None, [], []

    attendees = []
    segments = []
    section = None
    current_speaker = None
    current_text = []

    for line in lines[1:]:
        stripped = line.strip()

        if stripped == "Attendees":
            section = "attendees"
            continue
        elif stripped == "Transcript":
            section = "transcript"
            continue

        if section == "attendees" and stripped:
            attendees = parse_attendees(stripped)
            continue

        if section != "transcript":
            continue

        if not stripped:
            continue
        if TIMESTAMP_RE.match(stripped):
            continue
        if FOOTER_RE.match(stripped):
            break
        if DISCLAIMER_RE.match(stripped):
            break

        speaker_match = SPEAKER_RE.match(stripped)
        if speaker_match:
            speaker = speaker_match.group(1)
            text_part = speaker_match.group(2)
            if current_speaker and current_speaker == speaker:
                current_text.append(text_part)
            else:
                if current_speaker and current_text:
                    segments.append((current_speaker, " ".join(current_text)))
                current_speaker = speaker
                current_text = [text_part]
        elif current_speaker:
            current_text.append(stripped)

    if current_speaker and current_text:
        segments.append((current_speaker, " ".join(current_text)))

    return meta, attendees, segments


def format_new_note(meta, attendees, segments):
    lines = [
        "---",
        f"date: {meta['date']}",
        f"time: {meta['time']}",
        "type: meeting",
        "source: google-meet",
        "tags: [google-meet, meeting]",
        "---",
        "",
        f"# {meta['title']}",
        "",
        "## Meeting Details",
        "",
        f"**Date:** {meta['date']} {meta['time']} {meta['timezone']}",
        f"**Attendees:** {', '.join(attendees)}",
        "",
        "## Transcript",
        "",
    ]
    for speaker, text in segments:
        lines.append(f"**{speaker}:** {text}")
        lines.append("")
    return "\n".join(lines)
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `.venv/bin/pytest tests/test_gmeet_to_obsidian.py -v`
Expected: All PASS

- [ ] **Step 5: Commit**

```bash
git add gmeet_to_obsidian.py tests/test_gmeet_to_obsidian.py
git commit -m "add Google Meet transcript parser"
```

---

### Task 6: Google Meet — Drive API Integration and Sync Loop

**Files:**
- Modify: `gmeet_to_obsidian.py`
- Modify: `tests/test_gmeet_to_obsidian.py`

- [ ] **Step 1: Write failing tests for Drive API auth and sync**

Add to `tests/test_gmeet_to_obsidian.py`:

```python
import os
from unittest.mock import patch, MagicMock


class TestLoadGoogleCredentials:
    def test_raises_when_no_credentials_file(self):
        with patch.dict(os.environ, {"GOOGLE_CREDENTIALS_FILE": "/nonexistent"}):
            with pytest.raises(RuntimeError, match="credentials"):
                gmeet_to_obsidian.load_google_credentials()


class TestDiscoverTranscripts:
    def test_finds_meet_transcripts(self):
        mock_service = MagicMock()
        mock_files = MagicMock()
        mock_service.files.return_value = mock_files
        mock_files.list.return_value.execute.return_value = {
            "files": [
                {
                    "id": "abc123",
                    "name": "Najee & Jordan - Biweekly 1:1 - 2026/03/16 11:30 EDT - Transcript",
                    "modifiedTime": "2026-03-16T16:30:00.000Z",
                }
            ],
            "nextPageToken": None,
        }
        results = gmeet_to_obsidian.discover_transcripts(mock_service, None)
        assert len(results) == 1
        assert results[0]["id"] == "abc123"


class TestExportTranscript:
    def test_exports_as_plain_text(self):
        mock_service = MagicMock()
        mock_files = MagicMock()
        mock_service.files.return_value = mock_files
        mock_files.export.return_value.execute.return_value = b"Some transcript text"
        text = gmeet_to_obsidian.export_transcript(mock_service, "abc123")
        assert text == "Some transcript text"
        mock_files.export.assert_called_once_with(
            fileId="abc123", mimeType="text/plain"
        )


class TestSync:
    def test_creates_note_for_new_transcript(self, tmp_path):
        state_file = tmp_path / "state.json"
        mock_service = MagicMock()
        mock_files = MagicMock()
        mock_service.files.return_value = mock_files
        mock_files.list.return_value.execute.return_value = {
            "files": [
                {
                    "id": "abc123",
                    "name": "Test Meeting - 2026/03/16 11:30 EDT - Transcript",
                    "modifiedTime": "2026-03-16T16:30:00.000Z",
                }
            ],
            "nextPageToken": None,
        }
        mock_files.export.return_value.execute.return_value = (
            "Test Meeting - 2026/03/16 11:30 EDT - Transcript\n"
            "Attendees\nJordan Shaw, Najee Shuman\n"
            "Transcript\n"
            "Jordan Shaw: Hello\n"
            "Meeting ended after 00:01:00 👋\n"
        ).encode("utf-8")

        with (
            patch.dict(os.environ, {
                "OBSIDIAN_REST_API_KEY": "test-key",
                "OBSIDIAN_REST_URL": "https://127.0.0.1:27124",
            }),
            patch.object(gmeet_to_obsidian, "STATE_FILE", state_file),
            patch("gmeet_to_obsidian.obsidian_rest") as mock_rest,
        ):
            mock_rest.check_connection.return_value = True
            mock_rest.find_note.return_value = None

            gmeet_to_obsidian.sync(mock_service)

            mock_rest.create_note.assert_called_once()
            path_arg = mock_rest.create_note.call_args[0][0]
            assert path_arg.startswith("Meetings/")
            assert "2026-03-16" in path_arg

    def test_skips_when_obsidian_unreachable(self, tmp_path):
        state_file = tmp_path / "state.json"
        mock_service = MagicMock()

        with (
            patch.dict(os.environ, {
                "OBSIDIAN_REST_API_KEY": "test-key",
                "OBSIDIAN_REST_URL": "https://127.0.0.1:27124",
            }),
            patch.object(gmeet_to_obsidian, "STATE_FILE", state_file),
            patch("gmeet_to_obsidian.obsidian_rest") as mock_rest,
        ):
            mock_rest.check_connection.return_value = False

            gmeet_to_obsidian.sync(mock_service)

            mock_rest.create_note.assert_not_called()
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `.venv/bin/pytest tests/test_gmeet_to_obsidian.py -v`
Expected: FAIL — new functions not defined yet

- [ ] **Step 3: Implement Drive API integration and sync loop**

Add to `gmeet_to_obsidian.py` (after the existing parser code):

```python
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from google.auth.transport.requests import Request
from googleapiclient.discovery import build

SCOPES = ["https://www.googleapis.com/auth/drive.readonly"]


def load_google_credentials():
    creds_file = os.environ.get("GOOGLE_CREDENTIALS_FILE")
    if not creds_file or not Path(creds_file).exists():
        raise RuntimeError(
            "GOOGLE_CREDENTIALS_FILE environment variable must point to a valid "
            "Google OAuth credentials file. Download it from Google Cloud Console."
        )
    return creds_file


def get_google_service(auth_only=False):
    creds_file = load_google_credentials()
    creds = None

    if TOKEN_FILE.exists():
        creds = Credentials.from_authorized_user_file(str(TOKEN_FILE), SCOPES)

    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            if not auth_only and not sys.stdin.isatty():
                log.error(
                    "No valid token found. Run with --auth to authorize interactively."
                )
                return None
            flow = InstalledAppFlow.from_client_secrets_file(creds_file, SCOPES)
            creds = flow.run_local_server(port=0)

        TOKEN_FILE.parent.mkdir(parents=True, exist_ok=True)
        TOKEN_FILE.write_text(creds.to_json())
        log.info("Token saved to %s", TOKEN_FILE)

    if auth_only:
        log.info("Authorization complete.")
        return None

    return build("drive", "v3", credentials=creds)


def discover_transcripts(service, last_sync_time):
    query_parts = [
        "mimeType = 'application/vnd.google-apps.document'",
        "name contains '- Transcript'",
    ]
    if last_sync_time:
        query_parts.append(f"modifiedTime > '{last_sync_time}'")

    query = " and ".join(query_parts)
    results = []
    page_token = None

    while True:
        resp = service.files().list(
            q=query,
            spaces="drive",
            fields="nextPageToken, files(id, name, modifiedTime)",
            includeItemsFromAllDrives=True,
            supportsAllDrives=True,
            pageToken=page_token,
        ).execute()

        results.extend(resp.get("files", []))
        page_token = resp.get("nextPageToken")
        if not page_token:
            break

    return results


def export_transcript(service, file_id):
    content = service.files().export(
        fileId=file_id, mimeType="text/plain"
    ).execute()
    if isinstance(content, bytes):
        return content.decode("utf-8")
    return content


def load_state():
    if STATE_FILE.exists():
        return json.loads(STATE_FILE.read_text())
    return {"synced": {}}


def save_state(state):
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    STATE_FILE.write_text(json.dumps(state, indent=2))


def sync(service):
    if not obsidian_rest.check_connection():
        log.warning("Obsidian REST API is unreachable, skipping sync")
        return

    state = load_state()
    synced = state["synced"]

    last_times = synced.values()
    last_sync_time = max(last_times) if last_times else None

    try:
        transcripts = discover_transcripts(service, last_sync_time)
    except Exception as e:
        log.warning("Google Drive API error: %s", e)
        return

    added = 0
    updated = 0

    for file_info in transcripts:
        file_id = file_info["id"]
        modified_time = file_info["modifiedTime"]

        if synced.get(file_id) == modified_time:
            continue

        try:
            text = export_transcript(service, file_id)
        except Exception as e:
            log.warning("Failed to export transcript %s: %s", file_id, e)
            continue

        meta, attendees, segments = parse_gmeet_transcript(text)

        if not meta or not segments:
            log.warning("Could not parse transcript: %s", file_info["name"])
            continue

        title_words = meta["title"].split()
        existing_path = obsidian_rest.find_note("Meetings", meta["date"], title_words)

        if existing_path:
            content = obsidian_rest.get_note(existing_path)
            transcript_section = format_transcript_section(meta, attendees, segments)
            if content and "## Meeting Details" in content:
                content = content[:content.index("## Meeting Details")].rstrip()
                content += "\n" + transcript_section
                obsidian_rest.update_note(existing_path, content)
                updated += 1
                log.info("Updated transcript in: %s", existing_path)
            elif content:
                content = content.rstrip() + "\n" + transcript_section
                obsidian_rest.update_note(existing_path, content)
                updated += 1
                log.info("Appended transcript to: %s", existing_path)
        else:
            safe_title = re.sub(r'[<>:"/\\|?*]', '-', meta['title'])
            note_path = f"Meetings/{meta['date']} - {safe_title}.md"
            obsidian_rest.create_note(note_path, format_new_note(meta, attendees, segments))
            added += 1
            log.info("Created: %s", note_path)

        synced[file_id] = modified_time

    state["synced"] = synced
    save_state(state)
    log.info("Google Meet sync complete: %d added, %d updated", added, updated)


def format_transcript_section(meta, attendees, segments):
    lines = [
        "",
        "## Meeting Details",
        "",
        f"**Date:** {meta['date']} {meta['time']} {meta['timezone']}",
        f"**Attendees:** {', '.join(attendees)}",
        "",
        "## Transcript",
        "",
    ]
    for speaker, text in segments:
        lines.append(f"**{speaker}:** {text}")
        lines.append("")
    return "\n".join(lines)
```

Also add the `__main__` block at the bottom:

```python
if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Import Google Meet transcripts into Obsidian")
    parser.add_argument("--auth", action="store_true", help="Run OAuth authorization flow")
    parser.add_argument("--debug", action="store_true", help="Enable debug logging")
    args = parser.parse_args()

    log_dir = Path.home() / "Library" / "Logs" / "obsidian-db"
    log_dir.mkdir(parents=True, exist_ok=True)

    level = logging.DEBUG if args.debug else logging.INFO
    logging.basicConfig(
        format="%(asctime)s [%(levelname)s] %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
        level=level,
        handlers=[
            logging.FileHandler(log_dir / "gmeet_sync.log"),
            logging.StreamHandler(),
        ],
    )

    if args.auth:
        get_google_service(auth_only=True)
    else:
        service = get_google_service()
        if service:
            sync(service)
        else:
            log.error("Could not authenticate with Google. Run with --auth first.")
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `.venv/bin/pytest tests/test_gmeet_to_obsidian.py -v`
Expected: All PASS

- [ ] **Step 5: Commit**

```bash
git add gmeet_to_obsidian.py tests/test_gmeet_to_obsidian.py
git commit -m "add Google Meet transcript sync with Drive API integration"
```

---

## Chunk 4: MCP Swap and Cleanup

### Task 7: Swap MCP Server Config

**Files:**
- Rewrite: `.mcp.json`

- [ ] **Step 1: Update .mcp.json**

Replace contents of `.mcp.json` with:

```json
{
  "mcpServers": {
    "obsidian": {
      "command": "uvx",
      "args": ["mcp-obsidian"],
      "env": {
        "OBSIDIAN_API_KEY": "${OBSIDIAN_REST_API_KEY}",
        "OBSIDIAN_HOST": "127.0.0.1",
        "OBSIDIAN_PORT": "27124"
      }
    }
  }
}
```

Note: `${OBSIDIAN_REST_API_KEY}` references the env var set in `.env`. Verify `mcp-obsidian` supports this env var interpolation — if not, the key must be set in the shell environment before launching Claude Code.

- [ ] **Step 2: Verify mcp-obsidian is available**

Run:
```bash
uvx mcp-obsidian --help
```

If this fails, install with `pipx install mcp-obsidian` and update the command path in `.mcp.json` accordingly.

- [ ] **Step 3: Commit**

`.mcp.json` is in `.gitignore`, so this is a local-only change. No commit needed.

---

### Task 8: Delete Old SQLite Sync

**Files:**
- Delete: `obsidian_to_sqlite.py`

- [ ] **Step 1: Remove old cron entry**

Run:
```bash
crontab -l | grep -v "obsidian_to_sqlite" | crontab -
```

Verify with `crontab -l` that the entry is gone.

- [ ] **Step 2: Delete obsidian_to_sqlite.py**

```bash
git rm obsidian_to_sqlite.py
```

- [ ] **Step 3: Update CLAUDE.md**

Update `CLAUDE.md` project description to reflect the new architecture. Remove references to SQLite sync and add references to the REST API approach:

Replace:
```
Python tool to load an Obsidian vault into a SQLite database with full-text search.

## Project Structure
- `obsidian_to_sqlite.py` — main script that parses vault and loads into SQLite
- Database output: `~/.local/share/obsidian-db/obsidian.db` (configurable via `--db`)
```

With:
```
Python tools for syncing meeting transcripts into Obsidian and accessing notes via MCP.

## Project Structure
- `obsidian_rest.py` — shared REST API client for the Obsidian Local REST API plugin
- `zoom_to_obsidian.py` — syncs Zoom meeting transcripts into Obsidian
- `gmeet_to_obsidian.py` — syncs Google Meet transcripts from Drive into Obsidian
- `.mcp.json` — MCP server config using mcp-obsidian for Claude access
```

Also update the Stack section. Replace:
```
## Stack
- Python 3 (stdlib only — sqlite3, pathlib, re)
- SQLite with FTS5 for full-text search
```

With:
```
## Stack
- Python 3 (requests, google-auth-oauthlib, google-api-python-client)
- Obsidian Local REST API plugin (HTTPS on localhost:27124)
- mcp-obsidian MCP server
```

- [ ] **Step 4: Commit**

```bash
git add obsidian_to_sqlite.py CLAUDE.md
git commit -m "remove SQLite sync, update project docs for REST API architecture"
```

---

### Task 9: Update Cron Entries

- [ ] **Step 1: View current cron entries**

Run:
```bash
crontab -l
```

Note the existing zoom entry (likely passes a vault path arg) and confirm the `obsidian_to_sqlite` entry was already removed in Task 8.

- [ ] **Step 2: Replace zoom entry and add gmeet entry**

Run this to replace the old zoom cron entry and add the new gmeet one. Adjust the `grep -v` pattern to match your existing zoom entry:

```bash
crontab -l | grep -v "zoom_to_obsidian" | { cat; echo '*/2 * * * * /Users/jordan/src/obsidian-db/.venv/bin/python3 /Users/jordan/src/obsidian-db/zoom_to_obsidian.py >> /Users/jordan/Library/Logs/obsidian-db/zoom_cron.log 2>&1'; echo '*/2 * * * * /Users/jordan/src/obsidian-db/.venv/bin/python3 /Users/jordan/src/obsidian-db/gmeet_to_obsidian.py >> /Users/jordan/Library/Logs/obsidian-db/gmeet_cron.log 2>&1'; } | crontab -
```

- [ ] **Step 3: Verify cron entries**

Run: `crontab -l`

Expected output should include both new entries and NOT include the old `obsidian_to_sqlite` or old `zoom_to_obsidian` entries.

---

### Task 10: Migrate State Directory

- [ ] **Step 1: Move existing state files to new location**

```bash
mkdir -p ~/.local/share/obsidian-sync
cp ~/.local/share/obsidian-db/zoom_sync_state.json ~/.local/share/obsidian-sync/ 2>/dev/null || true
```

- [ ] **Step 2: Run first-time Google OAuth**

```bash
cd /Users/jordan/src/obsidian-db
.venv/bin/python3 gmeet_to_obsidian.py --auth
```

This opens a browser. Complete the consent flow. Token is saved to `~/.local/share/obsidian-sync/gmeet_token.json`.

- [ ] **Step 3: Smoke test both sync scripts**

Run with Obsidian open:
```bash
cd /Users/jordan/src/obsidian-db
.venv/bin/python3 zoom_to_obsidian.py --debug
.venv/bin/python3 gmeet_to_obsidian.py --debug
```

Verify no errors. Check that notes appear in the `Meetings/` folder in Obsidian.

- [ ] **Step 4: Test MCP server**

Restart Claude Code, then test by asking Claude to search or read a note. Verify `mcp-obsidian` is connected and responding.

- [ ] **Step 5: Clean up old SQLite database (optional)**

Once everything is confirmed working:
```bash
rm ~/.local/share/obsidian-db/obsidian.db
```

- [ ] **Step 6: Final commit**

```bash
git status
git add .gitignore requirements.txt
git commit -m "complete REST API migration: update cron, migrate state"
```

Note: Use `git status` first to review what's changed. Only stage files that should be committed — avoid `git add -A` which could pick up `.idea/` or other untracked files.
