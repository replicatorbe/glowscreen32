"""Base commune des entités d'un écran."""

from __future__ import annotations

from collections.abc import Callable, Iterable

from homeassistant.helpers.device_registry import CONNECTION_NETWORK_MAC, DeviceInfo, format_mac
from homeassistant.helpers.entity import Entity
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import GlowScreenConfigEntry
from .const import DOMAIN
from .screen import Screen


class ScreenEntity(Entity):
    """Une entité rattachée à un écran."""

    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, screen: Screen, key: str) -> None:
        """Nomme l'entité d'après sa clé de traduction."""
        self.screen = screen
        self._attr_translation_key = key
        self._attr_unique_id = f"{screen.mac}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, screen.mac)},
            connections={(CONNECTION_NETWORK_MAC, format_mac(screen.mac))},
            manufacturer="GlowScreen32",
            model="ESP32-2432S028",
            name=screen.name,
            sw_version=screen.memory.diag.get("fw"),
        )

    async def async_added_to_hass(self) -> None:
        """Suit l'état de l'écran."""
        self.async_on_remove(self.screen.subscribe(self.async_write_ha_state))


def add_screens(
    entry: GlowScreenConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
    build: Callable[[Screen], Iterable[Entity]],
) -> None:
    """Ajoute les entités de chaque écran sous sa propre sous-entrée."""
    for screen in entry.runtime_data.screens.values():
        async_add_entities(build(screen), config_subentry_id=screen.subentry_id)
