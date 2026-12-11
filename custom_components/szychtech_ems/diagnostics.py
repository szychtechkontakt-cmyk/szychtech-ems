"""Diagnostics download for SzychTech EMS."""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from homeassistant.core import HomeAssistant

from .coordinator import SzychEmsConfigEntry


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: SzychEmsConfigEntry
) -> dict[str, Any]:
    """Return diagnostics for a config entry.

    The entry holds no secrets yet. Once credentials or addresses appear,
    redact them here with ``async_redact_data``.
    """
    coordinator = entry.runtime_data
    data = coordinator.data
    simulation = data.simulation if data else None
    return {
        "entry": {
            "title": entry.title,
            "version": f"{entry.version}.{entry.minor_version}",
            "data": dict(entry.data),
            "options": dict(entry.options),
        },
        "integration_version": coordinator.integration_version,
        "last_update_success": coordinator.last_update_success,
        "data": None
        if data is None
        else {
            "status": data.status.value,
            "operating_mode": data.operating_mode.value,
            "source_mode": data.source_mode.value,
            "last_update": data.last_update.isoformat(),
            "update_count": data.update_count,
            "data_issues": dict(data.data_issues),
            "installation_check": None
            if data.commissioning is None
            else {
                "verdict": data.commissioning.verdict.value,
                "samples": data.commissioning.samples,
                "observed_seconds": data.commissioning.span.total_seconds(),
                "balance_mismatch_w": data.commissioning.balance_mismatch_w,
                "findings": [
                    {
                        "code": finding.code.value,
                        "severity": finding.severity.value,
                        "sensor": finding.subject,
                        "detail": dict(finding.detail or {}),
                    }
                    for finding in data.commissioning.findings
                ],
            },
            "entity_sources": {
                quantity.value: entity_id
                for quantity, entity_id in coordinator.entity_sources.items()
            },
        },
        "control": None
        if data is None or data.control is None
        else {
            "mode": data.control.mode.value,
            "state": data.control.state.value,
            "armed": data.control.armed,
            "stopped": data.control.stopped,
            "adapter": data.control.adapter,
            "failures": data.control.failures,
            "real_hardware_reachable": False,
            "commands": [
                {
                    "command": outcome.kind.value,
                    "requested_w": outcome.requested_w,
                    "approved_w": outcome.approved_w,
                    "sent": outcome.sent,
                    "reason": outcome.reason.value,
                }
                for outcome in data.control.outcomes
            ],
        },
        "simulation": None
        if simulation is None
        else {
            "status": simulation.status.value,
            "soc_pct": simulation.soc_pct,
            "flows": asdict(simulation.flows),
            "totals": asdict(simulation.totals),
            "currency": simulation.currency,
        },
    }
