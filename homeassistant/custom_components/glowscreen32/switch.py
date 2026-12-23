"""Un interrupteur par page : affichée sur l'écran, ou masquée."""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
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
    add_screens(
        entry,
        async_add_entities,
        lambda screen: [PageSwitch(screen, page) for page in screen.data["pages"] if len(screen.data["pages"]) > 1],
    )


class PageSwitch(ScreenEntity, SwitchEntity):
    """Une page affichée."""

    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, screen: Screen, page: dict[str, Any]) -> None:
        """Retient la page."""
        super().__init__(screen, "page")
        self._page = page["id"]
        self._attr_unique_id = f"{screen.mac}_page_{page['id']}"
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
