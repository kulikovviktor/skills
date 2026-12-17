"""Локальная память и общий аудит скиллов этого репозитория."""

import argparse
from datetime import datetime, timezone
from functools import partial
import json
import os
import re
import sqlite3
import sys
import unicodedata

from skills import catalog
from store import connect, database, exists
from suggestions import suggest


INDEPENDENT = "independent"
KINDS = ("technique", "preference")
COLUMNS = {
    "revision": "INTEGER NOT NULL DEFAULT 1",
    "created_at": "TEXT",
    "updated_at": "TEXT",
    "integrated_commit": "TEXT",
    "integrated_at": "TEXT",
}


def stamp():
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def cutoff(value):
    dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        raise argparse.ArgumentTypeError("Укажи часовой пояс даты сравнения")
    return dt.astimezone(timezone.utc).isoformat(timespec="microseconds")


def nonempty(value):
    if not value.strip():
        raise argparse.ArgumentTypeError("Нужно непустое значение")
    return value.strip()


def slug(value):
    if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", value):
        raise argparse.ArgumentTypeError("Нужен обезличенный ключ вида dialogue-ducking")
    return value


def migrate(db):
    # Keep the original table, keys, inactive records and legacy version column.
    db.execute("""
        CREATE TABLE IF NOT EXISTS lessons (
            kind TEXT NOT NULL, key TEXT NOT NULL, context TEXT NOT NULL,
            action TEXT NOT NULL, evidence TEXT NOT NULL, resolve_version TEXT,
            active INTEGER NOT NULL DEFAULT 1, PRIMARY KEY (kind, key)
        )
    """)
    columns = {row["name"] for row in db.execute("PRAGMA table_info(lessons)")}
    for name, spec in COLUMNS.items():
        if name not in columns:
            db.execute(f"ALTER TABLE lessons ADD COLUMN {name} {spec}")
    db.execute("""
        CREATE TABLE IF NOT EXISTS observations (
            kind TEXT NOT NULL, key TEXT NOT NULL, revision INTEGER NOT NULL,
            case_id TEXT NOT NULL, result TEXT NOT NULL, evidence TEXT NOT NULL,
            observed_at TEXT NOT NULL, PRIMARY KEY (kind, key, revision, case_id)
        )
    """)


def remember(db, old, args):
    data = args.context, args.action, args.version
    now = stamp()
    if old is None:
        db.execute("""
            INSERT INTO lessons(kind, key, context, action, resolve_version, evidence,
                                created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """, (args.kind, args.key, *data, args.evidence, now, now))
    elif not old["active"] or data != (old["context"], old["action"], old["resolve_version"]):
        db.execute("""
            UPDATE lessons SET context=?, action=?, resolve_version=?, evidence=?, active=1,
                revision=revision+1, updated_at=?, integrated_commit=NULL, integrated_at=NULL
            WHERE kind=? AND key=?
        """, (*data, args.evidence, now, args.kind, args.key))
    elif old["evidence"] != args.evidence:
        db.execute("UPDATE lessons SET evidence=?, updated_at=? WHERE kind=? AND key=?",
                   (args.evidence, now, args.kind, args.key))
    return {"remembered": args.key, "kind": args.kind}


def observe(db, old, args):
    if args.version != old["resolve_version"]:
        raise ValueError("Версия отличается от проверенной. Сначала перепроверь приём")
    identity = args.kind, args.key, old["revision"], args.case
    previous = db.execute("""
        SELECT result, evidence FROM observations
        WHERE kind=? AND key=? AND revision=? AND case_id=?
    """, identity).fetchone()
    if previous:
        if tuple(previous) != (args.result, args.evidence):
            raise ValueError("Для этой проверки уже записан другой результат")
        return {"recorded": False, "duplicate": True}
    db.execute("INSERT INTO observations VALUES (?, ?, ?, ?, ?, ?, ?)",
               (*identity, args.result, args.evidence, stamp()))
    return {"recorded": True}


def change(path, args):
    if not path.exists() and args.command != "remember":
        if args.command == "retire":
            return {"retired": False}
        raise ValueError("Записи пока нет")
    with connect(path, write=True) as db:
        migrate(db)
        pair = args.kind, args.key
        old = db.execute("SELECT * FROM lessons WHERE kind=? AND key=?", pair).fetchone()
        if args.command == "remember":
            return remember(db, old, args)
        if args.command == "retire":
            updated = db.execute("""
                UPDATE lessons SET active=0, updated_at=? WHERE kind=? AND key=? AND active=1
            """, (stamp(), *pair))
            return {"retired": bool(updated.rowcount)}
        if not old or not old["active"] or old["revision"] != args.revision:
            raise ValueError("Активная редакция не найдена. Повтори list")
        if args.command == "record":
            return observe(db, old, args)
        if old["integrated_commit"] != args.commit:
            db.execute("UPDATE lessons SET integrated_commit=?, integrated_at=? WHERE kind=? AND key=?",
                       (args.commit, stamp(), *pair))
        return {"integrated": args.key, "commit": args.commit}


