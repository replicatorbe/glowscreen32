"""Diagnostic téléchargeable, sans la clé ni l'adresse de la carte."""

from __future__ import annotations

from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.core import HomeAssistant

from . import GlowScreenConfigEntry


async def async_get_config_entry_diagnostics(hass: HomeAssistant, entry: GlowScreenConfigEntry) -> dict[str, Any]:
    """L'état de chaque écran."""
    screens = [
        {
            "name": screen.name,
            "online": screen.online,
            "hidden": sorted(screen.hidden),
            "queue": [command["do"] for _, command in screen.memory.queue],
            "diag": async_redact_data(screen.memory.diag, {"ip", "ssid"}),
            "layout": async_redact_data(screen.data, {"mac"}),
        }
        for screen in entry.runtime_data.screens.values()
    ]
    deposited = entry.runtime_data.firmware
    return {"firmware": deposited.version if deposited else None, "screens": screens}
