#!/usr/bin/env python3
"""Import Google Meet transcripts into Obsidian via the REST API.

Scans ~/Downloads/ for markdown files matching the Google Meet transcript
format, creates meeting notes in the vault, and deletes the source files.

Usage:
    python3 gmeet_to_obsidian.py
"""

import logging
import os
import re
from pathlib import Path

import obsidian_rest

log = logging.getLogger("gmeet-to-obsidian")

DOWNLOADS_DIR = Path.home() / "Downloads"

HEADER_RE = re.compile(
    r"^(?:#+ )?\*{0,2}(.+?)\s*\\?-\s*(\d{4})/(\d{2})/(\d{2})\s+(\d{2}:\d{2})\s+(\w+)\s*\\?-\s*Transcript\*{0,2}$"
)
FILENAME_RE = re.compile(
    r"^(.+?)\s*-\s*(\d{4})_(\d{2})_(\d{2})\s+(\d{2})_(\d{2})\s+(\w+)\s*-\s*(?:Transcript|Notes by .+)\.md$"
)
TIMESTAMP_RE = re.compile(r"^(?:###\s+)?\d{2}:\d{2}:\d{2}$")
SPEAKER_RE = re.compile(r"^\*{0,2}([^*:]+)\*{0,2}:\*{0,2}\s+(.+?)(?:\s{2,})?$")
FOOTER_RE = re.compile(r"^(?:###\s+)?(?:Meeting ended after|Transcription ended after)")
DISCLAIMER_RE = re.compile(r"^\*?This editable transcript")


def parse_header(line):
    match = HEADER_RE.match(line.strip())
    if not match:
        return None
    return {
        "title": match.group(1).replace("\\", ""),
        "date": f"{match.group(2)}-{match.group(3)}-{match.group(4)}",
        "time": match.group(5),
        "timezone": match.group(6),
    }


def parse_attendees(line):
    return [name.strip() for name in line.split(",") if name.strip()]


def parse_meta_from_filename(filename):
    match = FILENAME_RE.match(filename)
    if not match:
        return None
    return {
        "title": match.group(1).strip(),
        "date": f"{match.group(2)}-{match.group(3)}-{match.group(4)}",
        "time": f"{match.group(5)}:{match.group(6)}",
        "timezone": match.group(7),
    }


def parse_gmeet_transcript(text, filename=None):
    lines = text.strip().splitlines()
    if not lines:
        return None, [], []

    meta = parse_header(lines[0])

    if not meta and filename:
        meta = parse_meta_from_filename(filename)

    if not meta:
        return None, [], []

    attendees = []
    segments = []
    section = None
    current_speaker = None
    current_text = []

    for line in lines[1:] if meta else lines:
        stripped = line.strip()

        clean = re.sub(r"^#+\s*", "", stripped).strip("* ").replace("\\", "")
        if clean == "Attendees":
            section = "attendees"
            continue
        elif clean == "Transcript" or re.match(r".+- Transcript$", clean):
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

    if not attendees and segments:
        attendees = sorted(set(s for s, _ in segments))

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


def sync():
    if not obsidian_rest.check_connection():
        log.warning("Obsidian REST API is unreachable, skipping sync")
        return

    if not DOWNLOADS_DIR.exists():
        log.info("Downloads directory not found: %s", DOWNLOADS_DIR)
        return

    added = 0
    updated = 0

    for md_file in sorted(DOWNLOADS_DIR.glob("*.md")):
        text = md_file.read_text(encoding="utf-8", errors="replace")
        meta, attendees, segments = parse_gmeet_transcript(text, md_file.name)

        if not meta or not segments:
            continue

        log.debug("Found transcript: %s", md_file.name)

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

        md_file.unlink()
        log.info("Deleted source file: %s", md_file.name)

    log.info("Google Meet sync complete: %d added, %d updated", added, updated)


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Import Google Meet transcripts into Obsidian")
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
    sync()
