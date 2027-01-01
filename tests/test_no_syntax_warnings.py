"""Every tracked Python file compiles without a SyntaxWarning (internal #463).

An invalid escape such as '\\.' in a plain string is a SyntaxWarning on
Python 3.12 and is to become an error, so a file with one would stop
importing on a later Python. Raw strings (r'...\\.') say the same thing.
"""
from __future__ import annotations

import subprocess
import warnings
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent


def _tracked_python_files() -> list[str]:
    out = subprocess.run(["git", "ls-files", "*.py"], cwd=REPO, capture_output=True, text=True, check=True).stdout
    return out.split()


def test_no_tracked_python_file_gives_a_syntax_warning():
    found = []
    for path in _tracked_python_files():
        source = (REPO / path).read_text(encoding="utf-8")
        with warnings.catch_warnings():
            warnings.simplefilter("error", SyntaxWarning)
            try:
                compile(source, path, "exec")
            # Python 3.12's compiler turns a warning made an error into a SyntaxError.
            except (SyntaxWarning, SyntaxError) as warning:
                found.append(f"{path}: {warning}")

    assert found == []
