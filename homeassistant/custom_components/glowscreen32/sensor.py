"""Les diagnostics que la carte joint à ses appels."""

from __future__ import annotations

from datetime import datetime

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import SIGNAL_STRENGTH_DECIBELS_MILLIWATT, EntityCategory, UnitOfInformation
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import GlowScreenConfigEntry
from .const import RESET_REASONS
from .entity import ScreenEntity, add_screens
from .screen import Screen

PARALLEL_UPDATES = 0
SENSORS = (
    SensorEntityDescription(
        key="rssi",
        device_class=SensorDeviceClass.SIGNAL_STRENGTH,
        native_unit_of_measurement=SIGNAL_STRENGTH_DECIBELS_MILLIWATT,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    SensorEntityDescription(key="boot", device_class=SensorDeviceClass.TIMESTAMP),
    SensorEntityDescription(key="rst", device_class=SensorDeviceClass.ENUM, options=RESET_REASONS),
    SensorEntityDescription(
        key="heap",
        device_class=SensorDeviceClass.DATA_SIZE,
        native_unit_of_measurement=UnitOfInformation.BYTES,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    SensorEntityDescription(
        key="blk",
        device_class=SensorDeviceClass.DATA_SIZE,
        native_unit_of_measurement=UnitOfInformation.BYTES,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    SensorEntityDescription(key="ip", entity_registry_enabled_default=False),
    SensorEntityDescription(key="ssid", entity_registry_enabled_default=False),
)


async def async_setup_entry(
    hass: HomeAssistant, entry: GlowScreenConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    """Les diagnostics de chaque écran."""
    add_screens(entry, async_add_entities, lambda screen: [DiagSensor(screen, item) for item in SENSORS])


class DiagSensor(ScreenEntity, SensorEntity):
    """Un diagnostic."""

    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, screen: Screen, description: SensorEntityDescription) -> None:
        """Retient la description."""
        super().__init__(screen, description.key)
        self.entity_description = description

    @property
    def available(self) -> bool:
        """La dernière valeur d'un écran éteint n'est plus une mesure."""
        return self.screen.online

    @property
    def native_value(self) -> str | int | datetime | None:
        """La dernière valeur reçue."""
        return self.screen.memory.diag.get(self.entity_description.key)
