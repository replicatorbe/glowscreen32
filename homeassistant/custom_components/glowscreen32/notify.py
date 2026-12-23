"""Afficher un message par-dessus les boutons."""

from __future__ import annotations

from homeassistant.components.notify import NotifyEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import GlowScreenConfigEntry
from .entity import ScreenEntity, add_screens

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant, entry: GlowScreenConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    """Une entité par écran."""
    add_screens(entry, async_add_entities, lambda screen: [MessageEntity(screen, "message")])


class MessageEntity(ScreenEntity, NotifyEntity):
    """Un message de 64 caractères au plus, 30 secondes."""

    async def async_send_message(self, message: str, title: str | None = None) -> None:
        """Met le message en file."""
        self.screen.enqueue("message", text=f"{title} : {message}" if title else message)
