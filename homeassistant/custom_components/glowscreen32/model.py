"""La mise en page d'un écran : contrôle de la configuration et aplatissement servi à la carte.

Sans dépendance à Home Assistant, pour rester testable seul.
"""

from __future__ import annotations

import copy
import json
import re
import zlib
from typing import Any

from .const import (
    DEFAULT_COLOR,
    DEFAULT_POLL,
    ICON_ALIASES,
    ICONS,
    MAX_BUTTONS,
    MAX_LABEL,
    MAX_LEGACY_BUTTONS,
    MAX_PAGES,
    MAX_POLL,
    MIN_POLL,
    MODES,
    TONE_ALIASES,
    TONES,
)


class ModelError(ValueError):
    """Configuration refusée : un code traduisible et l'endroit fautif."""

    def __init__(self, code: str, where: str = "") -> None:
        """Retient le code et l'endroit."""
        super().__init__(f"{code}: {where}" if where else code)
        self.code = code
        self.where = where


def normalize_mac(value: str) -> str:
    """Rend « 246f28123456 », ou une chaîne vide si ce n'est pas une adresse MAC."""
    mac = re.sub(r"[\s:.-]", "", str(value)).lower()
    return mac if re.fullmatch(r"[0-9a-f]{12}", mac) else ""


def _text(value: Any, code: str) -> str:
    text = " ".join(re.sub(r"[\x00-\x1f\x7f]", " ", str(value if value is not None else "")).split())
    if len(text) > MAX_LABEL:
        raise ModelError(code, text)
    return text


def _number(value: Any, low: int, high: int, code: str) -> int:
    try:
        number = int(value)
    except TypeError, ValueError:
        raise ModelError(code, str(value)) from None
    if not low <= number <= high:
        raise ModelError(code, str(value))
    return number


def _color(value: Any) -> str:
    if isinstance(value, (list, tuple)) and len(value) == 3:
        value = "#" + "".join(f"{int(part) & 255:02X}" for part in value)
    text = str(value or DEFAULT_COLOR).upper()
    if not re.fullmatch(r"#[0-9A-F]{6}", text):
        raise ModelError("bad_color", text)
    return text


def _tone(value: str, where: str) -> str:
    tone = TONE_ALIASES.get(value.strip().lower(), value.strip().lower())
    if tone not in TONES:
        raise ModelError("bad_rule", where)
    return tone


def parse_texts(lines: list[str]) -> list[tuple[str, str, str | None]]:
    """« on = Ouverte = warn » → (valeur, libellé, ton). Libellé et ton facultatifs."""
    rules = []
    for line in lines:
        parts = [part.strip() for part in str(line).split("=")]
        if len(parts) not in (2, 3) or not parts[0]:
            raise ModelError("bad_rule", str(line))
        rules.append((parts[0].lower(), parts[1], _tone(parts[2], str(line)) if len(parts) == 3 else None))
    return rules


def parse_thresholds(lines: list[str]) -> list[tuple[float, str]]:
    """« 25 = warn » → (seuil, ton), triés par seuil croissant."""
    rules = []
    for line in lines:
        value, _, tone = str(line).partition("=")
        try:
            rules.append((float(value.strip().replace(",", ".")), _tone(tone, str(line))))
        except ValueError as err:
            if isinstance(err, ModelError):
                raise
            raise ModelError("bad_rule", str(line)) from None
    return sorted(rules, key=lambda rule: rule[0])


def _page_ref(pages: list[dict[str, Any]], value: Any, where: str) -> str:
    """Une page se désigne par son identifiant, son titre ou son rang."""
    for page in pages:
        if value == page["id"]:
            return page["id"]
    for page in pages:
        if str(value).strip().lower() == page["title"].lower():
            return page["id"]
    if isinstance(value, int) and not isinstance(value, bool) and 0 <= value < len(pages):
        return pages[value]["id"]
    raise ModelError("unknown_page", f"{where} → {value}")


