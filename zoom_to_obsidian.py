#!/usr/bin/env python3
"""Import Zoom meeting transcripts into an Obsidian vault as markdown notes.

Watches ~/Documents/Zoom/ for meeting folders containing transcript files
and creates corresponding notes in the vault.

Usage:
    python3 zoom_to_obsidian.py                  # using env vars
    python3 zoom_to_obsidian.py /path/to/vault   # explicit vault path
"""

import json
import logging
import os
import re
import sys
from datetime import datetime
from pathlib import Path

log = logging.getLogger("zoom-to-obsidian")

ZOOM_DIR = Path.home() / "Documents" / "Zoom"
STATE_FILE = Path.home() / ".local" / "share" / "obsidian-db" / "zoom_sync_state.json"
FOLDER_RE = re.compile(r"^(\d{4}-\d{2}-\d{2}) (\d{2}\.\d{2}\.\d{2}) - (.+)$")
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

    # Merge consecutive segments from the same speaker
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
        f"type: meeting",
        f"source: zoom",
        f"tags: [zoom, meeting]",
        "---",
        "",
        f"# {meta['title']}",
    ]
    lines.append(format_transcript_section(meta, segments))
    return "\n".join(lines)


def find_existing_note(meeting_dir, meta):
    date_prefix = meta["date"]
    title_words = set(meta["title"].lower().split())
    for note_path in meeting_dir.rglob("*.md"):
        if not note_path.stem.startswith(date_prefix):
            continue
        note_title_part = note_path.stem[len(date_prefix):].strip(" -").lower()
        note_words = set(note_title_part.split())
        if not note_words or not title_words:
            continue
        overlap = title_words & note_words
        if len(overlap) >= min(len(title_words), len(note_words)) * 0.75:
            return note_path
    return None


def sync(vault_path):
    vault = Path(vault_path)
    if not vault.exists():
        log.error("Vault path does not exist: %s", vault)
        return

    if not ZOOM_DIR.exists():
        log.info("Zoom directory not found: %s", ZOOM_DIR)
        return

    meeting_dir = vault / "Meetings"
    meeting_dir.mkdir(exist_ok=True)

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

        transcript_section = format_transcript_section(meta, segments)
        existing = find_existing_note(meeting_dir, meta)

        if existing:
            content = existing.read_text(encoding="utf-8", errors="replace")
            if "## Meeting Details" in content:
                content = content[:content.index("## Meeting Details")].rstrip()
                content += "\n" + transcript_section
                existing.write_text(content, encoding="utf-8")
                updated += 1
                log.info("Updated transcript in: %s", existing.name)
            else:
                content = content.rstrip() + "\n" + transcript_section
                existing.write_text(content, encoding="utf-8")
                added += 1
                log.info("Appended transcript to: %s", existing.name)
        else:
            safe_title = re.sub(r'[<>:"/\\|?*]', '-', meta['title'])
            note_path = meeting_dir / f"{meta['date']} - {safe_title}.md"
            note_path.write_text(format_new_note(meta, segments), encoding="utf-8")
            added += 1
            log.info("Created: %s", note_path.name)

        synced[folder.name] = transcript_mtime

    state["synced"] = synced
    save_state(state)
    log.info("Zoom sync complete: %d added, %d updated", added, updated)


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Import Zoom transcripts into Obsidian")
    parser.add_argument("vault", nargs="?", default=os.environ.get("OBSIDIAN_VAULT"),
                        help="Path to Obsidian vault (or set OBSIDIAN_VAULT env var)")
    parser.add_argument("--debug", action="store_true", help="Enable debug logging")
    args = parser.parse_args()

    if not args.vault:
        parser.error("vault path is required (pass as argument or set OBSIDIAN_VAULT env var)")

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
    sync(args.vault)
