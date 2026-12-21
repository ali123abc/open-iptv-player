"""Guards the core rule from ADR 0003: iptv_core must never import the UI."""

import ast
from pathlib import Path

CORE = Path(__file__).parent.parent / "src" / "iptv_core"
FORBIDDEN = ("flet", "flet_video", "iptv_app")


def test_core_has_no_ui_imports() -> None:
    for path in CORE.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text())):
            names: list[str] = []
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                names = [node.module]
            for name in names:
                assert name.split(".")[0] not in FORBIDDEN, f"{path.name} imports {name}"
