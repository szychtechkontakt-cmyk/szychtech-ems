"""Guard the architectural boundary of the engine package.

The engine must stay pure Python: standard library only, relative imports
that never leave ``engine``, and no dependency on Home Assistant.
"""

from __future__ import annotations

import ast
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
INTEGRATION_DIR = REPO_ROOT / "custom_components" / "szychtech_ems"
ENGINE_DIR = INTEGRATION_DIR / "engine"
ENGINE_FILES = sorted(ENGINE_DIR.rglob("*.py"))


def boundary_violations(source: str, path: Path) -> list[str]:
    """Return boundary violations of ``source`` located at ``path``."""
    # Package depth below ``engine``: engine/x.py -> 0, engine/sub/x.py -> 1.
    depth = len(path.relative_to(ENGINE_DIR).parts) - 1
    violations: list[str] = []
    for node in ast.walk(ast.parse(source, filename=str(path))):
        if isinstance(node, ast.Import):
            top_names = [alias.name.split(".")[0] for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            if node.level > 0:
                # ``from .x`` stays in the current package; each extra dot
                # climbs one package up.
                if node.level - 1 > depth:
                    violations.append(
                        f"line {node.lineno}: relative import leaves engine"
                    )
                continue
            top_names = [(node.module or "").split(".")[0]]
        else:
            continue
        violations.extend(
            f"line {node.lineno}: non-stdlib import '{name}'"
            for name in top_names
            if name not in sys.stdlib_module_names
        )
    return violations


def test_engine_package_exists() -> None:
    assert (ENGINE_DIR / "__init__.py").is_file()


@pytest.mark.parametrize(
    "path", ENGINE_FILES, ids=lambda p: p.relative_to(ENGINE_DIR).as_posix()
)
def test_engine_imports_only_stdlib(path: Path) -> None:
    assert boundary_violations(path.read_text(encoding="utf-8"), path) == []


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("import homeassistant\n", "non-stdlib import 'homeassistant'"),
        ("from homeassistant.core import HomeAssistant\n", "'homeassistant'"),
        ("import numpy\n", "non-stdlib import 'numpy'"),
        ("from .. import const\n", "relative import leaves engine"),
    ],
)
def test_guard_detects_violations(source: str, expected: str) -> None:
    """Self-check: the guard really catches forbidden imports."""
    violations = boundary_violations(source, ENGINE_DIR / "probe.py")
    assert any(expected in v for v in violations), violations


def test_guard_accepts_allowed_imports() -> None:
    source = "import math\nfrom dataclasses import dataclass\nfrom .models import X\n"
    assert boundary_violations(source, ENGINE_DIR / "probe.py") == []


def test_engine_imports_without_home_assistant() -> None:
    """Import every engine module in a fresh interpreter with HA blocked."""
    script = (
        "import importlib, pkgutil, sys\n"
        "sys.modules['homeassistant'] = None\n"
        f"sys.path.insert(0, {str(INTEGRATION_DIR)!r})\n"
        "import engine\n"
        "for mod in pkgutil.walk_packages(engine.__path__, 'engine.'):\n"
        "    importlib.import_module(mod.name)\n"
    )
    result = subprocess.run(
        [sys.executable, "-I", "-c", script],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
