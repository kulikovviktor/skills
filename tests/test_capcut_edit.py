import json
from pathlib import Path
import plistlib
import subprocess
import sys
import tempfile
import unittest


SCRIPTS = Path(__file__).resolve().parents[1] / "skills" / "capcut-edit" / "scripts"


class CapCutEditCheck(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def cli(self, name, *args, success=True):
        result = subprocess.run([sys.executable, str(SCRIPTS / name), *map(str, args)],
                                text=True, capture_output=True)
        if not success:
            self.assertNotEqual(result.returncode, 0)
            return result
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def test_application_version_and_config_are_distinct_from_a_live_connection(self):
        app = self.root / "CapCut.app"
        (app / "Contents").mkdir(parents=True)
        (app / "Contents" / "Info.plist").write_bytes(plistlib.dumps({
            "CFBundleIdentifier": "com.lemon.lvoverseas", "CFBundleShortVersionString": "9.1", "CFBundleVersion": "19"}))
        package = self.root / "server"
        package.mkdir()
        (package / "package.json").write_text('{"name":"capcut-mcp","version":"0.1.0"}')
        config = self.root / "config.toml"
        config.write_text('[mcp_servers.capcut]\ncommand="node"\nargs=[' + json.dumps(str(package / "server.ts"))
                          + ']\nenabled=false\n[mcp_servers.capcut.env]\nSAMPLE_SECRET="must-stay-local"\n')
        report = self.cli("preflight.py", "--config", config, "--app", app)
        self.assertEqual(report["capcut"]["installations"][0]["version"], "9.1")
        self.assertEqual(report["mcp_config"]["status"], "disabled")
        self.assertEqual(report["local_package"]["version"], "0.1.0")
        self.assertIn("not_tested", report["live_mcp"])
        self.assertNotIn("must-stay-local", str(report))

    def test_absence_and_bad_metadata_are_distinguished(self):
        app = self.root / "Unknown.app"
        config = self.root / "missing.toml"
        result = self.cli("preflight.py", "--app", app, "--config", config)
        self.assertEqual(result["capcut"]["status"], "not_found_at_checked_paths")
        self.assertEqual(result["mcp_config"]["status"], "config_not_found")
        (app / "Contents").mkdir(parents=True)
        (app / "Contents" / "Info.plist").write_text('<?xml version="1.0"?><plist><dict>')
        config.write_text('[mcp_servers.capcut\n')
        result = self.cli("preflight.py", "--app", app, "--config", config)
        self.assertEqual(result["capcut"]["status"], "could_not_identify_at_checked_paths")
        self.assertEqual(result["capcut"]["installations"][0]["status"], "unreadable_metadata")
        self.assertEqual(result["mcp_config"]["status"], "config_unreadable")

    def test_active_timeline_segment_boundaries_and_resource_links(self):
        timeline = self.root / "Timelines" / "live"
        timeline.mkdir(parents=True)
        (self.root / "Timelines" / "project.json").write_text('{"main_timeline_id":"live"}')
        (self.root / "draft_info.json").write_text('{"duration":4000000,"tracks":[],"materials":{}}')
        first = {"material_id":"a", "enable_lut":True, "target_timerange":{"start":0,"duration":2_000_000},
                 "extra_material_refs":["placeholder", "authored-shadow"]}
        second = {"material_id":"b", "extra_material_refs":["authored-shadow"], "target_timerange":{"start":2_000_000,"duration":2_000_000}}
        layer = {"material_id":"p", "visible":True, "target_timerange":first["target_timerange"], "extra_material_refs":["lut"]}
        originals = self.root / "assets"
        originals.mkdir()
        (originals / "clip.mov").touch()
        cube = self.root / "test.cube"
        cube.touch()
        content = {"duration":4_000_000, "tracks":[{"type":"video", "segments":[first,second]},
                   {"type":"adjust", "segments":[layer]}], "materials":{
            "videos":[{"id":"a","path":"##_draftpath_placeholder_X_##/assets/clip.mov"},{"id":"b","path":"assets/offline.mov"}],
            "placeholders":[{"id":"p"}], "material_colors":[{"id":"placeholder"}],
            "effects":[{"id":"lut","type":"lut","value":.8,"path":str(cube)+";"+str(self.root)},
                       {"id":"authored-shadow","type":"shadow","value":.18}]}}
        (timeline / "draft_info.json").write_text(json.dumps(content))
        (timeline / "draft_content.json").write_bytes(b"opaque document")
        report = self.cli("inspect_grade.py", self.root, "--at", "1.999999")
        self.assertEqual(Path(report["file"]).name, "draft_info.json")
        self.assertEqual([Path(p).name for p in report["skipped_unreadable_timeline_files"]], ["draft_content.json"])
        a, b = report["active"]
        self.assertTrue(a["source"]["available"])
        self.assertEqual(a["luts"], [])
        self.assertEqual(a["shared_extra_refs"], [{"id":"authored-shadow","type":"shadow","segments":2}])
        self.assertEqual(b["luts"][0]["intensity_pct"], 80)
        self.assertTrue(b["luts"][0]["file"]["available"])
        self.assertTrue(b["luts"][0]["bundle"]["available"])
        adjacent = self.cli("inspect_grade.py", self.root, "--at", "2")["active"]
        self.assertEqual(len(adjacent), 1)
        self.assertFalse(adjacent[0]["source"]["available"])
        for t in ("4", "-1", "NaN"):
            self.cli("inspect_grade.py", self.root, "--at", t, success=False)
        (timeline / "draft_info.json").write_bytes(b"opaque too")
        self.cli("inspect_grade.py", self.root, "--at", "1", success=False)



if __name__ == "__main__":
    unittest.main()
