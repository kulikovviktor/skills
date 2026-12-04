#!/usr/bin/env python3
"""Read local CapCut versions without launching apps, contacting servers or printing config secrets."""
import argparse
import json
import os
from pathlib import Path
import plistlib
import subprocess
import sys
from xml.parsers.expat import ExpatError

try:
    import tomllib
except ImportError:
    tomllib = None


def inspect_app(selected):
    if selected:
        candidates = [selected.expanduser()]
    elif sys.platform == "darwin":
        candidates = [Path("/Applications/CapCut.app"), Path.home() / "Applications/CapCut.app"]
    else:
        return {"status": "check_in_application"}
    installed = []
    for app in dict.fromkeys(path.resolve() for path in candidates):
        if not app.exists():
            continue
        try:
            with (app / "Contents/Info.plist").open("rb") as stream:
                info = plistlib.load(stream)
            if info.get("CFBundleIdentifier") != "com.lemon.lvoverseas" and "CapCut" not in (
                info.get("CFBundleDisplayName"), info.get("CFBundleName")
            ):
                installed.append({"path": str(app), "status": "unrecognized_bundle"})
                continue
            version = info.get("CFBundleShortVersionString")
            installed.append({"path": str(app), "status": "identified" if version else "unknown_version",
                              "version": version, "build": info.get("CFBundleVersion")})
        except (OSError, ValueError, ExpatError, plistlib.InvalidFileException, AttributeError):
            installed.append({"path": str(app), "status": "unreadable_metadata"})
    if not installed:
        return {"status": "not_found_at_checked_paths", "installations": []}
    recognized = any(candidate["status"] in {"identified", "unknown_version"} for candidate in installed)
    return {"status": "found" if recognized else "could_not_identify_at_checked_paths", "installations": installed}


def inspect_config(path, name):
    if not path.is_file():
        return {"status": "config_not_found"}, None
    if tomllib is None:
        return {"status": "toml_reader_unavailable"}, None
    try:
        with path.open("rb") as stream:
            servers = tomllib.load(stream).get("mcp_servers", {})
    except (OSError, ValueError):
        return {"status": "config_unreadable"}, None
    if not isinstance(servers, dict):
        return {"status": "config_unreadable"}, None
    if name not in servers:
        return {"status": "no_entry_for_name"}, None
    entry = servers[name]
    if not isinstance(entry, dict):
        return {"status": "config_unreadable"}, None
    public = {"status": "disabled" if entry.get("enabled") is False else "configured",
              "transport": "remote" if entry.get("url") else "stdio"}
    args = entry.get("args")
    if public["transport"] == "stdio" and isinstance(args, list):
        for arg in args:
            if isinstance(arg, str) and Path(arg).name in {"server.ts", "server.js", "server.mjs"}:
                script = Path(arg).expanduser()
                cwd = entry.get("cwd")
                if not script.is_absolute() and isinstance(cwd, str) and Path(cwd).expanduser().is_absolute():
                    script = Path(cwd).expanduser() / script
                if script.is_absolute():
                    return public, script.parent
    return public, None


def inspect_package(directory):
    if directory is None:
        return {"status": "identify_via_active_connection"}
    try:
        manifest = json.loads((directory / "package.json").read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return {"status": "manifest_unavailable"}
    if not isinstance(manifest, dict) or manifest.get("name") != "capcut-mcp":
        return {"status": "different_package"}
    version = manifest.get("version")
    result = {"status": "identified" if version else "unknown_version", "name": manifest["name"], "version": version}
    if (directory / ".git").exists():
        try:
            git = subprocess.run(["git", "-C", str(directory), "rev-parse", "--verify", "HEAD"],
                                 capture_output=True, text=True, timeout=5, check=False)
            if git.returncode == 0:
                result["revision"] = git.stdout.strip()
        except (OSError, subprocess.TimeoutExpired):
            pass
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--app", type=Path, help="macOS application bundle")
    parser.add_argument("--config", type=Path, help="Codex config.toml")
    parser.add_argument("--server-name", default="capcut", help="MCP entry in the Codex config")
    parser.add_argument("--mcp-dir", type=Path, help="Known local capcut-mcp package directory")
    args = parser.parse_args()
    default_dir = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex").expanduser()
    config, checkout = inspect_config((args.config or default_dir / "config.toml").expanduser(), args.server_name)
    package = args.mcp_dir.expanduser() if args.mcp_dir else checkout
    result = {"capcut": inspect_app(args.app), "mcp_config": config, "local_package": inspect_package(package),
              "live_mcp": "not_tested_here: call capcut_list_drafts in the active client"}
    print(json.dumps(result, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
