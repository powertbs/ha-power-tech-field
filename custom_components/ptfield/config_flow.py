"""Config + options flow: server address and API key, PINs, photos and settings."""
from __future__ import annotations

from collections.abc import Mapping
import logging
import re
from typing import Any
from urllib.parse import urlparse

import voluptuous as vol

from homeassistant.components.file_upload import process_uploaded_file
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigEntryState,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    BooleanSelector,
    FileSelector,
    FileSelectorConfig,
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .api import FieldApi, FieldAuthError, FieldError, normalize_url
from .const import (
    CONF_API_KEY,
    CONF_GENDERS,
    CONF_GPS_MAX_AGE,
    CONF_KEYPAD_KIND,
    CONF_PINS,
    CONF_SCAN_INTERVAL,
    CONF_URL,
    DEFAULT_GPS_MAX_AGE,
    DEFAULT_KEYPAD_KIND,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
    NAME,
    PIN_LENGTH,
)

_LOGGER = logging.getLogger(__name__)

PIN_RE = re.compile(rf"^\d{{{PIN_LENGTH}}}$")
KEY_SELECTOR = TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD))


async def _check(hass, url: str, key: str) -> tuple[list[dict] | None, dict[str, str]]:
    """Try the address and key. Returns (companies, errors)."""
    errors: dict[str, str] = {}
    if not key.strip().startswith("ptfk_"):
        return None, {"base": "invalid_key_format"}
    try:
        companies = await FieldApi(async_get_clientsession(hass), url, key).get_companies()
    except FieldAuthError:
        errors["base"] = "invalid_auth"
    except FieldError:
        errors["base"] = "cannot_connect"
    except Exception:  # noqa: BLE001
        _LOGGER.exception("Unexpected error checking the time clock")
        errors["base"] = "unknown"
    else:
        return companies, errors
    return None, errors


class FieldConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            url = normalize_url(user_input[CONF_URL])
            key = user_input[CONF_API_KEY].strip()
            companies, errors = await _check(self.hass, url, key)
            if companies is not None:
                host = urlparse(url).netloc
                await self.async_set_unique_id(host)
                self._abort_if_unique_id_configured()
                return self.async_create_entry(
                    title=f"{NAME} ({host})",
                    data={CONF_URL: url, CONF_API_KEY: key},
                    options={CONF_PINS: {}},
                )
        schema = vol.Schema(
            {
                vol.Required(CONF_URL, default=(user_input or {}).get(CONF_URL, "")): TextSelector(
                    TextSelectorConfig(type=TextSelectorType.URL)
                ),
                vol.Required(CONF_API_KEY): KEY_SELECTOR,
            }
        )
        return self.async_show_form(
            step_id="user",
            data_schema=schema,
            errors=errors,
            description_placeholders={"example_url": "https://field.powertbs.com"},
        )

    async def async_step_reauth(self, entry_data: Mapping[str, Any]) -> ConfigFlowResult:
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        entry = self._get_reauth_entry()
        if user_input is not None:
            key = user_input[CONF_API_KEY].strip()
            companies, errors = await _check(self.hass, entry.data[CONF_URL], key)
            if companies is not None:
                return self.async_update_reload_and_abort(entry, data_updates={CONF_API_KEY: key})
        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=vol.Schema({vol.Required(CONF_API_KEY): KEY_SELECTOR}),
            errors=errors,
            description_placeholders={"url": entry.data[CONF_URL]},
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return FieldOptionsFlow()


