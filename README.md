# SzychTech EMS

Universal, open-source energy management system (EMS) for Home Assistant:
monitoring, analysis and optimisation of energy flows for PV installations,
home batteries, households and EV charging.

> **Status: stage 7 of 9 - dashboard.** Setup through the UI, a simulated
> installation or your own sensors as data source, recommendations with
> explanations, an independent safety check and an energy flow dashboard.
> The EMS only **monitors and recommends**: nothing is sent to any device.
> Do not install it on a production Home Assistant instance yet.

## Energy flow dashboard

The dashboard is built from **native Home Assistant cards only**
(picture, tile with trend graph, gauge, history graph, markdown) and styled
like [szychtech.pl](https://szychtech.pl) through the **SzychTech** theme:
deep green, neon accent, glass cards.

- **Energy flow diagram** in Sankey style, provided by the integration as the
  image entity "Energy flow diagram". Sources (PV, grid, storage discharging)
  on the left flow to consumers (house, EV, storage charging, grid export) on
  the right; the **thickness of each ribbon is the power** it carries and
  particles move along it. Every card shows its power in kW, in words what it
  is doing ("Discharging", "Not charging", "Export") and the key figures
  (home autonomy, PV self-use, grid balance). The picture is drawn as one SVG
  with all captions inside, so it scales as a whole and no text is ever
  clipped; every text is fitted to its card (checked by tests with the
  widest numbers and longest captions, in Polish and English). Readings that
  are missing or out of date are left out instead of being drawn as current.
- **Key values** as tiles with 24 hour trend lines, storage charge gauge.
- **EMS recommendation** with its explanation, the independent safety check,
  strategy selector and settings with descriptive names, plus a short
  "how to read this" note.
- History and (in simulation) energy totals and savings.

Install the theme once: copy `themes/szychtech_ems.yaml` to
`<config>/themes/` and add to `configuration.yaml`:

```yaml
frontend:
  themes: !include_dir_merge_named themes
```

The dashboard selects the theme for its own view only; the rest of Home
Assistant keeps your theme. Without the theme the dashboard still works with
your default look.

Entity ids depend on your Home Assistant language, the installation name and
the devices you have, so the dashboard is generated for your installation
from the entities that really exist:

1. *Developer tools -> Actions*, choose **SzychTech EMS: Export dashboard**
   and run it (with more than one installation, pick one).
2. Copy the `yaml` value from the response.
3. *Settings -> Dashboards -> Add dashboard*, open it, three-dot menu
   *Edit dashboard -> Raw configuration editor*, paste and save.

Without access to the UI (development), `scripts/make_dashboard.py --config
/config --out dashboard.yaml` does the same from a config directory.
`docs/dashboard_example.yaml` is an example for a simulated installation named
"Dom" in an English Home Assistant. With your own sensors the same dashboard
works: the integration publishes normalised sensors (W, % and fixed signs)
under the same names, whatever units or signs your devices use.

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
2. Add `https://github.com/szychtechkontakt-cmyk/szychtech-ems` with
   category *Integration*.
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
export MYPYPATH=custom_components/szychtech_ems   # PowerShell: $env:MYPYPATH="..."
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

### Try it in a running Home Assistant

**Windows (one click):** run `scripts/windows/Start-HaCodespace.ps1`
(requires GitHub CLI logged in with the `codespace` scope). It creates or
wakes a GitHub Codespace, starts Home Assistant with this integration,
forwards port 8123 to `http://localhost:8123` and opens the browser. Keep
its window open; it reconnects automatically after Home Assistant restarts.

**Linux / WSL:** run `bash scripts/setup` once, then `bash scripts/develop`.

The dev container (`.devcontainer/`) installs Home Assistant on first start
and runs it supervised: restarts from the UI and crashes are recovered.

## Placeholders to fill in before publishing

- `.github/workflows/validate.yml`: the HACS check temporarily ignores
  `brands` until brand images are published.
- `hacs.json`: minimum Home Assistant version, verified in stage 2.

## Licence

Apache License 2.0, see [LICENSE](LICENSE).

This software is provided "as is", without warranty of any kind. Energy
equipment must always be protected by its own certified hardware safety
mechanisms.
