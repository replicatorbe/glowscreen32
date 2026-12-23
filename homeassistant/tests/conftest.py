"""Un écran d'essai et de quoi parler comme lui."""

import pytest
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import MockConfigEntry

MAC = "246f28123456"
KEY = "cle-d-essai-0123456789"
LAYOUT = {
    "mac": MAC,
    "info": "sensor.dehors",
    "pages": [{"id": "a", "title": "Salon"}, {"id": "b", "title": "État"}, {"id": "c", "title": "Sous", "parent": "b"}],
    "buttons": [
        {"page": "a", "slot": 0, "label": "Lampe", "mode": "toggle", "entity": "light.salon"},
        {"page": "a", "slot": 1, "label": "Volet", "mode": "toggle", "entity": "cover.salon"},
        {"page": "a", "slot": 2, "label": "Scène", "mode": "action", "action": [{"action": "test.scene"}]},
        {"page": "a", "slot": 8, "label": "État", "mode": "nav", "target": "b"},
        {"page": "b", "slot": 0, "label": "Porte", "mode": "view", "entity": "binary_sensor.porte"},
        {"page": "c", "slot": 0, "label": "Prise", "mode": "toggle", "entity": "switch.prise"},
    ],
}


@pytest.fixture(autouse=True)
def _integration(enable_custom_integrations):
    """Rend l'intégration visible des tests."""


@pytest.fixture
async def entry(hass):
    """L'intégration en marche, avec un écran."""
    from custom_components.glowscreen32.model import normalize

    await hass.config.async_set_time_zone("Europe/Brussels")
    hass.config.language = "fr"
    hass.states.async_set("light.salon", "off")
    hass.states.async_set("cover.salon", "open")
    hass.states.async_set("switch.prise", "on")
    hass.states.async_set("binary_sensor.porte", "on", {"device_class": "door"})
    hass.states.async_set("sensor.dehors", "21.4", {"unit_of_measurement": "°C"})
    assert await async_setup_component(hass, "http", {})
    item = MockConfigEntry(
        domain="glowscreen32",
        data={"api_key": KEY},
        subentries_data=[{"data": normalize(LAYOUT), "subentry_type": "screen", "title": "Mur", "unique_id": MAC}],
    )
    item.add_to_hass(hass)
    assert await hass.config_entries.async_setup(item.entry_id)
    await hass.async_block_till_done()
    return item


@pytest.fixture
async def card(hass, entry, hass_client_no_auth):
    """Appelle l'API comme la carte : la clé en en-tête, le schéma annoncé."""
    client = await hass_client_no_auth()

    async def call(action, schema=3, key=KEY, status=200, **query):
        response = await client.get(
            "/api/glowscreen32",
            params={"action": action, "device": MAC, **query},
            headers={"X-GLOWSCREEN32-APIKEY": key, "X-GLOWSCREEN32-SCHEMA": str(schema)},
        )
        body = await response.json()
        assert response.status == status, body
        assert response.content_length
        return body

    call.client = client
    return call
