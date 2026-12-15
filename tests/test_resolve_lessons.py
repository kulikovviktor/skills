from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / "skills/davinci-resolve-edit/scripts/lessons.py"


class ResolveLessonsTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.data = Path(temp.name) / "данные для теста"
        self.env = {**os.environ, "XDG_DATA_HOME": str(self.data)}

    def run_cli(self, *args, success=True):
        run = subprocess.run(
            [sys.executable, str(SCRIPT), *args], env=self.env, capture_output=True, text=True
        )
        if not success:
            self.assertNotEqual(run.returncode, 0)
            return run.stderr
        self.assertEqual(run.returncode, 0, run.stderr)
        return json.loads(run.stdout)

    def remember(self, kind, key, action, version=None):
        args = ["remember", kind, key, "--when", "Разговор в шумном помещении",
                "--do", action, "--evidence", "Проверено на тестовом примере"]
        if version:
            args.extend(["--version", version])
        return self.run_cli(*args)

    def test_empty_reads_and_retire_do_not_create_storage(self):
        self.assertEqual(self.run_cli("list"), [])
        self.assertEqual(self.run_cli("list", "--preference-prefix", "youtube-"), [])
        self.assertFalse(self.run_cli("retire", "technique", "unknown")["retired"])
        self.assertFalse(self.data.exists())

    def test_scoped_read_returns_only_matching_active_preferences(self):
        self.remember("preference", "youtube-intro", "Начать с вопроса")
        self.remember("technique", "youtube-intro", "Проверить синхрон", "21.2.1.7")
        self.remember("preference", "other-youtube-intro", "Другое назначение")
        self.remember("preference", "youtube-old", "Старый вариант")
        self.run_cli("retire", "preference", "youtube-old")
        before = self.run_cli("list")
        selected = self.run_cli("list", "--preference-prefix", "youtube-")
        self.assertEqual([(r["key"], r["action"]) for r in selected],
                         [("youtube-intro", "Начать с вопроса")])
        self.assertEqual(self.run_cli("list"), before)
        self.run_cli("list", "--preference-prefix", " ", success=False)

    def test_durable_update_and_version_check(self):
        self.remember("technique", "lav-sync", "Проверить синхрон", "21.2.1.7")
        self.remember("technique", "lav-sync", "Проверить синхрон в конце дубля", "21.2.1.7")
        current = self.run_cli("list", "--version", "21.2.1.7")
        self.assertEqual(len(current), 1)
        self.assertEqual(current[0]["action"], "Проверить синхрон в конце дубля")
        self.assertFalse(current[0]["needs_version_check"])
        self.assertTrue(self.run_cli("list", "--version", "22.0")[0]["needs_version_check"])
        self.assertTrue(self.run_cli("list")[0]["needs_version_check"])

    def test_preference_and_technique_can_be_retired_independently(self):
        self.remember("technique", "speech", "Сверить канал", "21.2.1.7")
        self.remember("preference", "speech", "Оставить паузу в конце реплики")
        self.assertTrue(self.run_cli("retire", "technique", "speech")["retired"])
        self.assertFalse(self.run_cli("retire", "technique", "speech")["retired"])
        remaining = self.run_cli("list", "--version", "22.0")
        self.assertEqual([row["kind"] for row in remaining], ["preference"])
        self.assertFalse(remaining[0]["needs_version_check"])
        self.remember("technique", "speech", "Проверить оба канала", "22.0")
        self.assertEqual(len(self.run_cli("list", "--version", "22.0")), 2)

    def test_evidence_and_version_are_required_for_techniques(self):
        fields = ["--when", "Интервью", "--do", "Проверить шум", "--evidence"]
        self.run_cli("remember", "technique", "noise", *fields, " ", "--version", "21", success=False)
        self.run_cli("remember", "technique", "noise", *fields, "Замер", success=False)
        self.run_cli("remember", "preference", "noise", *fields, "Просьба", "--version", "21", success=False)
        self.assertFalse(self.data.exists())

    def test_parallel_saves_from_distinct_chats_do_not_lose_rules(self):
        keys = [f"dialogue-{i}" for i in range(8)]
        with ThreadPoolExecutor(max_workers=8) as pool:
            list(pool.map(lambda key: self.remember("preference", key, "Оставить реакцию"), keys))
        self.assertEqual([row["key"] for row in self.run_cli("list")], keys)

    def test_corrupt_storage_is_reported_and_left_intact(self):
        db = self.data / "codex" / "davinci-resolve-edit" / "lessons.sqlite3"
        db.parent.mkdir(parents=True)
        db.write_bytes(b"damaged database")
        error = self.run_cli("list", success=False)
        self.assertIn("Память монтажа недоступна", error)
        self.assertEqual(db.read_bytes(), b"damaged database")


if __name__ == "__main__":
    unittest.main()