def _pages(raw: Any) -> list[dict[str, Any]]:
    if not isinstance(raw, list) or not 1 <= len(raw) <= MAX_PAGES:
        raise ModelError("page_count")
    used = {str(page["id"]) for page in raw if isinstance(page, dict) and page.get("id")}
    pages: list[dict[str, Any]] = []
    for page in raw:
        if not isinstance(page, dict):
            raise ModelError("bad_format")
        page_id = str(page.get("id") or "")
        if not page_id:
            page_id = next(f"page{n}" for n in range(1, 99) if f"page{n}" not in used)
            used.add(page_id)
        if any(page_id == other["id"] for other in pages):
            raise ModelError("duplicate_page", page_id)
        title = _text(page.get("title"), "title_too_long")
        if not title:
            raise ModelError("missing_title")
        pages.append({"id": page_id, "title": title, "parent": page.get("parent")})
    for rank, page in enumerate(pages):
        if rank == 0:
            page["parent"] = None  # la première page est l'accueil
        else:
            parent = page["parent"]
            page["parent"] = pages[0]["id"] if parent is None else _page_ref(pages, parent, page["title"])
    parents = {page["id"]: page["parent"] for page in pages}
    for page in pages:
        seen, current = set(), page["id"]
        while current is not None:
            if current in seen:
                raise ModelError("page_loop", page["title"])
            seen.add(current)
            current = parents[current]
    return pages


def _button(raw: Any, pages: list[dict[str, Any]], capacity: int, taken: set[tuple[str, int]]) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise ModelError("bad_format")
    label = _text(raw.get("label"), "label_too_long")
    where = label or str(raw.get("entity") or "?")
    page = _page_ref(pages, raw.get("page", 0), where)
    if raw.get("slot") is None:
        slot = next((n for n in range(capacity) if (page, n) not in taken), None)
        if slot is None:
            raise ModelError("page_full", where)
    else:
        slot = _number(raw["slot"], 0, capacity - 1, "bad_slot")
    if (page, slot) in taken:
        raise ModelError("slot_taken", where)
    mode = raw.get("mode")
    if mode not in MODES:
        raise ModelError("bad_mode", where)
    icon = str(raw.get("icon") or "none").strip().lower()
    icon = ICON_ALIASES.get(icon, icon)
    if icon not in ICONS:
        raise ModelError("bad_icon", icon)
    button: dict[str, Any] = {
        "page": page,
        "slot": slot,
        "label": label,
        "color": _color(raw.get("color")),
        "icon": icon,
        "mode": mode,
    }
    if raw.get("entity"):
        button["entity"] = str(raw["entity"])
    if mode in ("toggle", "view") and "entity" not in button:
        raise ModelError("missing_entity", where)
    if mode == "nav":
        button.pop("entity", None)
        button["target"] = _page_ref(pages, raw.get("target"), where)
    for key in {"toggle": ("on_action", "off_action"), "action": ("action",)}.get(mode, ()):
        if raw.get(key):
            button[key] = raw[key] if isinstance(raw[key], list) else [raw[key]]
    if mode == "action" and "action" not in button:
        raise ModelError("missing_action", where)
    if mode == "view":
        if raw.get("attribute"):
            button["attribute"] = str(raw["attribute"])
        for key, parse in (("texts", parse_texts), ("thresholds", parse_thresholds)):
            if raw.get(key):
                button[key] = [str(line) for line in raw[key]]
                parse(button[key])
        if raw.get("decimals") is not None:
            button["decimals"] = _number(raw["decimals"], 0, 4, "bad_number")
        if raw.get("unit") is not None:
            button["unit"] = str(raw["unit"]).strip()
        if raw.get("max_age"):
            button["max_age"] = _number(raw["max_age"], 0, 100000, "bad_number")
    if not label and mode in ("nav", "action"):
        raise ModelError("missing_label", where)
    return button


