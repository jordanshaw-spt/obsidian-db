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
