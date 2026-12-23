"""Un interrupteur par page : affichée sur l'écran, ou masquée."""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import GlowScreenConfigEntry
from .const import DOMAIN
from .entity import ScreenEntity, add_screens
from .screen import Screen

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant, entry: GlowScreenConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    """Une page seule ne peut pas être masquée : rien à proposer."""
    wanted = {
        _unique_id(screen, page)
        for screen in entry.runtime_data.screens.values()
        for page in screen.data["pages"]
        if len(screen.data["pages"]) > 1
    }
    # Une page retirée de l'écran emporte son interrupteur.
    registry = er.async_get(hass)
    for item in er.async_entries_for_config_entry(registry, entry.entry_id):
        if item.domain == "switch" and item.unique_id not in wanted:
            registry.async_remove(item.entity_id)
    add_screens(
        entry,
        async_add_entities,
        lambda screen: [PageSwitch(screen, page) for page in screen.data["pages"] if len(screen.data["pages"]) > 1],
    )


def _unique_id(screen: Screen, page: dict[str, Any]) -> str:
    return f"{screen.mac}_page_{page['id']}"


class PageSwitch(ScreenEntity, SwitchEntity):
    """Une page affichée."""

    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, screen: Screen, page: dict[str, Any]) -> None:
        """Retient la page."""
        super().__init__(screen, "page")
        self._page = page["id"]
        self._attr_unique_id = _unique_id(screen, page)
        self._attr_translation_placeholders = {"page": page["title"]}

    @property
    def is_on(self) -> bool:
        """Affichée."""
        return self._page not in self.screen.hidden

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Affiche la page."""
        await self.screen.async_set_hidden(self.screen.hidden - {self._page})

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Masque la page, sauf la dernière."""
        if not await self.screen.async_set_hidden(self.screen.hidden | {self._page}):
            raise ServiceValidationError(translation_domain=DOMAIN, translation_key="last_page")