def normalize(raw: Any) -> dict[str, Any]:
    """Contrôle et complète la configuration d'un écran, ou lève ModelError."""
    if not isinstance(raw, dict):
        raise ModelError("bad_format")
    raw = copy.deepcopy(dict(raw))
    mac = normalize_mac(raw.get("mac", ""))
    if not mac:
        raise ModelError("bad_mac")
    cols = _number(raw.get("cols", 3), 3, 4, "bad_number")
    rows = _number(raw.get("rows", 3), 2, 3, "bad_number")
    pages = _pages(raw.get("pages"))
    buttons: list[dict[str, Any]] = []
    raw_buttons = raw.get("buttons") or []
    if not isinstance(raw_buttons, list):
        raise ModelError("bad_format")
    if len(raw_buttons) > MAX_BUTTONS:
        raise ModelError("too_many_buttons")
    taken: set[tuple[str, int]] = set()
    for item in raw_buttons:
        button = _button(item, pages, cols * rows, taken)
        taken.add((button["page"], button["slot"]))
        buttons.append(button)
    rank = {page["id"]: index for index, page in enumerate(pages)}
    buttons.sort(key=lambda button: (rank[button["page"]], button["slot"]))
    return {
        "mac": mac,
        "poll": _number(raw.get("poll", DEFAULT_POLL), MIN_POLL, MAX_POLL, "bad_number"),
        "cols": cols,
        "rows": rows,
        "swipe": bool(raw.get("swipe", True)),
        "clock": bool(raw.get("clock", True)),
        "readonly": bool(raw.get("readonly", False)),
        "info": str(raw["info"]) if raw.get("info") else None,
        "info_max_age": _number(raw.get("info_max_age") or 0, 0, 100000, "bad_number"),
        "pages": pages,
        "buttons": buttons,
    }


def visible_pages(data: dict[str, Any], hidden: set[str]) -> list[dict[str, Any]]:
    """Les pages servies. Jamais aucune : un écran sans page ne sert à rien."""
    return [page for page in data["pages"] if page["id"] not in hidden] or data["pages"][:1]


def flatten(data: dict[str, Any], hidden: set[str], schema: int) -> list[dict[str, Any]]:
    """Les boutons servis dans ce schéma ; leur rang EST l'« id » connu de la carte."""
    visible = {page["id"] for page in visible_pages(data, hidden)}
    modes = {1: ("toggle", "action"), 2: ("toggle", "action", "nav")}.get(schema, MODES)
    kept = [
        button
        for button in data["buttons"]
        if button["page"] in visible
        and button["mode"] in modes
        and (button["mode"] != "nav" or button["target"] in visible)
    ]
    return kept[:MAX_LEGACY_BUTTONS] if schema == 1 else kept


def served_parent(data: dict[str, Any], visible: list[str], page_id: str) -> int:
    """Rang servi du plus proche ancêtre visible, à défaut l'accueil."""
    parents = {page["id"]: page["parent"] for page in data["pages"]}
    current = parents[page_id]
    while current is not None and current not in visible:
        current = parents[current]
    return visible.index(current) if current is not None else 0


def fingerprint(value: Any) -> int:
    """Empreinte stable, qui tient dans l'entier signé de 32 bits de la carte."""
    text = json.dumps(value, sort_keys=True, ensure_ascii=False, default=str)
    return zlib.crc32(text.encode()) & 0x7FFFFFFF


def remote_command(verb: str, **args: Any) -> dict[str, Any]:
    """Une commande à distance, ramenée dans les bornes du contrat."""

    def clamp(value: Any, low: int, high: int) -> int:
        return max(low, min(high, int(value)))

    command: dict[str, Any] = {"do": verb}
    if verb == "identify":
        command["duration"] = clamp(args.get("duration", 10), 1, 120)
    elif verb == "message":
        text = " ".join(re.sub(r"[\x00-\x1f\x7f]", " ", str(args["text"])).split())
        if not text:
            raise ModelError("empty_message")
        command |= {"text": text[:64], "duration": clamp(args.get("duration", 30), 1, 600)}
    elif verb == "page":
        command["page_id"] = args["page_id"]  # traduit en rang servi à la livraison
    elif verb == "wifi":
        if not args["ssid"].strip() or len(args["ssid"].encode()) > 32 or len(args["password"].encode()) > 64:
            raise ModelError("bad_wifi")
        command |= {"ssid": args["ssid"], "pass": args["password"]}
    elif verb not in ("reboot", "calibrate", "ota"):
        raise ModelError("bad_verb", verb)
    return command
