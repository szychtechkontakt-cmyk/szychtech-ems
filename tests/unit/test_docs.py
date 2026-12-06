"""Documentation must stay true: its code runs and its links lead somewhere."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
DOCS = [
    *sorted((REPO_ROOT / "docs").glob("*.md")),
    REPO_ROOT / "README.md",
    REPO_ROOT / "CHANGELOG.md",
    REPO_ROOT / "SECURITY.md",
    REPO_ROOT / "CONTRIBUTING.md",
]
LINK = re.compile(r"\]\(([^)\s]+)\)")
PYTHON_BLOCK = re.compile(r"```python\n(.*?)```", re.DOTALL)


def test_the_expected_documents_exist() -> None:
    names = {path.name for path in DOCS}
    for expected in (
        "INSTALACJA.md",
        "KONFIGURACJA.md",
        "STEROWANIE.md",
        "PRZYKLADY.md",
        "PILOT.md",
        "AUDYT.md",
        "ARCHITEKTURA.md",
        "README.md",
        "CHANGELOG.md",
        "SECURITY.md",
        "CONTRIBUTING.md",
    ):
        assert expected in names, expected
    assert all(path.is_file() for path in DOCS)


@pytest.mark.parametrize("path", DOCS, ids=lambda p: p.name)
def test_local_links_resolve(path: Path) -> None:
    text = path.read_text(encoding="utf-8")
    for target in LINK.findall(text):
        if target.startswith(("http://", "https://", "mailto:", "#")):
            continue
        file_part = target.split("#", 1)[0]
        assert (path.parent / file_part).resolve().exists(), (path.name, target)


def test_example_profiles_in_the_docs_run() -> None:
    """The code of PRZYKLADY.md builds real profiles with the real API."""
    text = (REPO_ROOT / "docs" / "PRZYKLADY.md").read_text(encoding="utf-8")
    blocks = PYTHON_BLOCK.findall(text)
    assert blocks, "no python example found"
    # The package __init__ needs Home Assistant; the engine does not.
    code = blocks[0].replace("custom_components.szychtech_ems.engine", "engine")
    namespace: dict[str, object] = {}
    exec(compile(code, "PRZYKLADY.md", "exec"), namespace)
    assert namespace["modbus_profile"] is not None
    assert namespace["mqtt_profile"] is not None


def test_safety_document_does_not_overpromise() -> None:
    text = (REPO_ROOT / "docs" / "STEROWANIE.md").read_text(encoding="utf-8")
    assert "nic nie jest wysyłane do prawdziwych urządzeń" in text
    assert "niedostępne w tej wersji" in text
    assert "nie zastępuje zabezpieczeń" in text.lower()
