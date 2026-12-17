"""Compatibility entry point for the original Resolve memory CLI."""

from pathlib import Path
import sys


if __name__ == "__main__":
    shared = Path(__file__).resolve().parents[3] / "shared"
    sys.path.insert(0, str(shared))
    from lessons import cli

    sys.argv[1:1] = ["--skill", "davinci-resolve-edit"]
    cli("Память монтажа недоступна")
