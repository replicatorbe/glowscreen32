"""Le contrat, vu de la carte."""

import asyncio
import hashlib

import pytest
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import async_mock_service

from .conftest import KEY, MAC


async def test_layout_schema_3(hass, card):
    body = await card("layout")
    assert [page["title"] for page in body["pages"]] == ["Salon", "État", "Sous"]
    assert "parent" not in body["pages"][0]
    assert body["pages"][2]["parent"] == 1
    assert [b["id"] for page in body["pages"] for b in page["buttons"]] == [0, 1, 2, 3, 4, 5]
    assert body["states"] == [0, 1, None, None, None, 1]
    assert body["pages"][0]["buttons"][3]["page"] == 1
    assert body["pages"][1]["buttons"][0] | {"value": "", "tone": "warn"} == body["pages"][1]["buttons"][0] | {
        "value": ""
    }
    assert body["info"] == "21,4 °C"
    assert body["features"] == {"wait": 25, "cmd": True}
    assert 0 <= body["version"] < 2**31
    assert body["ui"]["readonly"] is False


async def test_older_schemas(card):
    two = await card("layout", schema=2)
    assert [b["label"] for page in two["pages"] for b in page["buttons"]] == [
        "Lampe",
        "Volet",
        "Scène",
        "État",
        "Prise",
    ]
    assert "readonly" not in two["ui"]
    one = await card("layout", schema=1)
    assert [b["label"] for b in one["buttons"]] == ["Lampe", "Volet", "Scène", "Prise"]
    assert "rev" not in await card("ping", schema=1)


async def test_errors(hass, card):
    assert (await card("layout", key="fausse", status=401))["error"] == "bad_apikey"
    assert (await card("layout", key="é", status=401))["error"] == "bad_apikey"
    assert (await card("autre", status=400))["error"] == "bad_request"
    assert (await card("press", id="-1", status=400))["error"] == "bad_request"
    assert (await card("press", id="9", status=404))["error"] == "unknown_button"
    assert (await card("press", id="3", status=404))["error"] == "unknown_button"
    assert (await card("press", id="4", status=404))["error"] == "unknown_button"
    assert (await card("layout", device="aabbccddeeff", status=404))["error"] == "unknown_device"
    assert "aabbccddeeff" in hass.data["glowscreen32"].unknown


async def test_not_reachable_from_internet(hass, card, monkeypatch):
    monkeypatch.setattr("custom_components.glowscreen32.view.is_local", lambda address: False)
    assert (await card("layout", status=401))["error"] == "bad_apikey"


async def test_press_uses_the_rank_of_the_announced_schema(hass, card):
    on, off = async_mock_service(hass, "light", "turn_on"), async_mock_service(hass, "light", "turn_off")
    close, plug = async_mock_service(hass, "cover", "close_cover"), async_mock_service(hass, "switch", "turn_off")
    assert await card("press", id=0) == {"ok": True, "id": 0, "state": 1, "pending": True}
    assert (await card("press", id=1))["state"] == 0
    assert (await card("press", id=3, schema=1))["state"] == 0
    await hass.async_block_till_done()
    assert (len(on), len(off), len(close), len(plug)) == (1, 0, 1, 1)
    assert on[0].data == {"entity_id": "light.salon"}


async def test_press_runs_actions_and_fires_event(hass, card):
    calls = async_mock_service(hass, "test", "scene")
    assert (await card("press", id=2))["pending"] is False
    await hass.async_block_till_done()
    assert len(calls) == 1
    event = next(s for s in hass.states.async_all("event"))
    assert event.attributes["label"] == "Scène"
    assert event.attributes["page"] == "Salon"


async def test_press_on_unavailable_does_nothing(hass, card):
    calls = async_mock_service(hass, "light", "turn_on")
    hass.states.async_set("light.salon", "unavailable")
    await card("press", id=0, status=404)
    await hass.async_block_till_done()
    assert not calls


