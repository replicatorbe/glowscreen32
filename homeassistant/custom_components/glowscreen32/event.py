"""Les appuis, utilisables comme déclencheur d'automatisation."""

from __future__ import annotations

from typing import Any

from homeassistant.components.event import EventEntity
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import GlowScreenConfigEntry
from .entity import ScreenEntity, add_screens

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant, entry: GlowScreenConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    """Une entité par écran."""
    add_screens(entry, async_add_entities, lambda screen: [PressEvent(screen, "press")])


class PressEvent(ScreenEntity, EventEntity):
    """Dernier appui."""

    _attr_event_types = ["press"]

    async def async_added_to_hass(self) -> None:
        """Suit les appuis."""
        await super().async_added_to_hass()
        self.async_on_remove(self.screen.subscribe_press(self._pressed))

    @callback
    def _pressed(self, details: dict[str, Any]) -> None:
        self._trigger_event("press", details)
        self.async_write_ha_state()
