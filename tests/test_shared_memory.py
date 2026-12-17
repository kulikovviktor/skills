from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
SKILL = "davinci-resolve-edit"
SHA = "a" * 40


class LocalStoreTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.data = Path(temp.name) / "private"
        self.path = self.data / "codex" / SKILL / "lessons.sqlite3"

    def cli(self, name, *args, error=False):
        result = subprocess.run(
            [sys.executable, "-B", str(ROOT / "shared" / name), *args],
            env={**os.environ, "XDG_DATA_HOME": str(self.data)}, capture_output=True, text=True,
        )
        if error:
            self.assertNotEqual(result.returncode, 0)
            self.assertNotIn("Traceback", result.stderr)
            return result.stderr
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def lessons(self, *args, skill=SKILL, error=False):
        scope = ["--skill", skill] if skill else []
        return self.cli("lessons.py", *scope, *args, error=error)

    def save(self, key="clip", action="Сравнить кадры", **kwargs):
        return self.lessons("remember", "technique", key, "--version", "21.2",
                            "--when", "Смена ракурса", "--do", action, "--evidence", "Просмотрено",
                            **kwargs)

    def record(self, case="test-1", result="success", revision="1", version="21.2", **kwargs):
        return self.lessons("record", "technique", "clip", "--case", case, "--result", result,
                            "--evidence", "Сверены стыки", "--version", version,
                            "--revision", revision, **kwargs)

    def promote(self, revision="1", **kwargs):
        return self.lessons("promote", "clip", "--commit", SHA, "--revision", revision, **kwargs)

    def test_legacy_read_first_write_retirement_and_no_backdating(self):
        self.path.parent.mkdir(parents=True)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("""CREATE TABLE lessons(kind TEXT, key TEXT, context TEXT, action TEXT,
                       evidence TEXT, resolve_version TEXT, active INTEGER DEFAULT 1,
                       PRIMARY KEY(kind, key))""")
            db.executemany("INSERT INTO lessons VALUES ('technique',?,'scene','edit','result','21.2',?)",
                           [("clip", 1), ("old", 0)])
        baseline = self.path.read_bytes()
        first = self.lessons("list")[0]
        self.assertIsNone(first["created_at"])
        self.assertIsNone(first["last_confirmed_at"])
        self.assertEqual(first["successes"], 0)
        self.assertEqual(len(self.lessons("audit")["unknown_dates"]), 2)
        self.assertEqual(self.path.read_bytes(), baseline)
        self.promote()
        since = self.lessons("audit", "--since", "2001-02-03T00:00:00Z")
        self.assertEqual(len(since["unknown_dates"]), 2)
        self.assertEqual(since["integrated"], [])
        self.record()
        current, = self.lessons("list")
        self.assertEqual(current["evidence"], "result")
        self.assertEqual(current["successes"], 1)
        self.assertIsNone(current["created_at"])
        self.assertTrue(current["last_confirmed_at"])
        self.assertEqual(len(self.lessons("audit")["retired"]), 1)

    def test_independent_results_retry_revision_and_transfer(self):
        self.save()
        self.assertTrue(self.record()["recorded"])
        self.assertTrue(self.record()["duplicate"])
        self.record(result="issue", error=True)
        self.record(version="22", error=True)
        self.record("second", "issue")
        self.record("third", "issue")
        self.promote()
        self.save()
        current, = self.lessons("list")
        self.assertEqual((current["successes"], current["issues"]), (1, 2))
        self.assertEqual(current["integrated_commit"], SHA)
        report = self.lessons("audit")
        self.assertEqual(len(report["integrated"]), 1)
        self.assertEqual(report["repeated_issues"], [SKILL + "/technique/clip"])
        self.assertEqual(report["mixed_results"], report["repeated_issues"])
        self.assertEqual(report["review_for_skill"], [])
        self.save(action="Новая проверка")
        self.promote(error=True)
        self.record(error=True)
        changed, = self.lessons("list")
        self.assertEqual(changed["created_at"], current["created_at"])
        self.assertIsNone(changed["integrated_commit"])
        self.assertEqual((changed["revision"], changed["successes"], changed["issues"]), (2, 0, 0))
        self.assertEqual(len(self.lessons("audit")["review_for_skill"]), 1)
        self.lessons("retire", "technique", "clip")
        self.record(revision="2", error=True)
        self.save()
        self.assertEqual(self.lessons("list")[0]["revision"], 3)

    def test_incremental_audit_checks_older_context_without_leaking_preferences(self):
        self.assertFalse(self.lessons("audit", skill=None)["review_for_skill"])
        self.assertFalse(self.data.exists())
        self.save()
        since = self.lessons("list")[0]["created_at"]
        self.save(key="other", action="Другое действие")
        self.save(skill="capcut-edit", action="Инструкция CapCut")
        self.lessons("remember", "preference", "youtube-intro", "--when", "Начало",
                     "--do", "Личное пожелание", "--evidence", "Автор", skill="youtube-publish")
        audit = self.lessons("audit", "--since", since, skill=None)
        self.assertEqual(len(audit["review_for_skill"]), 2)
        self.assertEqual(len(audit["possible_conflicts"]), 1)
        self.assertEqual(len(audit["possible_conflicts"][0]), 2)
        self.assertNotIn("Личное пожелание", str(audit))
        prefs = self.lessons("list", "--preference-prefix", "youtube-", skill=None)
        self.assertEqual([p["skill"] for p in prefs], ["youtube-publish"])
        self.lessons("promote", "youtube-intro", "--commit", SHA, "--revision", "1",
                     skill="youtube-publish", error=True)
        self.lessons("audit", "--since", "2030-01-01", error=True)
        self.assertFalse(self.lessons("audit", "--since", "2999-01-01T00:00:00Z")["review_for_skill"])
        self.lessons("retire", "technique", "other")
        self.assertFalse(self.lessons("audit")["possible_conflicts"])

    def test_simultaneous_record_retries(self):
        self.save()
        with ThreadPoolExecutor(max_workers=4) as pool:
            outcomes = list(pool.map(self.record, ("a", "a", "b", "c")))
        self.assertEqual(sum(r["recorded"] for r in outcomes), 3)
        self.assertEqual(self.lessons("list")[0]["successes"], 3)

    def test_automatic_cross_skill_batch_is_private_and_claimed_only_once(self):
        self.assertFalse(self.lessons("suggest", skill=None)["ready"])
        self.assertFalse(self.data.exists())
        self.assertNotIn("update_proposal", self.save())
        self.assertNotIn("update_proposal", self.save(skill="capcut-edit"))
        self.lessons("remember", "preference", "youtube-private", "--when", "Личное",
                     "--do", "Не передавать", "--evidence", "Просьба", skill="youtube-metadata")
        self.assertFalse(self.lessons("suggest", skill=None)["ready"])
        event = self.save(skill="youtube-publish")["update_proposal"]
        self.assertEqual({i["skill"] for i in event["items"]}, {SKILL, "capcut-edit", "youtube-publish"})
        for secret in ("Личное", "youtube-private", "Смена ракурса", "Сравнить кадры", "Просмотрено"):
            self.assertNotIn(secret, str(event))
        self.assertEqual(event, self.lessons("suggest", skill=None))
        self.assertFalse((self.data / "codex" / "skill-updates").exists())
        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(lambda _: self.lessons(
                "suggest", "--claim", event["token"], skill=None), range(4)))
        self.assertEqual(sum(r["claimed"] for r in results), 1)
        self.assertNotIn("update_proposal", self.save())
        self.assertNotIn("update_proposal", self.save(skill="youtube-metadata"))
        self.assertFalse(self.lessons("suggest", skill=None)["ready"])
        self.assertEqual(len(self.lessons("audit", skill=None)["review_for_skill"]), 4)

    def test_single_reliable_technique_and_later_distinct_failure_signal(self):
        self.save()
        self.assertNotIn("update_proposal", self.record("a"))
        self.assertNotIn("update_proposal", self.record("a"))
        self.assertNotIn("update_proposal", self.record("b"))
        proposal = self.record("c")["update_proposal"]
        self.assertEqual(proposal["items"][0]["successes"], 3)
        self.assertEqual(proposal["items"][0]["reason"], "add_rule")
        self.assertTrue(self.lessons("suggest", "--claim", proposal["token"])["claimed"])
        self.assertNotIn("update_proposal", self.record("d"))
        self.assertNotIn("update_proposal", self.record("e", "issue"))
        problem = self.record("f", "issue")["update_proposal"]
        self.assertEqual(problem["items"][0]["reason"], "check_rule")
        self.assertTrue(self.lessons("suggest", "--claim", problem["token"])["claimed"])
        self.assertNotIn("update_proposal", self.record("g", "issue"))
        self.save(action="Уточнение")
        self.assertFalse(self.lessons("suggest")["ready"])
        for name in ("a", "b", "c"):
            event = self.record(name, revision="2")
        self.assertEqual(event["update_proposal"]["items"][0]["revision"], 2)

    def test_integration_resets_issue_threshold_but_preserves_full_audit(self):
        self.save()
        self.record("old", "issue")
        self.promote()
        self.assertNotIn("update_proposal", self.record("first", "issue"))
        self.assertNotIn("update_proposal", self.record("first", "issue"))
        self.assertEqual(len(self.lessons("audit")["repeated_issues"]), 1)
        problem = self.record("second", "issue")["update_proposal"]
        self.assertEqual(problem["items"][0]["issues"], 2)
        self.assertEqual(problem["items"][0]["reason"], "check_rule")
        self.lessons("retire", "technique", "clip")
        self.assertFalse(self.lessons("suggest", "--claim", problem["token"])["claimed"])

    def test_early_notice_does_not_spend_an_unrelated_lesson(self):
        self.save()
        self.save(skill="capcut-edit")
        for case in ("first", "second", "third"):
            self.record(case)
        first = self.lessons("suggest")
        self.assertEqual([r["skill"] for r in first["items"]], [SKILL])
        self.assertTrue(self.lessons("suggest", "--claim", first["token"])["claimed"])
        self.assertNotIn("update_proposal", self.save(skill="youtube-metadata"))
        pending = self.save(skill="youtube-publish")["update_proposal"]
        self.assertEqual({r["skill"] for r in pending["items"]},
                         {"capcut-edit", "youtube-metadata", "youtube-publish"})

    def test_preferences_do_not_trigger_a_repository_suggestion_even_on_repeated_failures(self):
        self.lessons("remember", "preference", "youtube-tone", "--when", "Тон",
                     "--do", "Сохранять юмор", "--evidence", "Просьба")
        for index, result in enumerate(["success"] * 3 + ["issue"] * 2):
            output = self.lessons("record", "preference", "youtube-tone", "--revision", "1",
                                  "--case", f"trial-{index}", "--result", result,
                                  "--evidence", "Проверка")
            self.assertNotIn("update_proposal", output)
        self.assertFalse(self.lessons("suggest")["ready"])

    def test_conflicts_and_unreliable_rules_do_not_inflate_batch_or_consume_newer_items(self):
        self.save()
        self.save(key="other", action="Обратное действие")
        self.save(skill="youtube-publish")
        self.save(skill="youtube-metadata")
        self.assertFalse(self.lessons("suggest")["ready"])
        before = self.lessons("retire", "technique", "other")["update_proposal"]
        self.record("failure", "issue")
        self.assertFalse(self.lessons("suggest")["ready"])
        latest = self.save(skill="capcut-edit")["update_proposal"]
        self.assertNotEqual(before["token"], latest["token"])
        self.assertFalse(self.lessons("suggest", "--claim", before["token"])["claimed"])
        self.assertTrue(self.lessons("suggest", "--claim", latest["token"])["claimed"])
        self.assertFalse(self.lessons("suggest")["ready"])

    def test_unavailable_sibling_does_not_undo_or_hide_successful_write(self):
        sibling = self.data / "codex" / "youtube-publish" / "lessons.sqlite3"
        sibling.parent.mkdir(parents=True)
        sibling.write_bytes(b"corrupt")
        saved = self.save()
        self.assertIn("suggestion_error", saved)
        self.assertEqual(self.lessons("list")[0]["key"], "clip")
        self.assertEqual(sibling.read_bytes(), b"corrupt")
        self.lessons("suggest", error=True)

    def test_music_history_normalization_identity_and_concurrent_use(self):
        def track(command, *args, artist="Musician", title="Ещё раз", **kwargs):
            return self.cli("music.py", command, "--artist", artist, "--title", title, *args, **kwargs)
        self.assertTrue(track("check")["empty"])
        self.assertFalse(self.data.exists())
        audio = self.data.parent / "input.wav"
        audio.write_bytes(b"synthetic test content")
        with ThreadPoolExecutor(max_workers=4) as pool:
            outcomes = list(pool.map(
                lambda _: track("use", "--track-id", "123", "--file", str(audio)), range(4)))
        self.assertEqual(sum(r["recorded"] for r in outcomes), 1)
        self.assertTrue(track("check", artist=" MUSICIAN ", title="ЕЩЕ\u0308   РАЗ!")["matches"])
        self.assertTrue(track("check", title="Ещё раз - Creative Cut - Solo")["matches"])
        self.assertTrue(track("check", title="Ещё раз - Instrumental Version")["matches"])
        self.assertTrue(track("check", title="Ещё раз - No Whistle")["matches"])
        self.assertFalse(track("check", title="Ещё раз - Scene 2")["matches"])
        self.assertTrue(track("check", "--track-id", "123", title="Другой")["matches"])
        self.assertTrue(track("check", "--file", str(audio), artist="Other")["matches"])
        self.assertFalse(track("check", title="Unknown")["matches"])
        history = self.cli("music.py", "list")
        self.assertEqual(len(history), 1)
        self.assertNotIn(str(audio), str(history))
        track("use", "--track-id", "https://example.org/song?token=value", error=True)
        track("use", "--file", str(audio.parent / "missing"), error=True)
        self.assertEqual(history, self.cli("music.py", "list"))


if __name__ == "__main__":
    unittest.main()