async def test_press_refused_when_button_changed_since_layout(hass, entry, card):
    calls = async_mock_service(hass, "cover", "close_cover")
    await card("layout")
    subentry = next(iter(entry.subentries.values()))
    data = dict(subentry.data) | {"buttons": subentry.data["buttons"][1:]}
    hass.config_entries.async_update_subentry(entry, subentry, data=data)
    await hass.async_block_till_done()
    await card("press", id=0, status=404)
    await card("layout")
    await card("press", id=0)
    await hass.async_block_till_done()
    assert len(calls) == 1


async def test_readonly_is_enforced_by_the_server(hass, entry, card):
    calls = async_mock_service(hass, "light", "turn_on")
    subentry = next(iter(entry.subentries.values()))
    hass.config_entries.async_update_subentry(entry, subentry, data=dict(subentry.data) | {"readonly": True})
    await hass.async_block_till_done()
    assert (await card("press", id=0, status=403))["error"] == "read_only"
    assert not calls


async def test_long_poll_returns_on_change(hass, card):
    rev = (await card("layout"))["rev"]
    held = asyncio.create_task(card("ping", rev=rev, wait=25))
    await asyncio.sleep(0.1)
    assert not held.done()
    hass.states.async_set("binary_sensor.porte", "off", {"device_class": "door"})
    body = await asyncio.wait_for(held, 2)
    assert body["rev"] != rev
    assert body["values"][4]["t"] == "ok"
    assert len(body["values"]) == len(body["states"]) == 6


async def test_long_poll_ignores_what_the_screen_does_not_show(hass, card):
    rev = (await card("layout"))["rev"]
    held = asyncio.create_task(card("ping", rev=rev, wait=1))
    await asyncio.sleep(0.1)
    hass.states.async_set("light.salon", "off", {"brightness": 3})
    await asyncio.sleep(0.2)
    assert not held.done()
    assert (await asyncio.wait_for(held, 3))["rev"] == rev


async def test_newer_ping_releases_the_older_without_giving_it_the_command(hass, entry, card):
    screen = entry.runtime_data.screens[MAC]
    rev = (await card("layout"))["rev"]
    first = asyncio.create_task(card("ping", rev=rev, wait=25))
    await asyncio.sleep(0.1)
    second = asyncio.create_task(card("ping", rev=rev, wait=25))
    assert "cmd" not in await asyncio.wait_for(first, 2)
    screen.enqueue("identify")
    assert (await asyncio.wait_for(second, 2))["cmd"]["do"] == "identify"


async def test_commands_are_delivered_once_and_only_with_rev(hass, entry, card):
    screen = entry.runtime_data.screens[MAC]
    screen.enqueue("reboot")
    screen.enqueue("page", page_id="b")
    assert "cmd" not in await card("ping")
    first = (await card("ping", rev="x"))["cmd"]
    second = (await card("ping", rev="x"))["cmd"]
    assert (first["do"], second["do"], second["page"]) == ("reboot", "page", 1)
    assert second["seq"] > first["seq"]
    assert "cmd" not in await card("ping", rev="x")


async def test_reload_and_stop_release_the_held_ping(hass, entry, card):
    rev = (await card("layout"))["rev"]
    held = asyncio.create_task(card("ping", rev=rev, wait=25))
    await asyncio.sleep(0.1)
    assert await hass.config_entries.async_unload(entry.entry_id)
    await asyncio.wait_for(held, 2)
    assert (await card("layout", status=503))["error"] == "unavailable"


