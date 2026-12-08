"""Sensors of the plan ahead: expected result, strategy comparison and the best
hours for large appliances. All of them are estimates; none controls anything."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
)

from .coordinator import EmsCoordinator
from .engine.optimizer import Strategy
from .engine.planner import DEVICES, Device
from .entity import SzychEmsEntity
from .planning import PlanningData

PLAN_RESULT = SensorEntityDescription(
    key="plan_result",
    translation_key="plan_result",
    device_class=SensorDeviceClass.MONETARY,
    suggested_display_precision=2,
)
BEST_STRATEGY = SensorEntityDescription(
    key="best_strategy",
    translation_key="best_strategy",
    device_class=SensorDeviceClass.ENUM,
    options=[strategy.value for strategy in Strategy],
)


class _PlanningSensor(SzychEmsEntity, SensorEntity):
    @property
    def _planning(self) -> PlanningData | None:
        return self.coordinator.data.planning


class PlanResultSensor(_PlanningSensor):
    """Expected cost of the coming hours under the chosen strategy (negative:
    earnings), with the plan hour by hour."""

    _unrecorded_attributes = frozenset({"hours"})

    def __init__(self, coordinator: EmsCoordinator) -> None:
        super().__init__(coordinator, PLAN_RESULT)
        self._attr_native_unit_of_measurement = coordinator.currency

    @property
    def available(self) -> bool:
        planning = self._planning
        return super().available and planning is not None and planning.plan is not None

    @property
    def native_value(self) -> float | None:
        planning = self._planning
        if planning is None or planning.plan is None:
            return None
        return round(planning.plan.result, 2)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        planning = self._planning
        if planning is None or planning.plan is None:
            return {}
        plan = planning.plan
        return {
            "strategy": plan.strategy.value,
            "hours_planned": len(plan.steps),
            "energy_cost": round(plan.energy_cost, 2),
            "battery_wear": round(plan.wear_cost, 2),
            "stored_energy_value": round(plan.stored_value, 2),
            "without_battery": round(planning.without_battery, 2),
            "saving": round(planning.without_battery - plan.result, 2),
            "consumption_source": planning.load_source,
            "hours": [
                {
                    "time": step.start.isoformat(),
                    "pv_w": round(step.pv_w),
                    "load_w": round(step.load_w),
                    "battery_w": round(step.battery_w),
                    "grid_w": round(step.grid_w),
                    "soc": round(step.soc_pct, 1),
                    "buy": round(step.import_price, 4),
                    "sell": round(step.export_price, 4),
                    "reason": step.reason.value if step.reason else None,
                }
                for step in plan.steps
            ],
        }


class BestStrategySensor(_PlanningSensor):
    """The strategy that would cost least over the coming hours."""

    _unrecorded_attributes = frozenset({"results"})

    def __init__(self, coordinator: EmsCoordinator) -> None:
        super().__init__(coordinator, BEST_STRATEGY)

    @property
    def available(self) -> bool:
        planning = self._planning
        return super().available and planning is not None and planning.best is not None

    @property
    def native_value(self) -> str | None:
        planning = self._planning
        if planning is None or planning.best is None:
            return None
        return planning.best.value

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        planning = self._planning
        if planning is None or planning.best is None:
            return {}
        return {
            "results": {
                strategy.value: round(plan.result, 2)
                for strategy, plan in planning.comparison.items()
            },
            "without_battery": round(planning.without_battery, 2),
            "hours_planned": len(planning.hours),
            "market_prices": any(h.outlook is not None for h in planning.hours),
            "consumption_source": planning.load_source,
        }


class DeviceWindowSensor(_PlanningSensor):
    """When it is cheapest to start an appliance."""

    def __init__(self, coordinator: EmsCoordinator, device: Device) -> None:
        key = f"window_{device.key}"
        super().__init__(
            coordinator,
            SensorEntityDescription(
                key=key,
                translation_key=key,
                device_class=SensorDeviceClass.TIMESTAMP,
            ),
        )
        self._device = device

    @property
    def available(self) -> bool:
        planning = self._planning
        return (
            super().available
            and planning is not None
            and self._device.key in planning.windows
        )

    @property
    def native_value(self) -> datetime | None:
        planning = self._planning
        window = planning.windows.get(self._device.key) if planning else None
        return window.start if window else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        planning = self._planning
        window = planning.windows.get(self._device.key) if planning else None
        if window is None:
            return {}
        return {
            "end": window.end.isoformat(),
            "cost": round(window.cost, 2),
            "cost_now": round(window.cost_now, 2),
            "saving": round(window.saving, 2),
            "assumed_power_w": self._device.power_w,
            "assumed_hours": self._device.hours,
        }


def plan_entities(coordinator: EmsCoordinator) -> list[SensorEntity]:
    entities: list[SensorEntity] = [
        DeviceWindowSensor(coordinator, device) for device in DEVICES
    ]
    if coordinator.battery is not None:
        entities += [PlanResultSensor(coordinator), BestStrategySensor(coordinator)]
    return entities
