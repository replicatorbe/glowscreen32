"""GlowScreen32 : les écrans tactiles ESP32, pilotés par Home Assistant."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import voluptuous as vol
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import ATTR_DEVICE_ID, EVENT_HOMEASSISTANT_STOP, Platform
from homeassistant.core import HomeAssistant, ServiceCall, callback
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.storage import STORAGE_DIR, Store
from homeassistant.helpers.typing import ConfigType

from . import firmware, model
from .const import DOMAIN, SUBENTRY_SCREEN
from .screen import Memory, Screen
from .view import GlowScreenView

type GlowScreenConfigEntry = ConfigEntry[Runtime]

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)
PLATFORMS = [
    Platform.BINARY_SENSOR,
    Platform.BUTTON,
    Platform.EVENT,
    Platform.NOTIFY,
    Platform.SENSOR,
    Platform.SWITCH,
    Platform.UPDATE,
]


@dataclass
class Shared:
    """Ce qui survit au rechargement de l'intégration."""

    memories: dict[str, Memory] = field(default_factory=dict)
    unknown: dict[str, str] = field(default_factory=dict)


class Runtime:
    """L'intégration en marche."""

    def __init__(self, hass: HomeAssistant, entry: GlowScreenConfigEntry, shared: Shared) -> None:
        """Prépare un écran par sous-entrée."""
        self.hass = hass
        self.entry = entry
        self.shared = shared
        self.firmware: firmware.Firmware | None = None
        self.store: Store[dict[str, list[str]]] = Store(hass, 1, f"{DOMAIN}.pages")
        self.screens: dict[str, Screen] = {}
        for subentry in entry.subentries.values():
            if subentry.subentry_type == SUBENTRY_SCREEN:
                data = model.normalize(dict(subentry.data))
                memory = shared.memories.setdefault(data["mac"], Memory())
                self.screens[data["mac"]] = Screen(hass, self, subentry.subentry_id, subentry.title, data, memory)

    async def async_load(self) -> None:
        """Relit le binaire et les pages masquées."""
        self.firmware = await self.hass.async_add_executor_job(firmware.load, firmware_folder(self.hass))
        hidden = await self.store.async_load() or {}
        for mac, screen in self.screens.items():
            screen.hidden = set(hidden.get(mac, [])) & {page["id"] for page in screen.data["pages"]}

    async def async_save_hidden(self) -> None:
        """Retient les pages masquées."""
        await self.store.async_save({mac: sorted(screen.hidden) for mac, screen in self.screens.items()})

    @callback
    def note_unknown(self, mac: str, address: str) -> None:
        """Retient un écran pas encore déclaré, pour le proposer à l'ajout."""
        if mac in self.shared.unknown or len(self.shared.unknown) < 20:
            self.shared.unknown[mac] = address

    @callback
    def firmware_seen(self, screen: Screen, version: str) -> None:
        """La carte annonce une version : la mise à jour demandée est finie si c'est la bonne."""
        if self.firmware and version == self.firmware.version:
            screen.memory.ota_until = 0
        registry = dr.async_get(self.hass)
        if device := registry.async_get_device_by_identifier((DOMAIN, screen.mac), self.entry.entry_id):
            registry.async_update_device(device.id, sw_version=version)


def firmware_folder(hass: HomeAssistant) -> Path:
    """Le dossier du binaire, hors du dossier « www » : il contient des secrets."""
    return Path(hass.config.path(STORAGE_DIR, DOMAIN))


def shared_state(hass: HomeAssistant) -> Shared:
    """L'état commun aux rechargements."""
    return hass.data.setdefault(DOMAIN, Shared())


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Déclare le point d'entrée et les actions."""
    hass.http.register_view(GlowScreenView())
    _register_actions(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: GlowScreenConfigEntry) -> bool:
    """Met les écrans en service."""
    runtime = Runtime(hass, entry, shared_state(hass))
    await runtime.async_load()
    entry.runtime_data = runtime
    for screen in runtime.screens.values():
        runtime.shared.unknown.pop(screen.mac, None)
        screen.start()

    @callback
    def close(_event: Any = None) -> None:
        # Sans cela, un ping retenu 25 s ferait attendre l'arrêt de Home Assistant.
        for screen in runtime.screens.values():
            screen.close()

    entry.async_on_unload(close)
    entry.async_on_unload(hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STOP, close))
    entry.async_on_unload(entry.add_update_listener(_reload))
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def _reload(hass: HomeAssistant, entry: GlowScreenConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: GlowScreenConfigEntry) -> bool:
    """Arrête les écrans."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


def _register_actions(hass: HomeAssistant) -> None:
    def screens(call: ServiceCall) -> list[Screen]:
        registry = dr.async_get(hass)
        found = []
        for device_id in call.data[ATTR_DEVICE_ID]:
            device = registry.async_get(device_id)
            macs = {key for domain, key in device.identifiers if domain == DOMAIN} if device else set()
            for entry in hass.config_entries.async_loaded_entries(DOMAIN):
                found += [screen for mac, screen in entry.runtime_data.screens.items() if mac in macs]
        if not found:
            raise ServiceValidationError(translation_domain=DOMAIN, translation_key="unknown_screen")
        return found

    def page_id(screen: Screen, title: str) -> str:
        for page in screen.data["pages"]:
            if title.strip().lower() in (page["title"].lower(), page["id"].lower()):
                return page["id"]
        raise ServiceValidationError(
            translation_domain=DOMAIN,
            translation_key="unknown_page",
            translation_placeholders={"screen": screen.name, "page": title},
        )

    async def send_message(call: ServiceCall) -> None:
        for screen in screens(call):
            try:
                screen.enqueue("message", text=call.data["message"], duration=call.data["duration"])
            except model.ModelError as err:
                raise ServiceValidationError(translation_domain=DOMAIN, translation_key="empty_message") from err

    async def open_page(call: ServiceCall) -> None:
        for screen in screens(call):
            screen.enqueue("page", page_id=page_id(screen, call.data["page"]))

    async def show_only_page(call: ServiceCall) -> None:
        for screen in screens(call):
            keep = page_id(screen, call.data["page"])
            await screen.async_set_hidden({page["id"] for page in screen.data["pages"]} - {keep})

    async def show_all_pages(call: ServiceCall) -> None:
        for screen in screens(call):
            await screen.async_set_hidden(set())

    target = {vol.Required(ATTR_DEVICE_ID): vol.All(cv.ensure_list, [cv.string])}
    page = target | {vol.Required("page"): cv.string}
    message = target | {
        vol.Required("message"): cv.string,
        vol.Optional("duration", default=30): vol.All(vol.Coerce(int), vol.Range(1, 600)),
    }
    for name, handler, schema in (
        ("send_message", send_message, message),
        ("open_page", open_page, page),
        ("show_only_page", show_only_page, page),
        ("show_all_pages", show_all_pages, target),
    ):
        hass.services.async_register(DOMAIN, name, handler, vol.Schema(schema))
