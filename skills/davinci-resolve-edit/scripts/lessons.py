"""Local, cross-project memory for verified Resolve techniques and preferences."""

import argparse
from contextlib import closing
import json
import os
from pathlib import Path
import re
import sqlite3
import sys


KINDS = ("technique", "preference")
SCHEMA = """
CREATE TABLE IF NOT EXISTS lessons (
    kind TEXT NOT NULL,
    key TEXT NOT NULL,
    context TEXT NOT NULL,
    action TEXT NOT NULL,
    evidence TEXT NOT NULL,
    resolve_version TEXT,
    active INTEGER NOT NULL DEFAULT 1,
    PRIMARY KEY (kind, key)
)
"""


def memory_path():
    base = os.environ.get("XDG_DATA_HOME")
    if not base and os.name == "nt":
        base = os.environ.get("LOCALAPPDATA")
    root = Path(base) if base else Path.home() / ".local" / "share"
    return root / "codex" / "davinci-resolve-edit" / "lessons.sqlite3"


def nonempty(value):
    value = value.strip()
    if not value:
        raise argparse.ArgumentTypeError("Нужно непустое значение")
    return value


def lesson_key(value):
    if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", value):
        raise argparse.ArgumentTypeError("Используй устойчивый ключ, например dialogue-ducking")
    return value


def has_lessons_table(db):
    return db.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'lessons'"
    ).fetchone() is not None


def list_lessons(path, version):
    if not path.exists():
        return []
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        # A first writer may still be committing the schema and the first lesson.
        if not has_lessons_table(db):
            return []
        db.row_factory = sqlite3.Row
        rows = db.execute("""
            SELECT kind, key, context, action, evidence, resolve_version FROM lessons
            WHERE active = 1 ORDER BY kind, key
        """)
        lessons = [dict(row) for row in rows]
    for lesson in lessons:
        lesson["needs_version_check"] = (
            lesson["kind"] == "technique" and lesson["resolve_version"] != version
        )
    return lessons


def remember(path, args):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        db.execute(SCHEMA)
        db.execute("""
            INSERT INTO lessons (kind, key, context, action, evidence, resolve_version)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(kind, key) DO UPDATE SET
                context = excluded.context, action = excluded.action,
                evidence = excluded.evidence, resolve_version = excluded.resolve_version, active = 1
        """, (args.kind, args.key, args.context, args.action, args.evidence, args.version))
    return {"remembered": args.key, "kind": args.kind}


def retire(path, kind, key):
    if not path.exists():
        return {"retired": False}
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        if not has_lessons_table(db):
            return {"retired": False}
        cursor = db.execute(
            "UPDATE lessons SET active = 0 WHERE kind = ? AND key = ? AND active = 1", (kind, key)
        )
        return {"retired": cursor.rowcount == 1}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    listing = commands.add_parser("list", help="Прочитать активные записи")
    listing.add_argument("--version", type=nonempty, help="Полная версия из Resolve.GetVersionString()")
    listing.add_argument("--preference-prefix", type=nonempty, metavar="PREFIX",
                         help="Только предпочтения, ключи которых начинаются с PREFIX")
    saving = commands.add_parser("remember", help="Сохранить или уточнить проверенную запись")
    retiring = commands.add_parser("retire", help="Вывести устаревшую запись из употребления")
    for command in (saving, retiring):
        command.add_argument("kind", choices=KINDS)
        command.add_argument("key", type=lesson_key)
    saving.add_argument("--when", dest="context", type=nonempty, required=True)
    saving.add_argument("--do", dest="action", type=nonempty, required=True)
    saving.add_argument("--evidence", type=nonempty, required=True)
    saving.add_argument("--version", type=nonempty)
    args = parser.parse_args()
    path = memory_path()
    if args.command == "list":
        result = list_lessons(path, args.version)
        if args.preference_prefix:
            result = [
                row for row in result
                if row["kind"] == "preference" and row["key"].startswith(args.preference_prefix)
            ]
    elif args.command == "remember":
        if (args.kind == "technique") != bool(args.version):
            parser.error("--version нужна для технического приёма и не применяется к предпочтению")
        result = remember(path, args)
    else:
        result = retire(path, args.kind, args.key)
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    os.umask(0o077)
    try:
        main()
    except (OSError, sqlite3.Error) as error:
        sys.exit(f"Память монтажа недоступна: {error}")
