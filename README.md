# SzychTech EMS

Universal, open-source energy management system (EMS) for Home Assistant:
monitoring, analysis and optimisation of energy flows for PV installations,
home batteries, households and EV charging.

> **Status: stage 1 of 9 - repository skeleton.** The integration does not
> provide entities or configuration yet. Do not install it on a production
> Home Assistant instance.

## Design principles

- Native Home Assistant custom integration, installable through HACS.
- Pure-Python optimisation engine (`custom_components/szychtech_ems/engine`)
  with **no Home Assistant imports**, tested independently.
- Works with existing Home Assistant entities from any vendor, and in a
  fully simulated mode without any hardware.
- All optimisation runs locally. No cloud services, no external AI models.
- Strict separation: optimiser -> safety validator -> executor.
- **Real device control is disabled** and cannot be enabled accidentally.
  SzychTech EMS never replaces hardware protection or a battery BMS.

See [docs/ARCHITEKTURA.md](docs/ARCHITEKTURA.md) (Polish) for the binding
architecture decisions.

## Installation (HACS, once released)

1. HACS -> Integrations -> menu -> *Custom repositories*.
2. Add this repository URL with category *Integration*.
3. Install **SzychTech EMS** and restart Home Assistant.

## Development

Engine and repository tests run locally on any OS (Python 3.13+):

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate   Linux/macOS: source .venv/bin/activate
pip install -r requirements_test.txt

python -m pytest          # engine + repository tests
ruff check .
ruff format --check .
mypy -p engine
mypy tests/unit
```

Home Assistant integration tests (`tests/integration`) need
`pytest-homeassistant-custom-component`, which does not support Windows.
They run in GitHub Actions on Linux; locally use Linux or WSL:

```bash
pip install -r requirements_test_ha.txt
python -m pytest tests/integration -o asyncio_mode=auto
```

## Placeholders to fill in before publishing

Values marked `TODO_GITHUB_LOGIN` are intentional placeholders:

- `custom_components/szychtech_ems/manifest.json`: `codeowners`,
  `documentation`, `issue_tracker`
- `.github/workflows/validate.yml`: temporary HACS `ignore` list

## Licence

Apache License 2.0, see [LICENSE](LICENSE).

This software is provided "as is", without warranty of any kind. Energy
equipment must always be protected by its own certified hardware safety
mechanisms.
