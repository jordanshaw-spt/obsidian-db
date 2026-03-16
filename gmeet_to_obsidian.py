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
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from google.auth.transport.requests import Request
from googleapiclient.discovery import build

log = logging.getLogger("gmeet-to-obsidian")

STATE_FILE = Path.home() / ".local" / "share" / "obsidian-sync" / "gmeet_sync_state.json"
TOKEN_FILE = Path.home() / ".local" / "share" / "obsidian-sync" / "gmeet_token.json"

SCOPES = ["https://www.googleapis.com/auth/drive.readonly"]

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
            transcript_sec = format_transcript_section(meta, attendees, segments)
            if content and "## Meeting Details" in content:
                content = content[:content.index("## Meeting Details")].rstrip()
                content += "\n" + transcript_sec
                obsidian_rest.update_note(existing_path, content)
                updated += 1
                log.info("Updated transcript in: %s", existing_path)
            elif content:
                content = content.rstrip() + "\n" + transcript_sec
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
