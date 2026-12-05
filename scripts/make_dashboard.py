#!/usr/bin/env python3
"""Generate the SzychTech EMS energy flow dashboard (native cards, YAML).

Entity ids depend on the Home Assistant language, the installation name and
the installed devices, so the dashboard is generated per installation. With a
config directory the ids are read from the entity registry (exact); without
one they are derived from names and assume an English Home Assistant.

Inside Home Assistant the service szychtech_ems.export_dashboard does the same
and needs no file access.

Examples:
    # Detect the installation from a Home Assistant config directory
    python scripts/make_dashboard.py --config config

    # Explicit installation named "Dom" using the simulation
    python scripts/make_dashboard.py --name Dom --mode simulation --out dash.yaml

Use the result as a YAML-mode dashboard or paste it into the raw
configuration editor of a dashboard (see README). Standard library only.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
INTEGRATION = REPO_ROOT / "custom_components" / "szychtech_ems"
DOMAIN = "szychtech_ems"


def _load_dashboard_module() -> Any:
    """Import dashboard.py by path (it has no relative imports)."""
    spec = importlib.util.spec_from_file_location(
        "szychtech_dashboard", INTEGRATION / "dashboard.py"
    )
    if spec is None or spec.loader is None:
        raise SystemExit("cannot load dashboard.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def find_entry(config_dir: Path, title: str | None) -> dict[str, Any] | None:
    """First SzychTech EMS config entry of a Home Assistant config directory."""
    path = config_dir / ".storage" / "core.config_entries"
    if not path.is_file():
        return None
    try:
        entries = json.loads(path.read_text(encoding="utf-8"))["data"]["entries"]
    except (OSError, ValueError, KeyError):
        return None
    ours = [e for e in entries if e.get("domain") == DOMAIN]
    if title is not None:
        ours = [e for e in ours if e.get("title") == title]
    return ours[0] if ours else None


def registry_entities(config_dir: Path, entry_id: str) -> list[tuple[str, str]]:
    """(unique_id, entity_id) of an entry's entities from the entity registry."""
    path = config_dir / ".storage" / "core.entity_registry"
    if not path.is_file():
        return []
    try:
        items = json.loads(path.read_text(encoding="utf-8"))["data"]["entities"]
    except (OSError, ValueError, KeyError):
        return []
    return [
        (item["unique_id"], item["entity_id"])
        for item in items
        if item.get("config_entry_id") == entry_id
        and item.get("platform") == DOMAIN
        and not item.get("disabled_by")
    ]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--config", type=Path, help="Home Assistant config dir")
    parser.add_argument("--name", help="installation name (default: Dom)")
    parser.add_argument(
        "--mode", choices=("simulation", "ha_entities"), help="data source"
    )
    parser.add_argument("--language", choices=("pl", "en"), default="pl")
    parser.add_argument("--out", type=Path, help="output file (default: stdout)")
    args = parser.parse_args(argv)

    dashboard = _load_dashboard_module()
    name, mode, options = "Dom", "simulation", {}
    registered: list[tuple[str, str]] = []

    if args.config is not None:
        entry = find_entry(args.config, args.name)
        if entry is not None:
            name = entry["title"]
            mode = entry["data"].get("source_mode", mode)
            options = entry.get("options") or {}
            registered = registry_entities(args.config, entry.get("entry_id", ""))
    if args.name and args.config is None:
        name = args.name
    if args.mode:
        mode = args.mode

    if registered:
        # Exact: the ids Home Assistant really assigned, in any language.
        entities = dashboard.ids_from_registry(entry["entry_id"], registered)
        text = dashboard.render_entities(
            entities, simulation=mode == "simulation", language=args.language
        )
    else:
        # No registry yet: derive the ids from names (assumes English ids).
        names = dashboard.load_names(INTEGRATION / "strings.json")
        text = dashboard.render(
            name,
            simulation=mode == "simulation",
            options=options,
            names=names,
            language=args.language,
        )

    if args.out is None:
        sys.stdout.write(text)
        return 0
    args.out.parent.mkdir(parents=True, exist_ok=True)
    # Rewrite only on change, so a running Home Assistant is not disturbed.
    if not args.out.is_file() or args.out.read_text(encoding="utf-8") != text:
        args.out.write_text(text, encoding="utf-8", newline="\n")
        print(f"Wrote {args.out} ({name}, {mode})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