async def test_hidden_pages(hass, entry, card):
    before = await card("layout")
    device = dr.async_get(hass).async_get_device_by_identifier(("glowscreen32", MAC), entry.entry_id)
    await hass.services.async_call(
        "glowscreen32", "show_only_page", {"device_id": device.id, "page": "sous"}, blocking=True
    )
    after = await card("layout")
    assert after["version"] != before["version"]
    assert [page["title"] for page in after["pages"]] == ["Sous"]
    assert "parent" not in after["pages"][0]
    assert await hass.config_entries.async_reload(entry.entry_id)
    assert len((await card("layout"))["pages"]) == 1
    switch = er.async_get(hass).async_get_entity_id("switch", "glowscreen32", f"{MAC}_page_c")
    with pytest.raises(Exception, match="page"):
        await hass.services.async_call("switch", "turn_off", {"entity_id": switch}, blocking=True)
    await hass.services.async_call("glowscreen32", "show_all_pages", {"device_id": device.id}, blocking=True)
    assert (await card("layout"))["version"] == before["version"]


async def test_nav_to_a_hidden_page_is_removed(entry, card):
    await entry.runtime_data.screens[MAC].async_set_hidden({"b"})
    body = await card("layout")
    assert [b["label"] for b in body["pages"][0]["buttons"]] == ["Lampe", "Volet", "Scène"]
    assert body["pages"][1]["parent"] == 0


async def test_diagnostics_are_never_fatal(hass, entry, card):
    await card("ping", rssi="abc", up="-1", rst="?", heap="9999999", ip="x", ssid="é" * 40, fw="<b>")
    await card("ping", rssi="-64", up="60", rst="panic", heap="142336", blk="86004", ip="192.0.2.4", ssid="Mon réseau")
    diag = entry.runtime_data.screens[MAC].memory.diag
    assert (diag["rssi"], diag["rst"], diag["ssid"]) == (-64, "panic", "Mon réseau")
    assert hass.states.get("binary_sensor.mur_en_ligne").state == "on"


def binary(version=b"9.9.9"):
    return b"\xe9" + b"x" * 5000 + b"X-GLOWSCREEN32-APIKEY\0GLOWSCREEN32-FW:" + version + b"\0fin"


async def test_firmware_only_after_install(hass, entry, card, tmp_path, monkeypatch):
    from custom_components.glowscreen32 import firmware

    source = tmp_path / "depot.bin"
    source.write_bytes(binary())
    runtime = entry.runtime_data
    runtime.firmware = firmware.publish(source, tmp_path / "place")
    no = {"ok": True, "update": False}
    assert await card("firmware", fw="2.4.0") == no
    await card("ping", fw="2.4.0")
    update = hass.states.async_all("update")[0]
    assert (update.state, update.attributes["latest_version"]) == ("on", "9.9.9")
    await hass.services.async_call("update", "install", {"entity_id": update.entity_id}, blocking=True)
    assert (await card("ping", rev="x"))["cmd"]["do"] == "ota"
    offer = await card("firmware", fw="2.4.0")
    assert offer["url"].startswith("/api/glowscreen32?action=fwfile&token=")
    response = await card.client.get(offer["url"])
    content = await response.read()
    assert hashlib.sha256(content).hexdigest() == offer["sha256"]
    assert response.content_length == offer["size"]
    await card("ping", fw="9.9.9")
    assert hass.states.async_all("update")[0].state == "off"
    assert (await card.client.get(offer["url"])).status == 404
    assert await card("firmware", fw="2.4.0") == no


def test_firmware_refuses_foreign_files(tmp_path):
    from custom_components.glowscreen32 import firmware

    for name, content in {"vide": b"", "autre": b"PK" + binary(), "sans": b"\xe9" + b"x" * 100}.items():
        (tmp_path / name).write_bytes(content)
        with pytest.raises(firmware.FirmwareError):
            firmware.read_firmware(tmp_path / name)
    assert firmware.is_newer("1.10.0", "1.9.0")
    assert not firmware.is_newer("1.9.0", "1.9.0")
    assert not firmware.is_newer("1.9.0", None)


async def test_key_never_in_diagnostics(hass, entry, card):
    from custom_components.glowscreen32.diagnostics import async_get_config_entry_diagnostics

    text = str(await async_get_config_entry_diagnostics(hass, entry))
    assert KEY not in text and MAC not in text
