"""Static checks of repository files (manifest, HACS, licence, text style)."""

from __future__ import annotations

import ast
import json
import re
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
INTEGRATION_DIR = REPO_ROOT / "custom_components" / "szychtech_ems"

SEMVER = re.compile(r"^\d+\.\d+\.\d+$")
TEXT_SUFFIXES = {".py", ".json", ".md", ".toml", ".yaml", ".yml", ".txt", ".cfg"}
SKIP_DIRS = {
    ".git",
    ".venv",
    ".venv-ha",
    "venv",
    ".mypy_cache",
    ".ruff_cache",
    ".pytest_cache",
}
# Built with chr() so this file never contains the characters it forbids.
LONG_DASHES = {chr(0x2013): "EN DASH", chr(0x2014): "EM DASH"}


def _load_json(path: Path) -> dict[str, Any]:
    data = json.loads(path.read_text(encoding="utf-8"))
    assert isinstance(data, dict)
    return data


def _const_domain() -> str:
    """Read DOMAIN from const.py without importing the integration."""
    tree = ast.parse((INTEGRATION_DIR / "const.py").read_text(encoding="utf-8"))
    for node in tree.body:
        if (
            isinstance(node, ast.AnnAssign)
            and isinstance(node.target, ast.Name)
            and node.target.id == "DOMAIN"
            and isinstance(node.value, ast.Constant)
        ):
            return str(node.value.value)
    raise AssertionError("DOMAIN not found in const.py")


def _repo_text_files() -> list[Path]:
    return [
        p
        for p in REPO_ROOT.rglob("*")
        if p.is_file()
        and p.suffix in TEXT_SUFFIXES
        and not SKIP_DIRS.intersection(p.relative_to(REPO_ROOT).parts)
    ]


def test_manifest_required_keys() -> None:
    manifest = _load_json(INTEGRATION_DIR / "manifest.json")
    required = {
        "domain",
        "name",
        "codeowners",
        "documentation",
        "issue_tracker",
        "iot_class",
        "version",
    }
    assert required <= manifest.keys()
    assert SEMVER.match(manifest["version"])


def test_manifest_categories() -> None:
    """HA allows one to three categories (top-level or dotted subcategory)."""
    categories = _load_json(INTEGRATION_DIR / "manifest.json")["categories"]
    assert 1 <= len(categories) <= 3
    assert len(set(categories)) == len(categories)
    assert all(re.fullmatch(r"[a-z_]+(\.[a-z_]+)?", c) for c in categories)


def test_manifest_domain_matches_directory_and_const() -> None:
    manifest = _load_json(INTEGRATION_DIR / "manifest.json")
    assert manifest["domain"] == INTEGRATION_DIR.name == _const_domain()


def test_manifest_key_order_matches_hassfest() -> None:
    """hassfest expects domain, name, then the remaining keys sorted."""
    keys = list(_load_json(INTEGRATION_DIR / "manifest.json"))
    assert keys[:2] == ["domain", "name"]
    assert keys[2:] == sorted(keys[2:])


def test_versions_are_consistent() -> None:
    manifest = _load_json(INTEGRATION_DIR / "manifest.json")
    pyproject = (REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert f'version = "{manifest["version"]}"' in pyproject


def test_hacs_json() -> None:
    hacs = _load_json(REPO_ROOT / "hacs.json")
    assert hacs.get("name")
    if "homeassistant" in hacs:
        assert re.match(r"^\d{4}\.\d{1,2}\.\d+$", hacs["homeassistant"])


def test_licence_is_apache_2() -> None:
    licence = (REPO_ROOT / "LICENSE").read_text(encoding="utf-8")
    assert "Apache License" in licence
    assert "Version 2.0" in licence


def test_integration_does_not_use_voluptuous() -> None:
    """Home Assistant 2026.9+ replaced voluptuous with probatio."""
    offenders = [
        path.relative_to(REPO_ROOT).as_posix()
        for path in INTEGRATION_DIR.rglob("*.py")
        if re.search(
            r"^\s*(import|from)\s+voluptuous\b",
            path.read_text(encoding="utf-8"),
            re.MULTILINE,
        )
    ]
    assert offenders == []


def test_no_long_dashes_in_text_files() -> None:
    """Project style: only the plain hyphen-minus is used in text."""
    offenders = [
        f"{path.relative_to(REPO_ROOT).as_posix()}:{lineno}: {name}"
        for path in _repo_text_files()
        for lineno, line in enumerate(
            path.read_text(encoding="utf-8").splitlines(), start=1
        )
        for char, name in LONG_DASHES.items()
        if char in line
    ]
    assert offenders == []
