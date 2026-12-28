"""The one architectural rule: adapters do not know renderers exist."""
import ast
from pathlib import Path

ADAPTERS = Path(__file__).resolve().parents[1] / "rig" / "adapters"


def _imports(path: Path) -> set[str]:
    tree = ast.parse(path.read_text())
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom):
            names.add("." * (node.level or 0) + (node.module or ""))
    return names


def test_no_adapter_imports_a_renderer():
    for f in ADAPTERS.glob("*.py"):
        for name in _imports(f):
            assert "render" not in name, f"{f.name} imports {name}"
            assert "speech" not in name, f"{f.name} imports {name}"


def test_no_renderer_imports_an_adapter():
    render = Path(__file__).resolve().parents[1] / "rig" / "render"
    for f in render.glob("*.py"):
        for name in _imports(f):
            assert "adapter" not in name, f"{f.name} imports {name}"
