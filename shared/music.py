"""Локальная история музыки Artlist для обоих редакторов."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import sys
import unicodedata

from store import connect, database, exists


def normalize(value):
    text = unicodedata.normalize("NFKC", value).casefold().replace("'", "").replace("’", "")
    return " ".join("".join(c if c.isalnum() else " " for c in text).split())


def composition(title):
    # Keep numbered parts of a work. Only drop recognizable mix labels.
    return re.split(r"\s+[-–—]\s+(?:creative cut\b|(?:instrumental|no (?:backing vocals|vocals|whistle|drums))$|"
                    r"[^–—-]+\bversion$)", title, maxsplit=1, flags=re.IGNORECASE)[0].strip()


def fingerprint(path):
    if not path.is_file() or not path.stat().st_size:
        raise ValueError("Нужен непустой аудиофайл")
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def track(path, artist, title, *, track_id=None, sha256=None, save=False):
    artist, title = artist.strip(), composition(title.strip())
    author, song = normalize(artist), normalize(title)
    if not author or not song:
        raise ValueError("Укажи артиста и основное название композиции")
    with connect(path, write=save) as db:
        if save:
            db.execute("""
                CREATE TABLE IF NOT EXISTS tracks (
                    author TEXT NOT NULL, song TEXT NOT NULL,
                    artist TEXT NOT NULL, title TEXT NOT NULL,
                    track_id TEXT UNIQUE, sha256 TEXT UNIQUE,
                    recorded_at TEXT DEFAULT CURRENT_TIMESTAMP,
                    PRIMARY KEY (author, song)
                )
            """)
        if not exists(db, "tracks"):
            return {"matches": [], "recorded": False, "empty": True}
        rows = db.execute("""
            SELECT artist, title, track_id, recorded_at FROM tracks
            WHERE (author=? AND song=?) OR track_id=? OR sha256=?
        """, (author, song, track_id, sha256)).fetchall()
        if save and not rows:
            db.execute("""
                INSERT INTO tracks(author, song, artist, title, track_id, sha256)
                VALUES (?, ?, ?, ?, ?, ?)
            """, (author, song, artist, title, track_id, sha256))
        return {"matches": [dict(row) for row in rows], "recorded": save and not rows}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("list")
    for mode in ("check", "use"):
        command = commands.add_parser(mode)
        command.add_argument("--artist", required=True)
        command.add_argument("--title", required=True)
        command.add_argument("--track-id")
        command.add_argument("--file", type=Path)
    args = parser.parse_args()
    path = database("music", "artlist.sqlite3")
    if args.command == "list":
        with connect(path) as db:
            result = []
            if exists(db, "tracks"):
                result = [dict(row) for row in db.execute(
                    "SELECT artist, title, track_id, recorded_at FROM tracks ORDER BY author, song"
                )]
    else:
        if args.track_id is not None and not args.track_id.replace("-", "").replace("_", "").isalnum():
            parser.error("Нужен идентификатор трека без ссылки и параметров")
        result = track(path, args.artist, args.title, track_id=args.track_id,
                       sha256=fingerprint(args.file) if args.file else None,
                       save=args.command == "use")
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    os.umask(0o077)
    try:
        main()
    except (OSError, sqlite3.Error, ValueError) as error:
        sys.exit(f"История музыки недоступна: {error}")
