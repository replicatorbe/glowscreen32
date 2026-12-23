"""Le point d'entrée des écrans : docs/api-contract.md, servi par le serveur web de Home Assistant."""

from __future__ import annotations

import hmac
import ipaddress
import json
import logging
import secrets
import time
from typing import TYPE_CHECKING, Any

from aiohttp import web
from homeassistant.components.http import KEY_HASS, HomeAssistantView
from homeassistant.util.network import is_local

from . import model
from .const import API_PATH, CONF_KEY, DOMAIN, MAX_PAYLOAD, OTA_WINDOW, SCHEMA_CURRENT
from .firmware import Firmware, is_newer

if TYPE_CHECKING:
    from . import Runtime
    from .screen import Screen

_LOGGER = logging.getLogger(__name__)


def _json(payload: dict[str, Any], status: int = 200) -> web.Response:
    body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode()
    if len(body) > MAX_PAYLOAD:
        _LOGGER.error(
            "Réponse de %s octets : la carte n'en lit que %s. Raccourcir les libellés", len(body), MAX_PAYLOAD
        )
    return web.Response(body=body, status=status, content_type="application/json", charset="utf-8")


def _error(code: str, status: int) -> web.Response:
    return _json({"ok": False, "error": code}, status)


class GlowScreenView(HomeAssistantView):
    """Le point d'entrée des écrans, sur le serveur web de Home Assistant."""

    url = API_PATH
    name = "api:glowscreen32"
    requires_auth = False  # la clé de l'intégration en tient lieu, voir get()

    def __init__(self) -> None:
        """Rien n'est ouvert tant qu'aucune mise à jour n'est demandée."""
        self._tokens: dict[str, tuple[float, str, str]] = {}
        self._refused: set[str] = set()

    async def get(self, request: web.Request) -> web.StreamResponse:
        """Toutes les requêtes des écrans."""
        entries = request.app[KEY_HASS].config_entries.async_loaded_entries(DOMAIN)
        if not entries:
            return _error("unavailable", 503)
        runtime: Runtime = entries[0].runtime_data
        # Un écran est toujours dans la maison : ce chemin n'existe pas depuis Internet.
        if not is_local(ipaddress.ip_address(request.remote)):
            return _error("bad_apikey", 401)
        query = dict(request.query)
        action = query.get("action", "")
        if action == "fwfile":
            return self._file(runtime, query.get("token", ""))
        key = request.headers.get("X-GLOWSCREEN32-APIKEY", "")
        if not hmac.compare_digest(key.encode("utf-8", "replace"), runtime.entry.data[CONF_KEY].encode()):
            if request.remote not in self._refused and len(self._refused) < 50:
                self._refused.add(request.remote)
                _LOGGER.warning("Clé refusée pour %s", request.remote)
            return _error("bad_apikey", 401)
        mac = model.normalize_mac(query.get("device", ""))
        if action not in ("layout", "press", "ping", "firmware") or not mac:
            return _error("bad_request", 400)
        screen = runtime.screens.get(mac)
        if screen is None:
            runtime.note_unknown(mac, request.remote)
            return _error("unknown_device", 404)
        header = request.headers.get("X-GLOWSCREEN32-SCHEMA", "").strip()
        schema = max(1, min(SCHEMA_CURRENT, int(header))) if header.isdecimal() and len(header) < 5 else 1
        screen.note_contact(query)
        if action == "ping":
            rev, wait = query.get("rev", "").strip(), query.get("wait", "")
            seconds = int(wait) if wait.isdecimal() and len(wait) < 5 else 0
            return _json(await screen.ping(schema, rev if len(rev) <= 16 else "", seconds))
        if action == "layout":
            return _json(screen.layout(schema))
        if action == "firmware":
            return self._firmware(runtime, screen, query.get("fw", ""))
        if screen.data["readonly"]:
            _LOGGER.warning("%s : appui refusé, l'écran est en lecture seule", screen.name)
            return _error("read_only", 403)
        rank = query.get("id", "")
        if not (rank.isascii() and rank.isdigit() and len(rank) <= 4):
            return _error("bad_request", 400)
        result = screen.press(int(rank), schema)
        return _json(result) if result else _error("unknown_button", 404)

    def _firmware(self, runtime: Runtime, screen: Screen, current: str) -> web.Response:
        """Propose le binaire, seulement après un « Installer » dans Home Assistant."""
        if not current:
            return _error("bad_request", 400)
        firmware = runtime.firmware
        if firmware is None or not screen.updating or not is_newer(firmware.version, current):
            return _json({"ok": True, "update": False})
        token = secrets.token_hex(16)
        now = time.monotonic()
        self._tokens = {key: value for key, value in self._tokens.items() if value[0] > now}
        self._tokens[token] = (now + OTA_WINDOW, firmware.sha256, screen.mac)
        return _json(
            {
                "ok": True,
                "update": True,
                "version": firmware.version,
                "url": f"{API_PATH}?action=fwfile&token={token}",
                "sha256": firmware.sha256,
                "size": firmware.size,
            }
        )

    def _file(self, runtime: Runtime, token: str) -> web.StreamResponse:
        """Le binaire. La carte le demande sans clé : le jeton aléatoire en tient lieu."""
        expires, sha256, mac = self._tokens.get(token, (0.0, "", ""))
        firmware: Firmware | None = runtime.firmware
        screen = runtime.screens.get(mac)
        if (
            expires < time.monotonic()
            or firmware is None
            or firmware.sha256 != sha256
            or screen is None
            or not screen.updating
        ):
            return _error("firmware_unavailable", 404)
        return web.FileResponse(firmware.path, headers={"Content-Type": "application/octet-stream"})
