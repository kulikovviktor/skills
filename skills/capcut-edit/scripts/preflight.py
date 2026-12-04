#!/usr/bin/env python3
"""Check the local CapCut setup and the tools needed for the selected editing tasks."""
import argparse
import json
import os
import shutil
from importlib import metadata, util
from pathlib import Path
import platform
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


def command_version(name, flag="--version"):
    path = shutil.which(name)
    if not path:
        return {"status": "missing"}
    try:
        check = subprocess.run([path, flag], capture_output=True, text=True, errors="replace", timeout=8)
    except (OSError, subprocess.TimeoutExpired):
        return {"status": "could_not_run", "path": path}
    lines = (check.stdout or check.stderr).strip().splitlines()
    return {"status": "ready" if check.returncode == 0 else "could_not_run", "path": path,
            "version_line": lines[0][:180] if lines else ""}


def python_package(module, distribution):
    try:
        if util.find_spec(module) is not None:
            return {"status": "available_in_this_python", "version": metadata.version(distribution)}
    except (ImportError, ValueError, metadata.PackageNotFoundError):
        pass
    return {"status": "missing"}


def inspect_tools(profiles):
    result = {"python": {"path": sys.executable, "version": sys.version.split()[0]},
              "ffmpeg": command_version("ffmpeg", "-version"), "ffprobe": command_version("ffprobe", "-version")}
    if "mcp" in profiles:
        result.update(node=command_version("node"), git=command_version("git"))
    if "frames" in profiles:
        result["Pillow"] = python_package("PIL", "Pillow")
    if "audio" in profiles:
        result.update(numpy=python_package("numpy", "numpy"), scipy=python_package("scipy", "scipy"))
    if "speech" in profiles:
        engines = {"whisper-cli": command_version("whisper-cli", "--help"),
                   "faster-whisper": python_package("faster_whisper", "faster-whisper"),
                   "openai-whisper": python_package("whisper", "openai-whisper")}
        if sys.platform == "darwin" and platform.machine().lower() in {"arm64", "aarch64"}:
            engines["mlx-whisper"] = python_package("mlx_whisper", "mlx-whisper")
        result["speech_engines"] = engines
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--app", type=Path, help="macOS application bundle")
    parser.add_argument("--config", type=Path, help="Codex config.toml")
    parser.add_argument("--server-name", default="capcut", help="MCP entry in the Codex config")
    parser.add_argument("--mcp-dir", type=Path, help="Known local capcut-mcp package directory")
    parser.add_argument("--with-tools", action="append", default=[], choices=("mcp", "frames", "audio", "speech"),
                        help="Include task-specific helpers. Repeat for more than one profile.")
    args = parser.parse_args()
    default_dir = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex").expanduser()
    config, checkout = inspect_config((args.config or default_dir / "config.toml").expanduser(), args.server_name)
    package = args.mcp_dir.expanduser() if args.mcp_dir else checkout
    result = {"capcut": inspect_app(args.app), "mcp_config": config, "local_package": inspect_package(package),
              "media_tools": inspect_tools(args.with_tools),
              "live_mcp": "not_tested_here: call capcut_list_drafts in the active client"}
    print(json.dumps(result, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
