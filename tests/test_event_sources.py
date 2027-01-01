"""Every source the code records an event under has a plain name on System > Events
(events.json `sources`), and every name there is a source the code has (internal #771)."""
from __future__ import annotations

import ast
import json
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
EVENTS_JSON = REPO / "spa" / "src" / "i18n" / "locales" / "en" / "events.json"
FOLDERS = ("common", "controller", "dashboard", "integrations")
# Calls that name an event source, and which positional argument it is.
SOURCE_ARG = {"log_event": 1, "FolderTask": 0}
# The controller's loops: their failures are recorded under the task's name.
TASKS = REPO / "controller" / "background_tasks.py"


def _called(call: ast.Call) -> str | None:
    return call.func.id if isinstance(call.func, ast.Name) else getattr(call.func, "attr", None)


def _sources_in(path: Path) -> set[str]:
    positions = {**SOURCE_ARG, "start": 0} if path == TASKS else SOURCE_ARG
    found = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        value = None
        if isinstance(node, ast.Assign) and getattr(node.targets[0], "id", getattr(
                node.targets[0], "attr", "")).endswith("EVENT_SOURCE"):
            value = node.value
        elif isinstance(node, ast.Call):
            position = positions.get(_called(node))
            if position is not None and len(node.args) > position:
                value = node.args[position]
        if isinstance(value, ast.Constant) and isinstance(value.value, str):
            found.add(value.value)
    return found


def test_every_event_source_has_a_plain_name():
    in_code = set().union(*(
        _sources_in(path) for folder in FOLDERS for path in (REPO / folder).rglob("*.py")))
    named = set(json.loads(EVENTS_JSON.read_text(encoding="utf-8"))["sources"])
    assert in_code == named
