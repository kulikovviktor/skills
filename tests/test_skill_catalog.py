"""Exercise discovery and learning in a disposable clone, without installed skills or user data."""

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


REPO = Path(__file__).resolve().parents[1]


class SkillCatalogTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        home = Path(temp.name)
        self.root = home / "копия репозитория"
        self.skills = self.root / "skills"
        self.skills.mkdir(parents=True)
        self.data = home / "data"
        self.env = {**os.environ, "XDG_DATA_HOME": str(self.data)}
        shutil.copytree(REPO / "shared", self.root / "shared",
                        ignore=shutil.ignore_patterns("__pycache__"))

    def cli(self, script, *args, fail=False, root=None):
        path = (root or self.root) / "shared" / script
        result = subprocess.run([sys.executable, "-B", str(path), *args], cwd=self.root.parent,
                                env=self.env, text=True, capture_output=True)
        if fail:
            self.assertNotEqual(result.returncode, 0)
            self.assertNotIn("Traceback", result.stderr)
            return result.stderr
        self.assertEqual(result.returncode, 0, result.stderr)
        if result.stdout:
            return json.loads(result.stdout)

    def new(self, name):
        self.cli("skills.py", "new", name, "--title", "Документы",
                 "--description", 'Сверяет реквизиты отчёта, включая поле "Итого".')
        return self.skills / name / "SKILL.md"

    def lesson(self, name, *args, **kwargs):
        return self.cli("lessons.py", "--skill", name, *args, **kwargs)

    def test_every_shipped_skill_includes_learning(self):
        names = self.cli("skills.py", "check", root=REPO)
        self.assertTrue(names)
        self.assertEqual(names, self.cli("skills.py", "list", root=REPO))

    def test_new_skill_has_a_user_guide_and_check_detects_missing_or_wrong_examples(self):
        skill = self.new("report-editor")
        readme = skill.with_name("README.md")
        text = readme.read_text(encoding="utf-8")
        self.assertIn("# Документы", text)
        self.assertIn('включая поле "Итого"', text)
        self.assertGreaterEqual(text.count("$report-editor "), 2)
        self.assertIn("(SKILL.md)", text)
        for invalid in ("", "# Отчёт\n", "$report-editor-extra Проверь отчёт"):
            readme.write_text(invalid, encoding="utf-8")
            self.assertIn("README.md", self.cli("skills.py", "check", fail=True))
            self.assertEqual(readme.read_text(encoding="utf-8"), invalid)
        readme.unlink()
        self.assertIn("enable report-editor", self.cli("skills.py", "check", fail=True))
        self.assertEqual(self.cli("skills.py", "list"), ["report-editor"])
        self.assertFalse(readme.exists())
        before = skill.read_bytes()
        self.cli("skills.py", "enable", "report-editor")
        self.assertEqual(self.cli("skills.py", "check"), ["report-editor"])
        self.assertEqual(skill.read_bytes(), before)
        self.assertEqual(readme.read_text(encoding="utf-8"), text)

    def test_enabling_import_preserves_handwritten_readme(self):
        folder = self.skills / "report-editor"
        folder.mkdir()
        (folder / "SKILL.md").write_text("---\nname: report-editor\ndescription: Check\n---\n")
        guide = folder / "README.md"
        original = "# Проверка таблиц\r\n\r\n$report-editor Сверь суммы по столбцам.".encode()
        guide.write_bytes(original)
        self.cli("skills.py", "enable", folder.name)
        self.cli("skills.py", "enable", folder.name)
        self.assertEqual(guide.read_bytes(), original)
        self.assertEqual(self.cli("skills.py", "check"), [folder.name])

    def test_linked_readme_is_rejected_without_changing_the_skill_or_target(self):
        skill = self.new("local-doc")
        guide = skill.with_name("README.md")
        outside = self.root.parent / "outside.md"
        guide.rename(outside)
        try:
            guide.symlink_to(outside)
        except OSError as error:
            self.skipTest(str(error))
        before = skill.read_bytes(), outside.read_bytes()
        self.assertIn("README.md", self.cli("skills.py", "enable", "local-doc", fail=True))
        self.assertIn("README.md", self.cli("skills.py", "check", fail=True))
        self.assertEqual((skill.read_bytes(), outside.read_bytes()), before)
        self.assertTrue(guide.is_symlink())

    def test_new_unversioned_skill_learns_and_participates_without_registry_edits(self):
        self.assertEqual(self.cli("skills.py", "list"), [])
        name = "document-proof"
        entry = self.new(name)
        self.assertEqual(self.cli("skills.py", "check"), [name])
        self.assertEqual(self.lesson(name, "list"), [])
        self.assertFalse(self.data.exists())
        self.lesson(name, "remember", "technique", "totals", "--independent",
                    "--when", "Проверка итогов", "--do", "Сверить строки",
                    "--evidence", "Суммы совпали")
        saved, = self.lesson(name, "list")
        self.assertFalse(saved["needs_version_check"])
        self.assertEqual(saved["skill"], name)
        for n in range(3):
            event = self.lesson(name, "record", "technique", "totals", "--independent",
                                "--revision", "1", "--case", f"proof-{n}", "--result", "success",
                                "--evidence", "Проверено")
        self.assertEqual(event["update_proposal"]["items"][0]["skill"], name)
        report = self.cli("lessons.py", "audit")
        self.assertEqual(report["review_for_skill"][0]["successes"], 3)
        token = self.cli("lessons.py", "suggest")["token"]
        self.assertTrue(self.cli("lessons.py", "suggest", "--claim", token)["claimed"])
        self.assertFalse(self.cli("lessons.py", "suggest")["ready"])
        self.lesson(name, "promote", "totals", "--revision", "1", "--commit", "a" * 40)
        self.assertEqual(len(self.cli("lessons.py", "audit")["integrated"]), 1)
        self.assertTrue((self.data / "codex" / name / "lessons.sqlite3").is_file())
        self.assertFalse(list(self.root.rglob("*.sqlite3")))
        self.assertTrue(entry.exists())

    def test_discovery_works_for_imports_and_enabling_does_not_replace_content(self):
        folder = self.skills / "note-editor"
        folder.mkdir()
        entry = folder / "SKILL.md"
        source = ("---\r\nname: 'note-editor'\r\ndescription: >\r\n  Правит заметки\r\n"
                  "---\r\n\r\n# Заметки\r\n\r\nОставь речь автора.").encode()
        entry.write_bytes(source)
        self.assertEqual(self.cli("skills.py", "list"), [folder.name])
        self.assertEqual(self.lesson(folder.name, "list"), [])
        self.assertIn("enable note-editor", self.cli("skills.py", "check", fail=True))
        self.assertEqual(entry.read_bytes(), source)
        self.cli("skills.py", "enable", folder.name)
        connected = entry.read_bytes()
        guide = (folder / "README.md").read_text(encoding="utf-8")
        self.assertIn("$note-editor ", guide)
        self.assertIn("Правит заметки", guide)
        self.assertTrue(connected.startswith(source))
        self.assertNotIn(b"\n", connected.replace(b"\r\n", b""))
        self.assertEqual(self.cli("skills.py", "check"), [folder.name])
        self.cli("skills.py", "enable", folder.name)
        self.cli("skills.py", "new", folder.name, "--description", "Другое", fail=True)
        self.assertEqual(entry.read_bytes(), connected)
        self.assertFalse(self.data.exists())

    def test_only_shared_preferences_are_checked_for_cross_skill_conflicts(self):
        for name in ("reports", "tables"):
            self.new(name)
            for key in ("shared-reports-tone", "local-tone", "youtube-style"):
                self.lesson(name, "remember", "preference", key, "--when", "Заголовок",
                            "--do", name, "--evidence", "Просьба")
        groups = self.cli("lessons.py", "audit")["possible_conflicts"]
        self.assertCountEqual(groups, [
            [f"{name}/preference/{key}" for name in ("reports", "tables")]
            for key in ("shared-reports-tone", "youtube-style")
        ])
        self.assertFalse(self.cli("lessons.py", "suggest")["ready"])

    def test_new_scopes_keep_lessons_separate_and_join_the_same_batch(self):
        names = ["invoice-reader", "policy-check", "trip-notes"]
        for name in names:
            self.new(name)
            event = self.lesson(name, "remember", "technique", "validate", "--version", "1.0",
                                "--when", "Проверка", "--do", name, "--evidence", "Проверено")
            self.lesson(name, "remember", "preference", "papers-tone", "--when", "Документы",
                        "--do", name, "--evidence", "Прямая просьба")
        proposal = event["update_proposal"]
        self.assertEqual({i["skill"] for i in proposal["items"]}, set(names))
        for name in names:
            self.assertEqual({r["action"] for r in self.lesson(name, "list")}, {name})
        prefs = self.cli("lessons.py", "list", "--preference-prefix", "papers-")
        self.assertEqual({r["skill"] for r in prefs}, set(names))
        # Moving a skill out of the repo stops its participation without erasing its memory.
        removed = self.skills / names[-1]
        outside = self.root.parent / removed.name
        removed.rename(outside)
        self.assertFalse(self.cli("lessons.py", "suggest", "--claim", proposal["token"])["claimed"])
        self.lesson(names[-1], "list", fail=True)
        self.assertEqual(len(self.cli("lessons.py", "audit")["review_for_skill"]), 2)
        outside.rename(removed)
        self.assertTrue(self.cli("lessons.py", "suggest")["ready"])
        self.assertEqual(len(self.lesson(names[-1], "list")), 2)

    def test_invalid_names_mismatched_metadata_and_links_never_redirect_writes(self):
        safe = self.new("safe")
        mismatched = self.skills / "mismatch"
        mismatched.mkdir()
        (mismatched / "SKILL.md").write_bytes(safe.read_bytes())
        for name in ("../other", "x/y", ".", "UPPER", "a--b", "x" * 65):
            self.cli("skills.py", "new", name, "--description", "Проверка", fail=True)
        self.assertEqual(self.cli("skills.py", "list"), ["safe"])
        self.assertIn("mismatch", self.cli("skills.py", "check", fail=True))
        self.lesson("mismatch", "list", fail=True)
        self.lesson("../other", "list", fail=True)
        self.assertFalse((self.root / "other").exists())
        self.assertFalse(self.data.exists())

    def test_linked_folder_and_manifest_cannot_modify_external_files(self):
        outside = self.root.parent / "outside"
        outside.mkdir()
        text = "---\nname: alias\ndescription: Test\n---\n"
        source = outside / "SKILL.md"
        source.write_text(text, encoding="utf-8")
        try:
            (self.skills / "alias").symlink_to(outside, target_is_directory=True)
            nested = self.skills / "linked"
            nested.mkdir()
            (nested / "SKILL.md").symlink_to(source)
        except OSError as error:
            self.skipTest(str(error))
        self.assertEqual(self.cli("skills.py", "list"), [])
        for name in ("alias", "linked"):
            self.cli("skills.py", "enable", name, fail=True)
            self.lesson(name, "list", fail=True)
        self.assertEqual(source.read_text(encoding="utf-8"), text)
        self.assertFalse(self.data.exists())


if __name__ == "__main__":
    unittest.main()