def read(skill, version):
    with connect(database(skill, "lessons.sqlite3")) as db:
        if not exists(db, "lessons"):
            return []
        rows = [dict(r) for r in db.execute("SELECT * FROM lessons ORDER BY kind, key")]
        stats = {}
        if exists(db, "observations"):
            stats = {(s["kind"], s["key"], s["revision"]): s for s in db.execute("""
                SELECT kind, key, revision, SUM(result='success') successes, SUM(result='issue') issues,
                    SUM(result='issue' AND (integrated_at IS NULL OR observed_at > integrated_at))
                        AS open_issues,
                    MAX(CASE WHEN result='success' THEN observed_at END) last_confirmed_at,
                    MAX(observed_at) last_observed_at
                FROM observations JOIN lessons USING (kind, key, revision)
                GROUP BY kind, key, revision
            """)}
    for row in rows:
        for name in COLUMNS:
            row.setdefault(name, 1 if name == "revision" else None)
        usage = stats.get((row["kind"], row["key"], row["revision"]))
        for key in ("successes", "issues", "open_issues"):
            row[key] = usage[key] if usage else 0
        for key in ("last_confirmed_at", "last_observed_at"):
            row[key] = usage[key] if usage else None
        row["skill"] = skill
        row["version"] = row["resolve_version"]
        row["needs_version_check"] = (
            row["kind"] == "technique" and row["version"] not in (INDEPENDENT, version)
        )
    return rows


def normalized(value):
    return " ".join(unicodedata.normalize("NFKC", value).casefold().split())


def audit_scope(row):
    if row["kind"] == "preference":
        key = row["key"]
        if key.startswith("youtube-"):  # Original channel keys predate shared-<topic>-.
            return "shared/youtube"
        parts = key.split("-", 2)
        if len(parts) == 3 and parts[0] == "shared":
            return "shared/" + parts[1]
    return row["skill"]


def audit(rows, since):
    report = {name: [] for name in (
        "review_for_skill", "integrated", "local_preferences", "repeated_issues",
        "mixed_results", "possible_conflicts", "retired", "unknown_dates"
    )}
    groups = {}
    changed = set()
    for row in rows:
        identity = "/".join((row["skill"], row["kind"], row["key"]))
        if row["active"]:
            # Always compare changes with older rules, even for an incremental audit.
            scope = (audit_scope(row), row["kind"], normalized(row["context"]))
            groups.setdefault(scope, {})[identity] = normalized(row["action"])
        # A Git annotation isn't new evidence or a change to the lesson.
        newest = max(row[name] or "" for name in ("updated_at", "last_observed_at"))
        if not newest:
            report["unknown_dates"].append(identity)
        if since and newest <= since:
            continue
        changed.add(identity)
        item = {"id": identity, "revision": row["revision"], "version": row["version"],
                "successes": row["successes"], "issues": row["issues"],
                "latest": newest or None, "commit": row["integrated_commit"]}
        if not row["active"]:
            report["retired"].append(item)
            continue
        if row["issues"] >= 2:
            report["repeated_issues"].append(identity)
        if row["issues"] and row["successes"]:
            report["mixed_results"].append(identity)
        if row["kind"] == "preference":
            report["local_preferences"].append(item)
        elif row["integrated_commit"]:
            report["integrated"].append(item)
        else:
            report["review_for_skill"].append(item)
    for actions in groups.values():
        if changed.intersection(actions) and len(set(actions.values())) > 1:
            report["possible_conflicts"].append(sorted(actions))
    advice = []
    if report["repeated_issues"] or report["mixed_results"] or report["possible_conflicts"]:
        advice.append("Сначала перепроверь спорные условия, версии и результаты.")
    if report["review_for_skill"]:
        advice.append("Сверь кандидатов с репозиторием. Предложи недостающие общие приёмы с проверкой.")
    if any(item["commit"] for item in report["retired"]):
        advice.append("Проверь, остались ли выведенные из употребления приёмы в общих инструкциях.")
    if not advice:
        advice.append("Новых оснований для изменения репозитория в проверенных записях нет.")
    if since and report["unknown_dates"]:
        advice.append("Записи без дат не включены в изменения. Для проверки запусти полный аудит.")
    return {**report, "advice": advice}


