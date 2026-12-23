"""Les commandes à distance sans argument."""

from __future__ import annotations

from homeassistant.components.button import ButtonDeviceClass, ButtonEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import GlowScreenConfigEntry
from .entity import ScreenEntity, add_screens

PARALLEL_UPDATES = 0
BUTTONS = {
    "identify": ButtonDeviceClass.IDENTIFY,
    "reboot": ButtonDeviceClass.RESTART,
    "calibrate": None,
}


async def async_setup_entry(
    hass: HomeAssistant, entry: GlowScreenConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    """Un bouton par commande."""
    add_screens(entry, async_add_entities, lambda screen: [RemoteButton(screen, verb) for verb in BUTTONS])


class RemoteButton(ScreenEntity, ButtonEntity):
    """Une commande à distance."""

    def __init__(self, screen, verb: str) -> None:
        """Retient la commande."""
        super().__init__(screen, verb)
        self._verb = verb
        self._attr_device_class = BUTTONS[verb]
        self._attr_entity_category = EntityCategory.DIAGNOSTIC if verb == "identify" else EntityCategory.CONFIG

    @property
    def available(self) -> bool:
        """Un écran éteint ne recevra rien."""
        return self.screen.online

    async def async_press(self) -> None:
        """Met la commande en file."""
        self.screen.enqueue(self._verb)
