"""Réglage depuis l'interface : la clé, le firmware, puis un écran par sous-entrée."""

from __future__ import annotations

import copy
import secrets
from pathlib import Path
from typing import Any

import voluptuous as vol
from homeassistant.components.file_upload import process_uploaded_file
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    ConfigSubentryFlow,
    OptionsFlow,
    SubentryFlowResult,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import selector as sel

from . import firmware, firmware_folder, render, shared_state
from .const import CONF_KEY, DOMAIN, ICONS, MODES, SUBENTRY_SCREEN, TOGGLE_DOMAINS
from .model import ModelError, normalize, normalize_mac, remote_command

NEW = "new"


def _choice(options: list[Any], key: str | None = None, **more: Any) -> sel.SelectSelector:
    config = sel.SelectSelectorConfig(options=options, mode=sel.SelectSelectorMode.DROPDOWN, **more)
    if key:
        config["translation_key"] = key
    return sel.SelectSelector(config)


def _number(low: int, high: int, unit: str | None = None) -> vol.All:
    config = sel.NumberSelectorConfig(min=low, max=high, step=1, mode=sel.NumberSelectorMode.BOX)
    if unit:
        config["unit_of_measurement"] = unit
    return vol.All(sel.NumberSelector(config), vol.Coerce(int))


def _key_schema(default: str) -> vol.Schema:
    return vol.Schema({vol.Required(CONF_KEY, default=default): str})


def _key_error(key: str) -> dict[str, str]:
    valid = 16 <= len(key) <= 99 and key.isascii() and key.isprintable() and " " not in key
    return {} if valid else {CONF_KEY: "bad_key"}


class GlowScreenConfigFlow(ConfigFlow, domain=DOMAIN):
    """Une seule entrée : elle porte la clé commune à tous les écrans."""

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Propose une clé déjà tirée au hasard."""
        errors: dict[str, str] = {}
        if user_input is not None and not (errors := _key_error(user_input[CONF_KEY])):
            return self.async_create_entry(title="GlowScreen32", data=user_input)
        default = user_input[CONF_KEY] if user_input else secrets.token_hex(12)
        return self.async_show_form(step_id="user", data_schema=_key_schema(default), errors=errors)

    async def async_step_reconfigure(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Relire ou changer la clé."""
        entry = self._get_reconfigure_entry()
        errors: dict[str, str] = {}
        if user_input is not None and not (errors := _key_error(user_input[CONF_KEY])):
            return self.async_update_reload_and_abort(entry, data=user_input)
        return self.async_show_form(step_id="reconfigure", data_schema=_key_schema(entry.data[CONF_KEY]), errors=errors)

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> FirmwareFlow:
        """Dépôt d'un firmware."""
        return FirmwareFlow()

    @classmethod
    @callback
    def async_get_supported_subentry_types(cls, config_entry: ConfigEntry) -> dict[str, type[ConfigSubentryFlow]]:
        """Les écrans."""
        return {SUBENTRY_SCREEN: ScreenFlow}


def _store_firmware(hass: HomeAssistant, file_id: str, folder: Path) -> str:
    with process_uploaded_file(hass, file_id) as path:
        return firmware.publish(path, folder).version


class FirmwareFlow(OptionsFlow):
    """Déposer ne suffit pas à installer : chaque écran garde son bouton « Installer »."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Reçoit et contrôle le binaire."""
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                version = await self.hass.async_add_executor_job(
                    _store_firmware, self.hass, user_input["file"], firmware_folder(self.hass)
                )
            except firmware.FirmwareError as err:
                errors["file"] = str(err)
            except OSError, ValueError:
                errors["file"] = "upload_failed"
            else:
                # Le même binaire redéposé ne change pas les options : on recharge soi-même.
                self.hass.config_entries.async_schedule_reload(self.config_entry.entry_id)
                return self.async_create_entry(data={"firmware": version})
        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema({vol.Required("file"): sel.FileSelector(sel.FileSelectorConfig(accept=".bin"))}),
            errors=errors,
            description_placeholders={"version": self.config_entry.options.get("firmware", "—")},
        )


