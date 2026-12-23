"""L'écran donne-t-il signe de vie ?"""

from __future__ import annotations

from homeassistant.components.binary_sensor import BinarySensorDeviceClass, BinarySensorEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import GlowScreenConfigEntry
from .entity import ScreenEntity, add_screens

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant, entry: GlowScreenConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    """Une entité par écran."""
    add_screens(entry, async_add_entities, lambda screen: [OnlineSensor(screen, "online")])


class OnlineSensor(ScreenEntity, BinarySensorEntity):
    """En ligne."""

    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    @property
    def is_on(self) -> bool:
        """Contact récent."""
        return self.screen.online
