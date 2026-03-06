#!/usr/bin/env python3
"""Load an Obsidian vault into a SQLite database with full-text search.

Usage:
    python3 obsidian_to_sqlite.py          # incremental sync
    python3 obsidian_to_sqlite.py --full   # full resync (drops all data)
"""

import logging
import os
import re
import sqlite3
import sys
from pathlib import Path

log = logging.getLogger("obsidian-sync")

DEFAULT_DB_DIR = Path.home() / ".local" / "share" / "obsidian-db"
DEFAULT_DB_PATH = DEFAULT_DB_DIR / "obsidian.db"

FRONTMATTER_RE = re.compile(r"^---\s*\n(.*?)\n---\s*\n", re.DOTALL)
WIKILINK_RE = re.compile(r"\[\[([^\]|]+)(?:\|[^\]]+)?\]\]")
TAG_RE = re.compile(r"(?:^|\s)#([A-Za-z][\w/-]*)", re.MULTILINE)


def parse_frontmatter(text):
    match = FRONTMATTER_RE.match(text)
    if not match:
        return {}, text
    raw = match.group(1)
    body = text[match.end():]
    meta = {}
    for line in raw.splitlines():
        if ":" in line:
            key, _, value = line.partition(":")
            key = key.strip()
            value = value.strip().strip('"').strip("'")
            if key:
                meta[key] = value
    return meta, body


def parse_tags(text):
    return list(set(TAG_RE.findall(text)))


def parse_wikilinks(text):
    return list(set(WIKILINK_RE.findall(text)))


def init_db(conn):
    cur = conn.cursor()
    cur.executescript("""
        create table if not exists notes (
            id integer primary key autoincrement
            ,path text unique not null
            ,title text not null
            ,body text not null
            ,frontmatter text
            ,mtime real not null
        );

        create table if not exists tags (
            note_id integer not null references notes(id)
            ,tag text not null
        );

        create table if not exists links (
            source_id integer not null references notes(id)
            ,target text not null
        );

        create index if not exists idx_tags_note_id on tags(note_id);
        create index if not exists idx_links_source_id on links(source_id);
    """)
    # FTS5 tables can't use "if not exists", so check manually
    fts_exists = cur.execute(
        "select count(*) from sqlite_master where type='table' and name='notes_fts'"
    ).fetchone()[0]
    if not fts_exists:
        cur.executescript("""
            create virtual table notes_fts using fts5(
                title
                ,body
                ,content=notes
                ,content_rowid=id
            );

            create trigger notes_ai after insert on notes begin
                insert into notes_fts(rowid, title, body)
                values (new.id, new.title, new.body);
            end;

            create trigger notes_au after update on notes begin
                insert into notes_fts(notes_fts, rowid, title, body)
                values ('delete', old.id, old.title, old.body);
                insert into notes_fts(rowid, title, body)
                values (new.id, new.title, new.body);
            end;

            create trigger notes_ad after delete on notes begin
                insert into notes_fts(notes_fts, rowid, title, body)
                values ('delete', old.id, old.title, old.body);
            end;
        """)
    conn.commit()


def reset_db(conn):
    cur = conn.cursor()
    cur.executescript("""
        drop table if exists tags;
        drop table if exists links;
        drop trigger if exists notes_ai;
        drop trigger if exists notes_au;
        drop trigger if exists notes_ad;
        drop table if exists notes_fts;
        drop table if exists notes;
    """)
    conn.commit()


def upsert_note(cur, rel_path, title, body, meta, mtime, tags, wikilinks):
    existing = cur.execute(
        "select id from notes where path = ?", (rel_path,)
    ).fetchone()

    if existing:
        note_id = existing[0]
        cur.execute(
            "update notes set title = ?, body = ?, frontmatter = ?, mtime = ? where id = ?",
            (title, body, str(meta) if meta else None, mtime, note_id),
        )
        cur.execute("delete from tags where note_id = ?", (note_id,))
        cur.execute("delete from links where source_id = ?", (note_id,))
    else:
        cur.execute(
            "insert into notes (path, title, body, frontmatter, mtime) values (?, ?, ?, ?, ?)",
            (rel_path, title, body, str(meta) if meta else None, mtime),
        )
        note_id = cur.lastrowid

    for tag in tags:
        cur.execute("insert into tags (note_id, tag) values (?, ?)", (note_id, tag))
    for link in wikilinks:
        cur.execute("insert into links (source_id, target) values (?, ?)", (note_id, link))

    return note_id


def sync_vault(vault_path, db_path, full=False):
    vault = Path(vault_path)
    if not vault.exists():
        log.error("Vault path does not exist: %s", vault)
        return

    log.info("Starting %s sync", "full" if full else "incremental")
    Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    if full:
        reset_db(conn)
        log.info("Database reset for full sync")
    init_db(conn)
    cur = conn.cursor()

    existing = {}
    try:
        for row in cur.execute("select path, mtime from notes"):
            existing[row[0]] = row[1]
    except sqlite3.OperationalError:
        pass

    vault_paths = set()
    added = 0
    updated = 0
    unchanged = 0

    for md_file in sorted(vault.rglob("*.md")):
        rel_path = str(md_file.relative_to(vault))
        vault_paths.add(rel_path)
        mtime = md_file.stat().st_mtime

        if rel_path in existing and existing[rel_path] == mtime:
            unchanged += 1
            continue

        text = md_file.read_text(encoding="utf-8", errors="replace")
        meta, body = parse_frontmatter(text)
        title = meta.get("title", md_file.stem)
        tags = parse_tags(body)
        wikilinks = parse_wikilinks(body)

        fm_tags = meta.get("tags", "")
        if fm_tags:
            for t in re.split(r"[,\s]+", fm_tags):
                t = t.strip().lstrip("#")
                if t:
                    tags.append(t)
            tags = list(set(tags))

        upsert_note(cur, rel_path, title, body, meta, mtime, tags, wikilinks)

        if rel_path in existing:
            log.debug("Updated: %s", rel_path)
            updated += 1
        else:
            log.debug("Added: %s", rel_path)
            added += 1

    deleted = 0
    for path in existing:
        if path not in vault_paths:
            cur.execute("delete from tags where note_id = (select id from notes where path = ?)", (path,))
            cur.execute("delete from links where source_id = (select id from notes where path = ?)", (path,))
            cur.execute("delete from notes where path = ?", (path,))
            log.debug("Deleted: %s", path)
            deleted += 1

    conn.commit()
    conn.close()
    log.info(
        "Sync complete: %d added, %d updated, %d deleted, %d unchanged",
        added, updated, deleted, unchanged,
    )


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Sync Obsidian vault to SQLite")
    parser.add_argument("vault", nargs="?", default=os.environ.get("OBSIDIAN_VAULT"),
                        help="Path to Obsidian vault (or set OBSIDIAN_VAULT env var)")
    parser.add_argument("--full", action="store_true", help="Full resync (drops all data)")
    parser.add_argument("--debug", action="store_true", help="Enable debug logging")
    parser.add_argument("--db", type=Path, default=os.environ.get("OBSIDIAN_DB", DEFAULT_DB_PATH),
                        help="Path to SQLite database (default: ~/.local/share/obsidian-db/obsidian.db or OBSIDIAN_DB)")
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
            logging.FileHandler(log_dir / "sync.log"),
            logging.StreamHandler(),
        ],
    )
    sync_vault(args.vault, args.db, full=args.full)
