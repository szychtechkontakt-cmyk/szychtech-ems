"""The live energy flow diagram as an image entity."""

from __future__ import annotations

from homeassistant.components.image import ImageEntity, ImageEntityDescription
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from .coordinator import EmsCoordinator, SzychEmsConfigEntry
from .dashboard import language_for
from .engine.models import EnergySnapshot, Quantity
from .entity import SzychEmsEntity
from .flow_svg import LANDSCAPE, PORTRAIT, FlowInput, Layout, render_flow

PARALLEL_UPDATES = 0

FLOW_DIAGRAM = ImageEntityDescription(
    key="flow_diagram",
    translation_key="flow_diagram",
)
# The same diagram laid out for narrow, tall phone screens.
FLOW_DIAGRAM_PORTRAIT = ImageEntityDescription(
    key="flow_diagram_portrait",
    translation_key="flow_diagram_portrait",
)
LAYOUT_OF: dict[str, Layout] = {
    FLOW_DIAGRAM.key: LANDSCAPE,
    FLOW_DIAGRAM_PORTRAIT.key: PORTRAIT,
}


def flow_input(
    snapshot: EnergySnapshot,
    coordinator: EmsCoordinator,
    updated: str,
) -> FlowInput:
    """Fresh readings of a snapshot as input of the diagram.

    Readings that are missing or out of date are left out, so a dead sensor is
    never drawn as a current value.
    """
    max_age = coordinator.preferences.max_data_age

    def fresh(quantity: Quantity) -> float | None:
        return snapshot.fresh_value(quantity, max_age)

    return FlowInput(
        pv_w=fresh(Quantity.PV_POWER),
        load_w=fresh(Quantity.LOAD_POWER),
        grid_w=fresh(Quantity.GRID_POWER),
        battery_w=fresh(Quantity.BATTERY_POWER),
        ev_w=fresh(Quantity.EV_POWER),
        soc_pct=fresh(Quantity.BATTERY_SOC),
        has_battery=coordinator.battery is not None
        or Quantity.BATTERY_POWER in snapshot.readings,
        has_ev=Quantity.EV_POWER in snapshot.readings,
        updated=updated,
        simulated=snapshot.has_simulated_data,
    )


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SzychEmsConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data
    async_add_entities(
        FlowDiagramImage(coordinator, description)
        for description in (FLOW_DIAGRAM, FLOW_DIAGRAM_PORTRAIT)
    )


class FlowDiagramImage(SzychEmsEntity, ImageEntity):
    """Sankey style energy flow, rendered from the current snapshot.

    The picture is an SVG with every caption inside it, so it scales as one
    piece and nothing is clipped. Its timestamp changes with every update of
    the coordinator, which makes the dashboard load the new picture.
    """

    _attr_content_type = "image/svg+xml"

    def __init__(
        self,
        coordinator: EmsCoordinator,
        description: ImageEntityDescription = FLOW_DIAGRAM,
    ) -> None:
        SzychEmsEntity.__init__(self, coordinator, description)
        ImageEntity.__init__(self, coordinator.hass)
        self._layout = LAYOUT_OF[description.key]
        self._attr_image_last_updated = dt_util.utcnow()

    @property
    def available(self) -> bool:
        return super().available and self.coordinator.data.snapshot is not None

    @callback
    def _handle_coordinator_update(self) -> None:
        self._attr_image_last_updated = self.coordinator.data.last_update
        super()._handle_coordinator_update()

    async def async_image(self) -> bytes | None:
        data = self.coordinator.data
        if data.snapshot is None:
            return None
        updated = dt_util.as_local(data.last_update).strftime("%H:%M:%S")
        svg = render_flow(
            flow_input(data.snapshot, self.coordinator, updated),
            language_for(self.hass.config.language),
            self._layout,
        )
        return svg.encode("utf-8")