class ScreenFlow(ConfigSubentryFlow):
    """Ajouter un écran, puis composer ses pages et ses boutons."""

    _draft: dict[str, Any]
    _title: str
    _index: int | None = None
    _button: dict[str, Any]

    # --- ajout

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        """Le nom et l'adresse MAC ; les écrans qui se sont présentés sont proposés."""
        errors: dict[str, str] = {}
        if user_input is not None:
            mac = normalize_mac(user_input["mac"])
            if not mac:
                errors["mac"] = "bad_mac"
            elif any(mac == other.data["mac"] for other in self._get_entry().subentries.values()):
                errors["mac"] = "already_declared"
            else:
                data = normalize({"mac": mac, "pages": [{"title": user_input["name"][:24]}]})
                return self.async_create_entry(title=user_input["name"], data=data, unique_id=mac)
        seen = [
            sel.SelectOptionDict(value=mac, label=f"{mac} ({address})")
            for mac, address in shared_state(self.hass).unknown.items()
        ]
        schema = vol.Schema({vol.Required("name"): str, vol.Required("mac"): _choice(seen, custom_value=True)})
        return self.async_show_form(
            step_id="user", data_schema=self.add_suggested_values_to_schema(schema, user_input), errors=errors
        )

    # --- modification : tout se fait sur un brouillon, enregistré à la fin

    async def async_step_reconfigure(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        """Prend un brouillon de l'écran."""
        subentry = self._get_reconfigure_subentry()
        self._draft = copy.deepcopy(dict(subentry.data))
        self._title = subentry.title
        return await self.async_step_menu()

    async def async_step_menu(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        """Le sommaire."""
        pages = " · ".join(page["title"] for page in self._draft["pages"])
        return self.async_show_menu(
            step_id="menu",
            menu_options=["buttons", "pages", "settings", "yaml", "wifi", "save"],
            description_placeholders={"pages": pages, "count": str(len(self._draft["buttons"]))},
        )

    async def async_step_save(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        """Enregistre : l'écran se redessine dans la seconde."""
        return self.async_update_and_abort(
            self._get_entry(), self._get_reconfigure_subentry(), title=self._title, data=normalize(self._draft)
        )

    def _apply(self, draft: dict[str, Any], errors: dict[str, str], places: dict[str, str]) -> bool:
        """Adopte le brouillon s'il est valable, sinon dit ce qui ne va pas."""
        try:
            self._draft = normalize(draft)
        except ModelError as err:
            errors["base"] = err.code
            places["where"] = err.where
            return False
        return True

    async def async_step_settings(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        """Les réglages généraux."""
        errors: dict[str, str] = {}
        places = {"where": ""}
        if user_input is not None:
            values = dict(user_input)
            title = values.pop("name")
            cols, rows = values.pop("grid").split("x")
            draft = self._draft | {"info": None} | values | {"cols": int(cols), "rows": int(rows)}
            if self._apply(draft, errors, places):
                self._title = title
                return await self.async_step_menu()
        schema = vol.Schema(
            {
                vol.Required("name"): str,
                vol.Required("grid"): _choice(["3x3", "3x2", "4x3", "4x2"]),
                vol.Required("swipe"): bool,
                vol.Required("clock"): bool,
                vol.Required("readonly"): bool,
                vol.Optional("info"): sel.EntitySelector(),
                vol.Required("info_max_age"): _number(0, 10080, "min"),
                vol.Required("poll"): _number(5, 3600, "s"),
            }
        )
        current = self._draft | {"name": self._title, "grid": f"{self._draft['cols']}x{self._draft['rows']}"}
        return self.async_show_form(
            step_id="settings",
            data_schema=self.add_suggested_values_to_schema(schema, user_input or current),
            errors=errors,
            description_placeholders=places,
        )

    # --- pages

    async def async_step_pages(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        """Choisir une page, ou en ajouter une."""
        if user_input is not None:
            self._index = None if user_input["item"] == NEW else int(user_input["item"])
            return await self.async_step_page()
        options = [
            sel.SelectOptionDict(value=str(index), label=page["title"])
            for index, page in enumerate(self._draft["pages"])
        ]
        return self._pick("pages", options)

    async def async_step_page(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        """Le titre et la place d'une page."""
        errors: dict[str, str] = {}
        places = {"where": ""}
        current = self._draft["pages"][self._index] if self._index is not None else {}
        if user_input is not None:
            draft = copy.deepcopy(self._draft)
            if user_input.get("delete") and current:
                draft["pages"].pop(self._index)
                draft["buttons"] = [
                    button
                    for button in draft["buttons"]
                    if button["page"] != current["id"] and button.get("target") != current["id"]
                ]
                for page in draft["pages"]:
                    if page["parent"] == current["id"]:
                        page["parent"] = None
            else:
                page = {"title": user_input["title"], "parent": user_input.get("parent")}
                if current:
                    draft["pages"][self._index] |= page
                else:
                    draft["pages"].append(page)
            if self._apply(draft, errors, places):
                return await self.async_step_menu()
        fields: dict[Any, Any] = {vol.Required("title"): str}
        if self._index != 0:
            others = [
                sel.SelectOptionDict(value=page["id"], label=page["title"])
                for page in self._draft["pages"]
                if page["id"] != current.get("id")
            ]
            fields[vol.Optional("parent")] = _choice(others)
        if current and len(self._draft["pages"]) > 1:
            fields[vol.Optional("delete", default=False)] = bool
        return self.async_show_form(
            step_id="page",
            data_schema=self.add_suggested_values_to_schema(vol.Schema(fields), user_input or current),
            errors=errors,
            description_placeholders=places,
        )

    # --- boutons

    def _describe(self, button: dict[str, Any]) -> str:
        """« État › 1 · Porte : Fermée (ok) » : la vraie valeur, pour repérer un sens inversé."""
        page = next(page["title"] for page in self._draft["pages"] if page["id"] == button["page"])
        text = f"{page} › {button['slot'] + 1} · {render.button_label(self.hass, button)}"
        if button["mode"] == "view":
            value, tone = render.entity_value(self.hass, button)
            text += f" : {value or '—'} ({tone})"
        return text

    def _pick(self, step: str, options: list[sel.SelectOptionDict]) -> SubentryFlowResult:
        options.append(sel.SelectOptionDict(value=NEW, label="➕"))
        return self.async_show_form(
            step_id=step, data_schema=vol.Schema({vol.Required("item", default=NEW): _choice(options)})
        )

    async def async_step_buttons(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        """Choisir un bouton, ou en ajouter un."""
        if user_input is not None:
            self._index = None if user_input["item"] == NEW else int(user_input["item"])
            return await self.async_step_button()
        return self._pick(
            "buttons",
            [
                sel.SelectOptionDict(value=str(index), label=self._describe(button))
                for index, button in enumerate(self._draft["buttons"])
            ],
        )

    async def async_step_button(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        """L'aspect et la place d'un bouton."""
        current = self._draft["buttons"][self._index] if self._index is not None else {}
        if user_input is not None:
            if user_input.get("delete") and current:
                self._draft["buttons"].pop(self._index)
                return await self.async_step_menu()
            slot = user_input.get("slot")
            self._button = {
                "label": user_input.get("label", ""),
                "color": user_input["color"],
                "icon": user_input["icon"],
                "mode": user_input["mode"],
                "page": user_input["page"],
                "slot": slot - 1 if slot else None,
            }
            return await getattr(self, f"async_step_{user_input['mode']}")()
        capacity = self._draft["cols"] * self._draft["rows"]
        pages = [sel.SelectOptionDict(value=page["id"], label=page["title"]) for page in self._draft["pages"]]
        fields: dict[Any, Any] = {
            vol.Required("mode"): _choice(list(MODES), "mode"),
            vol.Optional("label"): str,
            vol.Required("icon"): _choice(ICONS, "icon", sort=True),
            vol.Required("color"): sel.ColorRGBSelector(),
            vol.Required("page"): _choice(pages),
            vol.Optional("slot"): _number(1, capacity),
        }
        if current:
            fields[vol.Optional("delete", default=False)] = bool
        shown = {"mode": "toggle", "icon": "bulb", "color": "#2D7FF9", "page": self._draft["pages"][0]["id"]} | current
        shown["color"] = [int(shown["color"][at : at + 2], 16) for at in (1, 3, 5)]
        if current:
            shown["slot"] = current["slot"] + 1
        return self.async_show_form(
            step_id="button", data_schema=self.add_suggested_values_to_schema(vol.Schema(fields), shown)
        )

    async def _finish(self, step: str, fields: dict[Any, Any], user_input: dict[str, Any] | None) -> SubentryFlowResult:
        """Deuxième écran d'un bouton, propre à son rôle."""
        errors: dict[str, str] = {}
        places = {"where": ""}
        current = self._draft["buttons"][self._index] if self._index is not None else {}
        if user_input is not None:
            draft = copy.deepcopy(self._draft)
            button = self._button | user_input
            if self._index is None:
                draft["buttons"].append(button)
            else:
                draft["buttons"][self._index] = button
            if self._apply(draft, errors, places):
                return await self.async_step_menu()
        known = current if current.get("mode") == step else {}
        return self.async_show_form(
            step_id=step,
            data_schema=self.add_suggested_values_to_schema(vol.Schema(fields), user_input or known),
            errors=errors,
            description_placeholders=places,
        )

    async def async_step_toggle(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        """Interrupteur."""
        fields = {
            vol.Required("entity"): sel.EntitySelector(sel.EntitySelectorConfig(domain=TOGGLE_DOMAINS)),
            vol.Optional("on_action"): sel.ActionSelector(),
            vol.Optional("off_action"): sel.ActionSelector(),
        }
        return await self._finish("toggle", fields, user_input)

    async def async_step_action(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        """Actions libres."""
        fields = {vol.Required("action"): sel.ActionSelector(), vol.Optional("entity"): sel.EntitySelector()}
        return await self._finish("action", fields, user_input)

    async def async_step_nav(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        """Ouvrir une page."""
        pages = [sel.SelectOptionDict(value=page["id"], label=page["title"]) for page in self._draft["pages"]]
        return await self._finish("nav", {vol.Required("target"): _choice(pages)}, user_input)

    async def async_step_view(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        """Afficher une valeur."""
        lines = sel.TextSelector(sel.TextSelectorConfig(multiple=True))
        fields = {
            vol.Required("entity"): sel.EntitySelector(),
            vol.Optional("attribute"): str,
            vol.Optional("texts"): lines,
            vol.Optional("thresholds"): lines,
            vol.Optional("unit"): str,
            vol.Optional("decimals"): _number(0, 4),
            vol.Optional("max_age"): _number(0, 10080, "min"),
        }
        return await self._finish("view", fields, user_input)

    # --- le reste

    async def async_step_yaml(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        """Tout l'écran d'un coup : copier d'un écran à l'autre, réordonner."""
        errors: dict[str, str] = {}
        places = {"where": ""}
        shown = {key: value for key, value in self._draft.items() if key != "mac"}
        if user_input is not None:
            shown = user_input["layout"]
            raw = shown | {"mac": self._draft["mac"]} if isinstance(shown, dict) else shown
            if self._apply(raw, errors, places):
                return await self.async_step_menu()
        return self.async_show_form(
            step_id="yaml",
            data_schema=vol.Schema({vol.Required("layout", default=shown): sel.ObjectSelector()}),
            errors=errors,
            description_placeholders=places,
        )

    async def async_step_wifi(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        """Changer de réseau Wi-Fi. Ici seulement : une action laisserait le mot de passe dans les traces."""
        errors: dict[str, str] = {}
        if user_input is not None:
            password = user_input.get("password", "")
            try:
                remote_command("wifi", ssid=user_input["ssid"], password=password)
            except ModelError as err:
                errors["base"] = err.code
            else:
                screen = self._get_entry().runtime_data.screens[self._draft["mac"]]
                screen.enqueue("wifi", ssid=user_input["ssid"], password=password)
                return self.async_abort(reason="wifi_sent")
        secret = sel.TextSelector(sel.TextSelectorConfig(type=sel.TextSelectorType.PASSWORD))
        return self.async_show_form(
            step_id="wifi",
            data_schema=vol.Schema({vol.Required("ssid"): str, vol.Optional("password"): secret}),
            errors=errors,
        )
