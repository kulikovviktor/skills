from datetime import datetime, timezone
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import unittest


HERE = Path(__file__).resolve().parents[1] / "skills/youtube-publish"
SCRIPT = HERE / "scripts/check_plan.py"
SPEC = importlib.util.spec_from_file_location("check_plan", SCRIPT)
plan = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(plan)
NOW = datetime(2031, 12, 1, tzinfo=timezone.utc)


class PublicationTest(unittest.TestCase):
    def setUp(self):
        sample = (HERE / "references/plan.md").read_text(encoding="utf-8").split("```json")[1].split("```")[0]
        self.data = json.loads(sample)
        self.drafts, self.rows = self.data["drafts"], self.data["plan"]

    def test_calendar_normalized_names_reordering_and_different_utc_day(self):
        self.drafts[0]["file"] = "Все\u0308   хорошо.mov"
        self.rows[0]["file"] = "всё хорошо"
        self.drafts.reverse()
        self.rows[0]["publish_at"] = "2033-01-01T01:15:00+03:00"
        self.data["busy"].append("2032-12-31T23:00:00Z")
        result = plan.check(self.data, NOW)["plan"]
        self.assertEqual([r["id"] for r in result], ["film-id", "short-id"])
        self.assertEqual(result[0]["utc"], "2032-12-31T22:15:00+00:00")
        self.assertTrue(result[0]["other_release_same_day"])

    def test_ambiguity_requires_matching_identity_and_duration(self):
        self.drafts.append(dict(self.drafts[1], id="similar"))
        with self.assertRaises(ValueError):
            plan.check(self.data, NOW)
        self.rows[1]["id"] = "short-id"
        self.assertEqual(plan.check(self.data, NOW)["plan"][1]["id"], "short-id")
        for changed in ({"seconds": 41}, {"format":"video"}, {"file":"Другая версия"}, {"id":"missing"}):
            with self.subTest(changed=changed), self.assertRaises(ValueError):
                plan.check(dict(self.data, plan=[dict(self.rows[1], **changed)]), NOW)

    def test_duplicate_slot_wrong_window_past_and_timezone(self):
        for invalid in ("2032-12-24T18:00:00+03:00", self.rows[0]["publish_at"],
                        "2032-12-22T18:31:00+04:00", "2032-12-31T18:00",
                        "2033-03-01T00:00:00+03:00", "2032-12-21T18:00:59+03:00"):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                plan.check(dict(self.data, plan=[self.rows[0], dict(self.rows[1], publish_at=invalid)]), NOW)
        with self.assertRaises(ValueError):
            plan.check(self.data, datetime(2032, 12, 27, 15, tzinfo=timezone.utc))

    def test_wrong_channel_missing_calendar_and_duplicate_target(self):
        with self.assertRaises(ValueError):
            plan.check(dict(self.data, channel="other"), NOW)
        with self.assertRaises(ValueError):
            plan.check(dict(self.data, busy=None), NOW)
        with self.assertRaises(ValueError):
            plan.check(dict(self.data, plan=[self.rows[0], dict(self.rows[0],
                       publish_at=self.rows[1]["publish_at"])]), NOW)

    def test_nonexistent_dst_local_time(self):
        when = "2032-03-14T02:30:00-05:00"
        data = {**self.data, "timezone":"America/New_York", "from":"2032-03-01",
                "plan":[dict(self.rows[0], publish_at=when)]}
        with self.assertRaises(ValueError):
            plan.check(data, NOW)

    def test_invalid_cli_emits_no_partial_plan(self):
        for bad in (None, {}, {"bad":1}, dict(self.data, timezone="Unknown/Zone"),
                    dict(self.data, drafts=[self.drafts[0]])):
            run = subprocess.run([sys.executable, "-B", str(SCRIPT)], input=json.dumps(bad),
                                 text=True, capture_output=True)
            self.assertNotEqual(run.returncode, 0)
            self.assertEqual(run.stdout, "")
            self.assertNotIn("Traceback", run.stderr)


if __name__ == "__main__":
    unittest.main()