def suggestion_snapshot(skills):
    rows = [r for skill in skills for r in read(skill, None) if r["kind"] == "technique"]
    conflicts = audit(rows, None)["possible_conflicts"]
    return rows, {identity for group in conflicts for identity in group}


def run(args, parser, skills):
    snapshot = partial(suggestion_snapshot, skills)
    if args.command == "suggest":
        if args.claim is not None and not re.fullmatch(r"[a-f0-9]{64}", args.claim):
            parser.error("Нужен token из последней проверки suggest")
        return suggest(snapshot, args.claim)
    if args.command == "audit" or (args.command == "list" and args.preference_prefix):
        scopes = [args.skill] if args.skill else skills
    elif not args.skill:
        parser.error("Укажи --skill перед командой")
    else:
        scopes = [args.skill]
    if args.command == "audit":
        return audit([r for skill in scopes for r in read(skill, None)], args.since)
    if args.command == "list":
        records = [r for skill in scopes for r in read(skill, args.version) if r["active"]]
        if args.preference_prefix:
            return [r for r in records if r["kind"] == "preference"
                    and r["key"].startswith(args.preference_prefix)]
        return records
    if args.command in ("remember", "record") and (args.kind == "technique") != bool(args.version):
        parser.error("Для приёма укажи --version или --independent. У предпочтений нет версии")
    if args.command == "promote" and not re.fullmatch(r"[a-f0-9]{40}|[a-f0-9]{64}", args.commit):
        parser.error("Укажи полный хеш коммита с проверенной инструкцией")
    result = change(database(args.skill, "lessons.sqlite3"), args)
    if args.kind == "technique" and (args.command == "remember" or result.get("recorded")
                                     or result.get("retired")):
        # Check only after COMMIT. A broken sibling store cannot undo a saved lesson.
        try:
            proposal = suggest(snapshot)
            if proposal["ready"]:
                result["update_proposal"] = proposal
        except (OSError, sqlite3.Error):
            result["suggestion_error"] = "Не удалось проверить общую память. Повтори suggest."
    return result


def main():
    skills = catalog()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--skill", choices=skills)
    commands = parser.add_subparsers(dest="command", required=True)
    listing = commands.add_parser("list", help="Активные записи")
    listing.add_argument("--version", type=nonempty)
    listing.add_argument("--preference-prefix", type=nonempty)
    report = commands.add_parser("audit", help="Проверить изменения и кандидатов на перенос")
    report.add_argument("--since", type=cutoff)
    proposal = commands.add_parser("suggest", help="Проверить пороги по всему каталогу скиллов")
    proposal.add_argument("--claim", metavar="TOKEN", help="Занять одно предложение для показа автору")
    saving = commands.add_parser("remember", help="Создать или уточнить запись")
    recording = commands.add_parser("record", help="Зафиксировать независимую проверку")
    retiring = commands.add_parser("retire", help="Вывести запись из употребления")
    promoting = commands.add_parser("promote", help="Отметить проверенный перенос в Git")
    for command in (saving, retiring, recording):
        command.add_argument("kind", choices=KINDS)
        command.add_argument("key", type=slug)
    for command in (saving, recording):
        version = command.add_mutually_exclusive_group()
        version.add_argument("--version", type=nonempty)
        version.add_argument("--independent", dest="version", action="store_const", const=INDEPENDENT,
                             help="Приём не зависит от версии приложения или инструмента")
        command.add_argument("--evidence", type=nonempty, required=True)
    saving.add_argument("--when", dest="context", type=nonempty, required=True)
    saving.add_argument("--do", dest="action", type=nonempty, required=True)
    recording.add_argument("--case", type=slug, required=True)
    recording.add_argument("--result", choices=("success", "issue"), required=True)
    promoting.set_defaults(kind="technique")
    promoting.add_argument("key", type=slug)
    promoting.add_argument("--commit", required=True)
    for command in (recording, promoting):
        command.add_argument("--revision", type=int, required=True)
    print(json.dumps(run(parser.parse_args(), parser, skills), ensure_ascii=False))


def cli(error_label="Память скиллов недоступна"):
    os.umask(0o077)
    try:
        main()
    except (OSError, sqlite3.Error, ValueError) as error:
        sys.exit(f"{error_label}: {error}")


if __name__ == "__main__":
    cli()
