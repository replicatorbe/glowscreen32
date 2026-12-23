"""Un écran physique, vu du serveur."""

from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from collections import deque
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from ipaddress import AddressValueError, IPv4Address
from typing import TYPE_CHECKING, Any

from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers.event import async_track_state_change_event, async_track_time_interval
from homeassistant.helpers.script import Script
from homeassistant.util import dt as dt_util

from . import model, render
from .const import DOMAIN, LONGPOLL_MAX, LONGPOLL_RECHECK, OTA_WINDOW, QUEUE_MAX, QUEUE_TTL, RESET_REASONS

if TYPE_CHECKING:
    from . import Runtime

_LOGGER = logging.getLogger(__name__)
DIAG_INTERVAL = 300


@dataclass
class Memory:
    """Ce qui doit survivre au rechargement de l'intégration (pas à un redémarrage)."""

    queue: deque[tuple[float, dict[str, Any]]] = field(default_factory=deque)
    seq: int = 0
    served: dict[int, list[int]] = field(default_factory=dict)
    diag: dict[str, Any] = field(default_factory=dict)
    noted: dict[str, float] = field(default_factory=dict)
    contact: float | None = None
    ota_until: float = 0


class Screen:
    """Mise en page, attente longue, appuis et commandes d'un écran."""

    def __init__(
        self, hass: HomeAssistant, runtime: Runtime, subentry_id: str, name: str, data: dict[str, Any], memory: Memory
    ) -> None:
        """Prépare l'écran sans rien écouter encore."""
        self.hass = hass
        self.runtime = runtime
        self.subentry_id = subentry_id
        self.name = name
        self.data = data
        self.memory = memory
        self.mac: str = data["mac"]
        self.hidden: set[str] = set()
        self.closed = False
        self.online = False
        self._listeners: set[Callable[[], None]] = set()
        self._press_listeners: set[Callable[[dict[str, Any]], None]] = set()
        self._changed = asyncio.Event()
        self._holding = 0
        self._stop: list[Callable[[], None]] = []

    # --- cycle de vie

    @callback
    def start(self) -> None:
        """Écoute les entités affichées ; leur changement libère le ping retenu."""
        watched = {button["entity"] for button in self.data["buttons"] if button.get("entity")}
        if self.data["info"]:
            watched.add(self.data["info"])
        if watched:
            self._stop.append(async_track_state_change_event(self.hass, watched, self._state_changed))
        self._stop.append(async_track_time_interval(self.hass, self._tick, timedelta(seconds=30)))
        self._tick()

    @callback
    def close(self) -> None:
        """Arrête l'écoute et libère le ping retenu."""
        self.closed = True
        while self._stop:
            self._stop.pop()()
        self.wake()

    @callback
    def _state_changed(self, _event: Event) -> None:
        self.wake()

    @callback
    def wake(self) -> None:
        """Fait relire l'état courant au ping retenu."""
        self._changed.set()
        self._changed = asyncio.Event()

    @callback
    def _tick(self, _now: datetime | None = None) -> None:
        # La carte a droit à 2 × poll quand son écran est atténué : compter sur
        # poll seul la déclarerait hors ligne chaque nuit.
        limit = 3 * 2 * self.data["poll"] + 60
        contact = self.memory.contact
        online = contact is not None and time.monotonic() - contact <= limit
        if online != self.online or self.memory.ota_until:
            self.online = online
            if self.memory.ota_until < time.monotonic():
                self.memory.ota_until = 0
            self.publish()

    # --- entités

    @callback
    def subscribe(self, listener: Callable[[], None]) -> Callable[[], None]:
        """Prévenu quand l'état de l'écran change."""
        self._listeners.add(listener)
        return lambda: self._listeners.discard(listener)

    @callback
    def subscribe_press(self, listener: Callable[[dict[str, Any]], None]) -> Callable[[], None]:
        """Prévenu à chaque appui."""
        self._press_listeners.add(listener)
        return lambda: self._press_listeners.discard(listener)

    @callback
    def publish(self) -> None:
        """Rafraîchit les entités de l'écran."""
        for listener in list(self._listeners):
            listener()

    @callback
    def note_contact(self, query: dict[str, str]) -> None:
        """Retient ce que la carte dit d'elle. Tout ce qui est mal formé est ignoré sans erreur."""
        now = time.monotonic()
        self.memory.contact = now
        changed = not self.online
        self.online = True

        def note(key: str, value: Any, moved: bool) -> None:
            nonlocal changed
            known = self.memory.diag.get(key)
            if value != known and (known is None or moved or now - self.memory.noted.get(key, 0) >= DIAG_INTERVAL):
                self.memory.diag[key] = value
                self.memory.noted[key] = now
                changed = True

        diag = self.memory.diag
        if (fw := re.sub(r"[^0-9A-Za-z._+-]", "", query.get("fw", ""))[:31]) and fw != diag.get("fw"):
            note("fw", fw, True)
            self.runtime.firmware_seen(self, fw)
        if re.fullmatch(r"-\d{1,3}|0", rssi := query.get("rssi", "")) and int(rssi) >= -120:
            note("rssi", int(rssi), abs(int(rssi) - diag.get("rssi", 0)) >= 5)
        if re.fullmatch(r"\d{1,10}", up := query.get("up", "")):
            boot = dt_util.utcnow().replace(microsecond=0) - timedelta(seconds=min(int(up), 4294967295))
            known = diag.get("boot")
            if known is None or abs((boot - known).total_seconds()) > 60:
                note("boot", boot, True)
        if (rst := query.get("rst", "").lower()) in RESET_REASONS:
            note("rst", rst, True)
        for key in ("heap", "blk"):
            if re.fullmatch(r"\d{1,6}", value := query.get(key, "")) and int(value) <= 400000:
                note(key, int(value), abs(int(value) - diag.get(key, 0)) > max(1024, diag.get(key, 0) / 10))
        if ip := query.get("ip"):
            with suppress(AddressValueError):
                note("ip", str(IPv4Address(ip)), True)
        ssid = query.get("ssid", "")
        if 0 < len(ssid) <= 32 and ssid.isprintable():
            note("ssid", ssid, True)
        if changed:
            self.publish()

    # --- mise en page

    def _rows(self, schema: int) -> tuple[list[int | None], list[dict[str, Any] | None]]:
        states: list[int | None] = []
        values: list[dict[str, Any] | None] = []
        for button in model.flatten(self.data, self.hidden, schema):
            view = button["mode"] == "view"
            states.append(None if view else render.entity_on(self.hass, button.get("entity")))
            if view:
                text, tone = render.entity_value(self.hass, button)
                values.append({"v": text, "t": tone})
            else:
                values.append(None)
        return states, values

    def _info(self) -> str | None:
        if not self.data["info"]:
            return None
        return render.entity_value(self.hass, {"entity": self.data["info"], "max_age": self.data["info_max_age"]})[0]

    def version(self) -> int:
        """Change avec la configuration ou les pages affichées, jamais avec un état."""
        labels = [render.button_label(self.hass, button) for button in self.data["buttons"]]
        return model.fingerprint([self.name, self.data, sorted(self.hidden), labels])

    def rev(self, schema: int) -> str:
        """Change avec tout ce que porte un ping, sauf l'heure."""
        self._expire()
        states, values = self._rows(schema)
        head = self.memory.queue[0][1]["seq"] if self.memory.queue else None
        parts = [self.version(), states, self._info(), head, values if schema >= 3 else None]
        return f"{model.fingerprint(parts):08x}"

    def _common(self, schema: int) -> dict[str, Any]:
        now = dt_util.now()
        return {
            "time": int(now.timestamp()),
            "tzoffset": int(now.utcoffset().total_seconds()),
            "info": self._info(),
            "features": {"wait": LONGPOLL_MAX, "cmd": True},
            "rev": self.rev(schema),
        }

    def layout(self, schema: int) -> dict[str, Any]:
        """La réponse « layout », et la trace de ce qui a été servi à chaque rang."""
        flat = model.flatten(self.data, self.hidden, schema)
        states, values = self._rows(schema)
        self.memory.served[schema] = [model.fingerprint(button) for button in flat]
        head = {
            "ok": True,
            "device": self.mac,
            "name": self.name,
            "version": self.version(),
            "poll": self.data["poll"],
        }
        rows: list[tuple[str, dict[str, Any]]] = []
        visible = [page["id"] for page in model.visible_pages(self.data, self.hidden)]
        for rank, button in enumerate(flat):
            item: dict[str, Any] = {
                "id": rank,
                "label": render.button_label(self.hass, button),
                "color": button["color"],
                "icon": button["icon"],
                "mode": button["mode"],
            }
            if schema >= 2:
                item["slot"] = button["slot"]
            if button["mode"] == "nav":
                item["page"] = visible.index(button["target"])
            else:
                item["state"] = states[rank]
            if button["mode"] == "view":
                item |= {"value": values[rank]["v"], "tone": values[rank]["t"]}
            rows.append((button["page"], item))
        if schema == 1:
            return head | {"buttons": [item for _, item in rows]}
        pages = []
        for rank, page in enumerate(model.visible_pages(self.data, self.hidden)):
            item = {"id": rank, "title": page["title"]}
            if rank:
                item["parent"] = model.served_parent(self.data, visible, page["id"])
            pages.append(item | {"buttons": [button for owner, button in rows if owner == page["id"]]})
        interface = {"swipe": self.data["swipe"], "clock": self.data["clock"]}
        if schema >= 3:
            interface["readonly"] = self.data["readonly"]
        return (
            head
            | {"schema": schema, "grid": {"cols": self.data["cols"], "rows": self.data["rows"]}, "ui": interface}
            | self._common(schema)
            | {"pages": pages, "states": states}
        )

    # --- ping

    async def ping(self, schema: int, rev: str, wait: int) -> dict[str, Any]:
        """La réponse « ping », retenue jusqu'à un changement si la carte le demande."""
        released = False
        if schema >= 2:
            self._holding += 1
            mine = self._holding
            self.wake()  # une nouvelle requête libère la précédente
            if wait > 0 and rev:
                deadline = time.monotonic() + min(wait, LONGPOLL_MAX)
                while not self.closed and mine == self._holding:
                    changed = self._changed
                    left = deadline - time.monotonic()
                    if left <= 0 or self.rev(schema) != rev:
                        break
                    try:
                        async with asyncio.timeout(min(left, LONGPOLL_RECHECK)):
                            await changed.wait()
                    except TimeoutError:
                        pass
            released = self.closed or mine != self._holding
        states, values = self._rows(schema)
        answer = {"ok": True, "version": self.version(), "states": states}
        if schema == 1:
            return answer | {"time": int(time.time())}
        # Livrée au plus une fois, et seulement à une carte qui sait la lire.
        command = self._dequeue() if rev and not released else None
        answer |= self._common(schema)
        if schema >= 3:
            answer["values"] = values
        if command:
            answer["cmd"] = command
        return answer

    # --- commandes à distance

    @callback
    def enqueue(self, verb: str, **args: Any) -> None:
        """Met une commande en file : 8 au plus, 10 minutes de vie."""
        command = model.remote_command(verb, **args)
        # Basé sur l'heure : croissant même après un redémarrage, sans rien stocker.
        self.memory.seq = max(self.memory.seq + 1, int(time.time()))
        self._expire()
        if len(self.memory.queue) >= QUEUE_MAX:
            _, dropped = self.memory.queue.popleft()
            _LOGGER.warning("%s : file pleine, commande « %s » abandonnée", self.name, dropped["do"])
        self.memory.queue.append((time.monotonic() + QUEUE_TTL, {"seq": self.memory.seq} | command))
        self.wake()

    def _expire(self) -> None:
        now = time.monotonic()
        self.memory.queue = deque(item for item in self.memory.queue if item[0] > now)

    def _dequeue(self) -> dict[str, Any] | None:
        self._expire()
        while self.memory.queue:
            _, command = self.memory.queue.popleft()
            if command["do"] != "page":
                return command
            visible = [page["id"] for page in model.visible_pages(self.data, self.hidden)]
            if command["page_id"] in visible:
                return {"seq": command["seq"], "do": "page", "page": visible.index(command["page_id"])}
            _LOGGER.info("%s : la page demandée est masquée, commande sans effet", self.name)
        return None

    # --- pages affichées

    async def async_set_hidden(self, hidden: set[str]) -> bool:
        """Masque ces pages. Refusé s'il n'en reste aucune."""
        pages = {page["id"] for page in self.data["pages"]}
        if pages <= hidden:
            return False
        if hidden != self.hidden:
            self.hidden = hidden & pages
            await self.runtime.async_save_hidden()
            self.wake()
            self.publish()
        return True

    # --- appui

    @callback
    def press(self, rank: int, schema: int) -> dict[str, Any] | None:
        """Joue le bouton de ce rang, ou rend None (« unknown_button »)."""
        flat = model.flatten(self.data, self.hidden, schema)
        if rank >= len(flat):
            return None
        button = flat[rank]
        served = self.memory.served.get(schema)
        if served is not None and (rank >= len(served) or served[rank] != model.fingerprint(button)):
            _LOGGER.warning("%s : le bouton %s a changé depuis l'affichage, appui refusé", self.name, rank)
            return None
        label = render.button_label(self.hass, button)
        entity_id = button.get("entity")
        before = render.entity_on(self.hass, entity_id)
        expected = before
        if button["mode"] == "toggle":
            state = self.hass.states.get(entity_id)
            if state is None or state.state == "unavailable":
                _LOGGER.warning("%s : « %s » : %s est injoignable, rien n'est joué", self.name, label, entity_id)
                return None
            expected = 0 if before == 1 else 1
            work = self._toggle(entity_id, bool(expected), button)
        elif button["mode"] == "action":
            work = self._run(button["action"], label)
        else:
            _LOGGER.warning("%s : appui reçu sur « %s », qui ne commande rien", self.name, label)
            return None
        # La carte n'attend que 2,5 s : on répond tout de suite, l'état réel suit par le ping.
        self.runtime.entry.async_create_task(self.hass, self._guard(work, label), f"{DOMAIN} {label}")
        page = next(page["title"] for page in self.data["pages"] if page["id"] == button["page"])
        for listener in list(self._press_listeners):
            listener({"label": label, "page": page, "entity_id": entity_id})
        return {"ok": True, "id": rank, "state": expected, "pending": expected is not None and expected != before}

    async def _guard(self, work: Any, label: str) -> None:
        try:
            await work
        except Exception:
            _LOGGER.exception("%s : l'action du bouton « %s » a échoué", self.name, label)
            self.wake()

    async def _run(self, sequence: list[dict[str, Any]], label: str) -> None:
        from homeassistant.helpers import config_validation as cv
        from homeassistant.helpers.script import async_validate_actions_config

        actions = await async_validate_actions_config(self.hass, cv.SCRIPT_SCHEMA(json.loads(json.dumps(sequence))))
        await Script(self.hass, actions, f"{self.name} {label}", DOMAIN).async_run()

    async def _toggle(self, entity_id: str, turn_on: bool, button: dict[str, Any]) -> None:
        if custom := button.get("on_action" if turn_on else "off_action"):
            await self._run(custom, button["label"])
            return
        domain = entity_id.split(".")[0]
        if domain in ("cover", "valve"):
            service = f"{'open' if turn_on else 'close'}_{domain}"
        else:
            domain = "homeassistant" if domain == "group" else domain
            service = "turn_on" if turn_on else "turn_off"
        await self.hass.services.async_call(domain, service, {"entity_id": entity_id}, blocking=True)

    # --- mise à jour du firmware

    @property
    def updating(self) -> bool:
        """Une mise à jour demandée depuis Home Assistant est en cours."""
        return self.memory.ota_until > time.monotonic()

    @callback
    def allow_update(self) -> None:
        """Ouvre la mise à jour pour cet écran seul, un quart d'heure."""
        self.memory.ota_until = time.monotonic() + OTA_WINDOW
        self.enqueue("ota")
        self.publish()