class FieldOptionsFlow(OptionsFlow):
    """Menu: connection, PINs, photos, placeholder pictures, general settings."""

    def _data(self):
        if self.config_entry.state is not ConfigEntryState.LOADED:
            return None
        return self.config_entry.runtime_data.coordinator.data

    def _people(self):
        return sorted(self._data().people.values(), key=lambda p: p.name.lower())

    @staticmethod
    def _label(p) -> str:
        return f"{p.name} ({p.company})"

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if self._data() is None:
            return self.async_show_menu(step_id="init", menu_options=["api"])
        return self.async_show_menu(
            step_id="init", menu_options=["api", "pins", "photos", "genders", "settings"]
        )

    async def async_step_api(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Change the server address or API key."""
        errors: dict[str, str] = {}
        data = self.config_entry.data
        if user_input is not None:
            url = normalize_url(user_input[CONF_URL])
            key = (user_input.get(CONF_API_KEY) or "").strip() or data[CONF_API_KEY]
            companies, errors = await _check(self.hass, url, key)
            if companies is not None:
                self.hass.config_entries.async_update_entry(
                    self.config_entry, data={**data, CONF_URL: url, CONF_API_KEY: key}
                )
                return self.async_create_entry(data=dict(self.config_entry.options))
        key = str(data.get(CONF_API_KEY, ""))
        schema = vol.Schema(
            {
                vol.Required(CONF_URL, default=data.get(CONF_URL, "")): TextSelector(
                    TextSelectorConfig(type=TextSelectorType.URL)
                ),
                vol.Optional(CONF_API_KEY): KEY_SELECTOR,
            }
        )
        return self.async_show_form(
            step_id="api",
            data_schema=schema,
            errors=errors,
            description_placeholders={"key_end": f"…{key[-4:]}" if key else "none"},
        )

    async def async_step_photos(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        data = self._data()
        photos = self.config_entry.runtime_data.photos
        errors: dict[str, str] = {}
        if user_input is not None:
            eid = str(user_input["employee"])
            person = data.people.get(eid)
            try:
                if user_input.get("remove"):
                    await photos.async_remove(eid, person)
                elif file_id := user_input.get("photo"):

                    def _save() -> None:
                        with process_uploaded_file(self.hass, file_id) as path:
                            photos.save_sync(eid, person, path)

                    await self.hass.async_add_executor_job(_save)
                else:
                    errors["base"] = "no_photo"
            except ValueError:
                errors["base"] = "bad_image"
            if not errors:
                await photos.async_scan(data.people)
                return self.async_create_entry(data=dict(self.config_entry.options))

        schema = vol.Schema(
            {
                vol.Required("employee"): SelectSelector(
                    SelectSelectorConfig(
                        options=[
                            SelectOptionDict(
                                value=p.id,
                                label=self._label(p) + (" ✓ has photo" if photos.url(p.id, None) else ""),
                            )
                            for p in self._people()
                        ],
                        mode=SelectSelectorMode.DROPDOWN,
                    )
                ),
                vol.Optional("photo"): FileSelector(FileSelectorConfig(accept="image/jpeg,image/png,image/webp")),
                vol.Optional("remove", default=False): BooleanSelector(),
            }
        )
        return self.async_show_form(step_id="photos", data_schema=schema, errors=errors)

    async def async_step_genders(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        current: dict[str, str] = dict(self.config_entry.options.get(CONF_GENDERS, {}))
        labels = {self._label(p): p.id for p in self._people()}
        if user_input is not None:
            genders = {
                eid: user_input[label]
                for label, eid in labels.items()
                if user_input.get(label) in ("male", "female")
            }
            return self.async_create_entry(data={**self.config_entry.options, CONF_GENDERS: genders})
        choices = [
            SelectOptionDict(value="unset", label="Not set"),
            SelectOptionDict(value="male", label="Male"),
            SelectOptionDict(value="female", label="Female"),
        ]
        schema = vol.Schema(
            {
                vol.Required(label, default=current.get(eid, "unset")): SelectSelector(
                    SelectSelectorConfig(options=choices, mode=SelectSelectorMode.DROPDOWN)
                )
                for label, eid in labels.items()
            }
        )
        return self.async_show_form(step_id="genders", data_schema=schema)

    async def async_step_settings(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        opts = self.config_entry.options
        if user_input is not None:
            return self.async_create_entry(
                data={
                    **opts,
                    CONF_KEYPAD_KIND: user_input[CONF_KEYPAD_KIND],
                    CONF_SCAN_INTERVAL: int(user_input[CONF_SCAN_INTERVAL]),
                    CONF_GPS_MAX_AGE: int(user_input[CONF_GPS_MAX_AGE]),
                }
            )
        schema = vol.Schema(
            {
                vol.Required(CONF_KEYPAD_KIND, default=opts.get(CONF_KEYPAD_KIND, DEFAULT_KEYPAD_KIND)): SelectSelector(
                    SelectSelectorConfig(
                        options=[
                            SelectOptionDict(value="office", label="Office"),
                            SelectOptionDict(value="shop", label="Shop"),
                        ],
                        mode=SelectSelectorMode.DROPDOWN,
                    )
                ),
                vol.Required(CONF_SCAN_INTERVAL, default=opts.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)): NumberSelector(
                    NumberSelectorConfig(min=15, max=900, step=5, unit_of_measurement="s", mode=NumberSelectorMode.BOX)
                ),
                vol.Required(CONF_GPS_MAX_AGE, default=opts.get(CONF_GPS_MAX_AGE, DEFAULT_GPS_MAX_AGE)): NumberSelector(
                    NumberSelectorConfig(min=5, max=1440, step=5, unit_of_measurement="min", mode=NumberSelectorMode.BOX)
                ),
            }
        )
        return self.async_show_form(step_id="settings", data_schema=schema)

    async def async_step_pins(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        current: dict[str, str] = dict(self.config_entry.options.get(CONF_PINS, {}))
        labels = {self._label(p): p.id for p in self._people()}
        errors: dict[str, str] = {}
        placeholders = {"names": ""}
        if user_input is not None:
            pins: dict[str, str] = {}
            bad, seen, dupes = [], {}, []
            for label, eid in labels.items():
                pin = str(user_input.get(label) or "").strip()
                if not pin:
                    continue
                if not PIN_RE.match(pin):
                    bad.append(label)
                    continue
                if pin in seen:
                    dupes.append(f"{seen[pin]} / {label}")
                seen.setdefault(pin, label)
                pins[eid] = pin
            if bad:
                errors["base"] = "pin_invalid"
                placeholders["names"] = ", ".join(bad)
            elif dupes:
                errors["base"] = "pin_duplicate"
                placeholders["names"] = ", ".join(dupes)
            else:
                return self.async_create_entry(data={**self.config_entry.options, CONF_PINS: pins})
            current = {labels[k]: str(v or "") for k, v in user_input.items() if k in labels}

        schema = vol.Schema(
            {
                vol.Optional(label, description={"suggested_value": current.get(eid, "")}): TextSelector(
                    TextSelectorConfig(type=TextSelectorType.TEXT)
                )
                for label, eid in labels.items()
            }
        )
        return self.async_show_form(
            step_id="pins", data_schema=schema, errors=errors, description_placeholders=placeholders
        )
