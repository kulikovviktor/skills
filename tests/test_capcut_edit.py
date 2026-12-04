import copy
import json
import os
from pathlib import Path
import plistlib
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch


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

    def test_helpers_distinguish_missing_and_broken_tools(self):
        broken = self.root / ("ffmpeg.cmd" if os.name == "nt" else "ffmpeg")
        broken.write_text("@exit /b 1\n" if os.name == "nt" else "#!/bin/sh\nexit 1\n")
        broken.chmod(0o755)
        with patch.dict(os.environ, {"PATH": str(self.root)}):
            report = self.cli("preflight.py", "--config", self.root / "unused", "--with-tools", "mcp")
        tools = report["media_tools"]
        self.assertEqual(tools["ffmpeg"]["status"], "could_not_run")
        self.assertEqual(tools["ffprobe"]["status"], "missing")
        self.assertEqual(tools["node"]["status"], "missing")
        self.assertNotIn("speech_engines", tools)

    def test_fixed_matte_detects_a_render_gap_keyframe_and_changed_width(self):
        source = self.root / "black.mp4"
        source.touch()
        (self.root / "filmstrip").mkdir()
        mask = {"id": "m1", "resource_type": "mirror", "path": "##_draftpath_placeholder_X_##/filmstrip",
                "config": {"invert": True, "height": 0.5}}
        second_mask = {**copy.deepcopy(mask), "id": "m2"}
        stock = {"id": "v", "type": "video", "material_id": "7242541245686467845",
                 "source_platform": 1, "path": str(source)}
        first = {"material_id": "v", "speed": 0.1, "extra_material_refs": ["m1"],
                 "target_timerange": {"start": 0, "duration": 2_000_000}}
        second = {**first, "extra_material_refs": ["m2"], "target_timerange": {"start": 2_000_000, "duration": 500_000}}
        draft = {"duration": 2_500_000, "tracks": [{"name": "Matte", "type": "video", "segments": [first, second]}],
                 "materials": {"common_mask": [mask, second_mask], "videos": [stock]}}
        file = self.root / "draft_info.json"
        file.write_text(json.dumps(draft))
        report = self.cli("inspect_matte.py", self.root, "--track", "Matte")
        self.assertEqual((report["segments"], report["end_s"], report["issues"]), (2, 2.5, []))

        draft["materials"]["videos"].append({"id": "flat", "type": "video", "path": str(source)})
        first.update(material_id="flat", extra_material_refs=[])
        second["target_timerange"]["start"] += 40_000
        second["common_keyframes"] = [{"property_type": "KFTypeScaleX"}]
        result = self.cli("inspect_matte.py", self.root, "--track", "Missing", success=False)
        self.assertEqual(result.returncode, 2)
        file.write_text(json.dumps(draft))
        issues = self.cli("inspect_matte.py", self.root, "--track", "Matte", success=False)
        self.assertEqual(issues.returncode, 1)
        problems = " ".join(json.loads(issues.stdout)["issues"])
        for expected in ("library video", "one native mask", "gap", "keyframes", "last frame"):
            self.assertIn(expected, problems)

        first.update(material_id="v", extra_material_refs=["m1"])
        second_mask["config"]["height"] = 0.4
        file.write_text(json.dumps(draft))
        issues = self.cli("inspect_matte.py", self.root, "--track", "Matte", success=False)
        self.assertIn("differs from the first masked segment", issues.stdout)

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
