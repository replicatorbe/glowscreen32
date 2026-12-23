"""Ce que la carte affiche d'une entité : pastille, valeur mise en forme, sens."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from homeassistant.components.sensor import async_rounded_state
from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant, State
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.translation import async_translate_state
from homeassistant.util import dt as dt_util

from .const import MAX_LABEL, MAX_VALUE
from .model import parse_texts, parse_thresholds

_MISSING = (STATE_UNAVAILABLE, STATE_UNKNOWN, "")
_INACTIVE = {"off", "closed", "closing", "locked", "locking", "standby", "idle", "not_home", "disarmed", "0", "false"}
_COMMA = {"fr", "nl", "de", "es", "it", "pt", "da", "sv", "nb", "fi", "pl", "cs", "sk", "ru", "uk", "tr", "ro", "el"}
_DANGER = {"smoke", "gas", "carbon_monoxide", "safety", "tamper", "problem", "moisture"}
_OPENING = {"door", "window", "opening", "garage_door", "lock", "battery"}


def button_label(hass: HomeAssistant, button: dict[str, Any]) -> str:
    """Le libellé choisi, à défaut le nom de l'entité."""
    if button["label"]:
        return button["label"]
    state = hass.states.get(button.get("entity", ""))
    return (state.name if state else button.get("entity", ""))[:MAX_LABEL]


def entity_on(hass: HomeAssistant, entity_id: str | None) -> int | None:
    """1, 0, ou None si l'état n'est pas connu."""
    state = hass.states.get(entity_id) if entity_id else None
    if state is None or state.state in _MISSING:
        return None
    return 0 if state.state.lower() in _INACTIVE else 1


def _stale(state: State, minutes: int) -> bool:
    return minutes > 0 and dt_util.utcnow() - state.last_reported > timedelta(minutes=minutes)


def _float(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        number = float(value)
    except TypeError, ValueError:
        return None
    return number if number == number and abs(number) != float("inf") else None


def _number_text(hass: HomeAssistant, state: State, raw: Any, number: float, decimals: int | None) -> str:
    if decimals is not None:
        text = f"{number:z.{decimals}f}"
    elif raw is state.state and (rounded := async_rounded_state(hass, state.entity_id, state)) != raw:
        text = rounded
    else:
        text = f"{number:z.{1 if abs(number) >= 1 or number == 0 else 2}f}"
        text = text.rstrip("0").rstrip(".") if "." in text else text
    return text.replace(".", ",") if hass.config.language.split("-")[0] in _COMMA else text


def _default_tone(state: State) -> str:
    """Le sens évident d'un état ; sinon neutre. Une règle de la tuile l'emporte toujours."""
    device_class, value = state.attributes.get("device_class"), state.state
    if state.domain == "binary_sensor":
        if device_class in _DANGER:
            return "alert" if value == "on" else "ok"
        if device_class in _OPENING:
            return "warn" if value == "on" else "ok"
        if device_class == "connectivity":
            return "ok" if value == "on" else "alert"
    if state.domain == "lock":
        return {"locked": "ok", "jammed": "alert"}.get(value, "warn")
    if state.domain == "cover" and device_class in ("garage", "gate", "door"):
        return "ok" if value == "closed" else "warn"
    if state.domain == "alarm_control_panel":
        if value in ("triggered", "armed_away"):
            return "alert"
        return "neutral" if value == "disarmed" else "warn"
    return "neutral"


def _translated(hass: HomeAssistant, state: State) -> str:
    entry = er.async_get(hass).async_get(state.entity_id)
    return async_translate_state(
        hass,
        state.state,
        state.domain,
        entry.platform if entry else None,
        entry.translation_key if entry else None,
        state.attributes.get("device_class"),
    )


def entity_value(hass: HomeAssistant, spec: dict[str, Any]) -> tuple[str | None, str]:
    """La valeur (16 caractères au plus, None si inconnue ou périmée) et son sens."""
    state = hass.states.get(spec["entity"])
    if state is None or _stale(state, spec.get("max_age", 0)):
        return None, "neutral"
    raw = state.attributes.get(spec["attribute"]) if spec.get("attribute") else state.state
    tone = "neutral" if spec.get("attribute") else _default_tone(state)
    for value, label, rule_tone in parse_texts(spec.get("texts", [])):
        if str(raw).lower() == value:
            return (label or str(raw))[:MAX_VALUE], rule_tone or tone
    if raw is None or str(raw).strip() in _MISSING:
        return None, "neutral"
    if (number := _float(raw)) is not None:
        for threshold, step_tone in parse_thresholds(spec.get("thresholds", [])):
            if number >= threshold:
                tone = step_tone
        unit = spec.get("unit")
        if unit is None and not spec.get("attribute"):
            unit = state.attributes.get("unit_of_measurement")
        text = _number_text(hass, state, raw, number, spec.get("decimals"))
        return (f"{text} {unit}" if unit else text)[:MAX_VALUE], tone
    if state.attributes.get("device_class") == "timestamp" and (when := dt_util.parse_datetime(str(raw))):
        local = dt_util.as_local(when)
        return local.strftime("%H:%M" if local.date() == dt_util.now().date() else "%d/%m %H:%M"), tone
    text = str(raw) if spec.get("attribute") else _translated(hass, state)
    return " ".join(text.split())[:MAX_VALUE], tone
