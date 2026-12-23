"""Réglage depuis l'interface."""

import json
from pathlib import Path

import pytest
from homeassistant.config_entries import SOURCE_USER
from homeassistant.helpers import entity_registry as er

from custom_components.glowscreen32.model import ModelError, flatten, normalize, parse_texts, parse_thresholds

from .conftest import LAYOUT, MAC

ROOT = Path(__file__).parent.parent / "custom_components/glowscreen32"


async def test_setup_and_add_screen(hass):
    flow = await hass.config_entries.flow.async_init("glowscreen32", context={"source": SOURCE_USER})
    bad = await hass.config_entries.flow.async_configure(flow["flow_id"], {"api_key": "court"})
    assert bad["errors"] == {"api_key": "bad_key"}
    done = await hass.config_entries.flow.async_configure(flow["flow_id"], {"api_key": "a" * 24})
    await hass.async_block_till_done()
    entry = done["result"]
    subs = hass.config_entries.subentries
    add = await subs.async_init((entry.entry_id, "screen"), context={"source": SOURCE_USER})
    bad = await subs.async_configure(add["flow_id"], {"name": "Mur", "mac": "zz"})
    assert bad["errors"] == {"mac": "bad_mac"}
    await subs.async_configure(add["flow_id"], {"name": "Mur", "mac": "24:6F:28:12:34:56"})
    await hass.async_block_till_done()
    assert MAC in entry.runtime_data.screens
    again = await subs.async_init((entry.entry_id, "screen"), context={"source": SOURCE_USER})
    refused = await subs.async_configure(again["flow_id"], {"name": "Bis", "mac": MAC})
    assert refused["errors"] == {"mac": "already_declared"}


async def edit(hass, entry):
    subentry = next(iter(entry.subentries.values()))
    subs = hass.config_entries.subentries
    flow = await subs.async_init(
        (entry.entry_id, "screen"), context={"source": "reconfigure", "subentry_id": subentry.subentry_id}
    )

    async def go(data):
        return await subs.async_configure(flow["flow_id"], data)

    return go


async def test_edit_buttons_and_pages(hass, entry):
    go = await edit(hass, entry)
    listing = await go({"next_step_id": "buttons"})
    labels = [o["label"] for o in listing["data_schema"].schema["item"].config["options"]]
    assert any(label.startswith("État › 1 · Porte : ") and label.endswith("(warn)") for label in labels)
    await go({"item": "new"})
    form = await go({"mode": "view", "label": "Dehors", "icon": "thermo", "color": [1, 2, 3], "page": "b", "slot": 1})
    assert form["step_id"] == "view"
    taken = await go({"entity": "sensor.dehors"})
    assert taken["errors"] == {"base": "slot_taken"}
    assert (await go({"entity": "sensor.dehors", "texts": ["x"]}))["errors"]
    hass.config_entries.subentries.async_abort(taken["flow_id"])

    go = await edit(hass, entry)
    await go({"next_step_id": "buttons"})
    await go({"item": "new"})
    await go({"mode": "view", "label": "Dehors", "icon": "thermo", "color": [1, 2, 3], "page": "b"})
    menu = await go({"entity": "sensor.dehors", "thresholds": ["25 = attention"]})
    assert menu["step_id"] == "menu"
    await go({"next_step_id": "pages"})
    await go({"item": "2"})
    await go({"title": "Sous", "delete": True})
    done = await go({"next_step_id": "save"})
    assert done["reason"] == "reconfigure_successful"
    await hass.async_block_till_done()
    data = entry.runtime_data.screens[MAC].data
    assert [page["title"] for page in data["pages"]] == ["Salon", "État"]
    pages = {e.unique_id for e in er.async_get(hass).entities.values() if e.domain == "switch"}
    assert pages == {f"{MAC}_page_a", f"{MAC}_page_b"}
    added = next(b for b in data["buttons"] if b["label"] == "Dehors")
    assert (added["slot"], added["color"]) == (1, "#010203")


async def test_settings_yaml_and_wifi(hass, entry):
    go = await edit(hass, entry)
    await go({"next_step_id": "settings"})
    settings = {"name": "Entrée", "swipe": True, "clock": False, "readonly": False, "info_max_age": 60, "poll": 30}
    assert (await go(settings | {"grid": "3x2"}))["errors"] == {"base": "bad_slot"}
    assert (await go(settings | {"grid": "4x3"}))["step_id"] == "menu"
    await go({"next_step_id": "yaml"})
    assert (await go({"layout": {"pages": []}}))["errors"] == {"base": "page_count"}
    await go({"layout": {"pages": [{"title": "Une"}], "buttons": [{"mode": "toggle", "entity": "light.salon"}]}})
    await go({"next_step_id": "save"})
    await hass.async_block_till_done()
    screen = entry.runtime_data.screens[MAC]
    assert (screen.name, screen.data["info"], len(screen.data["buttons"])) == ("Entrée", None, 1)
    go = await edit(hass, entry)
    await go({"next_step_id": "wifi"})
    assert (await go({"ssid": "Réseau", "password": "secret-wifi"}))["reason"] == "wifi_sent"
    assert screen.memory.queue[0][1]["ssid"] == "Réseau"


@pytest.mark.parametrize(
    ("change", "code"),
    [
        ({"mac": "x"}, "bad_mac"),
        ({"pages": [{"title": "a"}] * 5}, "page_count"),
        ({"pages": [{"title": "é" * 25}]}, "title_too_long"),
        ({"pages": [{"id": "x", "title": "a"}, {"id": "y", "title": "b", "parent": "y"}]}, "page_loop"),
        ({"buttons": [{"mode": "toggle"}]}, "missing_entity"),
        ({"buttons": [{"mode": "nav", "label": "x", "target": "nulle part"}]}, "unknown_page"),
        ({"buttons": [{"mode": "toggle", "entity": "light.a", "icon": "licorne"}]}, "bad_icon"),
        ({"buttons": [{"mode": "toggle", "entity": "light.a"}] * 33}, "too_many_buttons"),
        ({"buttons": [{"mode": "toggle", "entity": "light.a"}] * 10}, "page_full"),
        ({"buttons": [{"mode": "toggle", "entity": "light.a", "slot": 9}]}, "bad_slot"),
    ],
)
def test_refused(change, code):
    with pytest.raises(ModelError) as err:
        normalize({"mac": MAC, "pages": [{"title": "Un"}]} | change)
    assert err.value.code == code


def test_normalize_is_stable():
    once = normalize(LAYOUT)
    assert normalize(once) == once
    assert len(flatten(once, set(), 3)) == 6


def test_rules():
    assert parse_texts(["ON = Ouverte = attention", "off = Fermée"]) == [
        ("on", "Ouverte", "warn"),
        ("off", "Fermée", None),
    ]
    assert parse_thresholds(["30 = alert", "25,5 = warn"]) == [(25.5, "warn"), (30.0, "alert")]


def test_translations_match():
    def keys(node, path=""):
        return {p for k, v in node.items() for p in keys(v, f"{path}.{k}")} if isinstance(node, dict) else {path}

    fr, en = (json.loads((ROOT / f"translations/{lang}.json").read_text()) for lang in ("fr", "en"))
    assert keys(fr) == keys(en)
