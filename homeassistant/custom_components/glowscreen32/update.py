"""La mise à jour du firmware, écran par écran et seulement sur demande."""

from __future__ import annotations

from typing import Any

from homeassistant.components.update import UpdateDeviceClass, UpdateEntity, UpdateEntityFeature
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import GlowScreenConfigEntry
from .const import DOMAIN
from .entity import ScreenEntity, add_screens
from .firmware import is_newer

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant, entry: GlowScreenConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    """Une entité par écran."""
    add_screens(entry, async_add_entities, lambda screen: [FirmwareUpdate(screen, "firmware")])


class FirmwareUpdate(ScreenEntity, UpdateEntity):
    """« Installer » autorise cette carte, et elle seule, pendant un quart d'heure."""

    _attr_device_class = UpdateDeviceClass.FIRMWARE
    _attr_supported_features = UpdateEntityFeature.INSTALL | UpdateEntityFeature.PROGRESS

    @property
    def installed_version(self) -> str | None:
        """La version annoncée par la carte."""
        return self.screen.memory.diag.get("fw")

    @property
    def latest_version(self) -> str | None:
        """Le binaire déposé, s'il est plus récent."""
        deposited = self.screen.runtime.firmware
        if deposited and is_newer(deposited.version, self.installed_version):
            return deposited.version
        return self.installed_version

    @property
    def in_progress(self) -> bool:
        """Autorisée, pas encore installée."""
        return self.screen.updating

    async def async_install(self, version: str | None, backup: bool, **kwargs: Any) -> None:
        """Demande à la carte de venir chercher le binaire."""
        if not self.screen.online:
            raise ServiceValidationError(translation_domain=DOMAIN, translation_key="offline")
        self.screen.allow_update()
