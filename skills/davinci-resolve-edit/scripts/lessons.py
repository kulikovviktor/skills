"""Compatibility entry point for the original Resolve memory CLI."""

from pathlib import Path
import runpy
import sys


if __name__ == "__main__":
    shared = Path(__file__).resolve().parents[3] / "shared"
    sys.path.insert(0, str(shared))
    sys.argv[1:1] = ["--skill", "davinci-resolve-edit"]
    runpy.run_path(str(shared / "lessons.py"), run_name="__main__")
