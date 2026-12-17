"""One local suggestion per batch of verified lessons across all four skills."""

from hashlib import sha256
import json

from store import connect, database, exists


THRESHOLDS = {"techniques": 3, "successes": 3, "issues": 2}


def digest(value):
    return sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def select(rows, conflicts, seen):
    additions, checks = [], []
    for row in rows:
        if not row["active"] or row["kind"] != "technique":
            continue
        identity = "/".join((row["skill"], row["kind"], row["key"]))
        failures = row["open_issues"]
        if failures >= THRESHOLDS["issues"]:
            reason = "check_rule"
        elif row["integrated_commit"] or row["issues"] or identity in conflicts:
            continue
        elif row["version"] and row["evidence"].strip():
            reason = "add_rule"
        else:
            continue
        # More observations on a previously proposed revision do not make a new rule.
        signal = digest((identity, row["revision"], reason, row["integrated_commit"]))
        if signal in seen:
            continue
        item = {"skill": row["skill"], "key": row["key"], "revision": row["revision"],
                "reason": reason, "successes": row["successes"], "issues": failures}
        group = checks if reason == "check_rule" else additions
        group.append((signal, item))

    if len(additions) < THRESHOLDS["techniques"]:
        additions = [entry for entry in additions if entry[1]["successes"] >= THRESHOLDS["successes"]]
    return checks + additions


def suggest(snapshot, claim=None):
    """Preview is read-only. Serialize claims, then recheck the complete, current batch."""
    path = database("skill-updates", "suggestions.sqlite3")
    with connect(path, write=claim is not None) as db:
        seen = set()
        if exists(db, "suggestions"):
            seen = {row["signal"] for row in db.execute("SELECT signal FROM suggestions")}
        rows, conflicts = snapshot()
        batch = select(rows, conflicts, seen)
        result = {"ready": bool(batch), "thresholds": THRESHOLDS}
        if batch:
            result["token"] = digest(batch)
            result["items"] = [item for _, item in batch]
        if claim is not None:
            result["claimed"] = claim == result.get("token")
            if result["claimed"]:
                db.execute("""
                    CREATE TABLE IF NOT EXISTS suggestions (
                        signal TEXT PRIMARY KEY, claimed_at TEXT DEFAULT CURRENT_TIMESTAMP
                    )
                """)
                db.executemany("INSERT INTO suggestions(signal) VALUES (?)",
                               [(signal,) for signal, _ in batch])
        return result
