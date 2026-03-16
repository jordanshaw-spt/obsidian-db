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
