"""Power Tech Field time clock integration for Home Assistant."""
from __future__ import annotations

from pathlib import Path

import voluptuous as vol

from homeassistant.components.frontend import add_extra_js_url
from homeassistant.components.http import StaticPathConfig
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, ServiceCall, ServiceResponse, SupportsResponse
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.typing import ConfigType

from .api import FieldApi
from .const import (
    ACTIONS,
    ACTION_IN,
    ACTION_LUNCH_END,
    ACTION_LUNCH_START,
    ACTION_OUT,
    ACTION_TOGGLE,
    CARDS_URL,
    CARDS_VERSION,
    CONF_API_KEY,
    CONF_URL,
    DOMAIN,
    KEYS,
    KINDS,
    MANUFACTURER,
    NAME,
    SERVICE_CLOCK_IN,
    SERVICE_CLOCK_OUT,
    SERVICE_END_LUNCH,
    SERVICE_KEYPAD,
    SERVICE_PUNCH,
    SERVICE_START_LUNCH,
    SERVICE_SWITCH,
    STATIC_URL,
)
from .coordinator import FieldCoordinator
from .data import FieldConfigEntry, FieldRuntime
from .photos import PhotoStore
from .punch import PunchClock, PunchError

PLATFORMS = [Platform.BINARY_SENSOR, Platform.BUTTON, Platform.SENSOR, Platform.DEVICE_TRACKER]
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

PUNCH_SCHEMA = vol.Schema(
    {
        vol.Required("pin"): vol.All(cv.string, vol.Match(r"^\d{4}$")),
        vol.Optional("action", default=ACTION_TOGGLE): vol.In(ACTIONS),
    }
)
KEYPAD_SCHEMA = vol.Schema(
    {
        vol.Required("key"): vol.In(KEYS),
        vol.Optional("ticket_id"): cv.string,
        vol.Optional("query"): vol.All(cv.string, vol.Length(max=80)),
    }
)
WHO = {vol.Optional("employee_id"): cv.string, vol.Optional("employee_ref"): cv.string}
WHO_SCHEMA = vol.All(vol.Schema(WHO), cv.has_at_least_one_key("employee_id", "employee_ref"))
JOB_SCHEMA = vol.All(
    vol.Schema(
        {**WHO, vol.Optional("kind"): vol.In(KINDS), vol.Optional("ticket_ref"): cv.string}
    ),
    cv.has_at_least_one_key("employee_id", "employee_ref"),
)


def _runtime(hass: HomeAssistant) -> FieldRuntime:
    for entry in hass.config_entries.async_entries(DOMAIN):
        if entry.state is ConfigEntryState.LOADED:
            return entry.runtime_data
    raise HomeAssistantError("Power Tech Field is not set up or not loaded")


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register services and the dashboard cards (once, independent of config entries)."""
    await hass.http.async_register_static_paths(
        [StaticPathConfig(STATIC_URL, str(Path(__file__).parent / "frontend"), cache_headers=False)]
    )
    add_extra_js_url(hass, f"{CARDS_URL}?v={CARDS_VERSION}")

    def _who(call: ServiceCall, pc: PunchClock) -> str:
        return pc.resolve(call.data.get("employee_id"), call.data.get("employee_ref"))

    def _handler(action: str | None):
        async def _run(call: ServiceCall) -> ServiceResponse:
            pc = _runtime(hass).punch_clock
            try:
                employee_id = _who(call, pc)
                kind = call.data.get("kind")
                ticket = call.data.get("ticket_ref")
                if action is None:  # switch: change what they're on
                    if not kind and not ticket:
                        raise PunchError("Give a kind or a ticket to switch to")
                    result = await pc.async_punch_user(
                        employee_id, ACTION_IN, kind or ("ticket" if ticket else None), ticket
                    )
                else:
                    if ticket and not kind:
                        kind = "ticket"
                    result = await pc.async_punch_user(employee_id, action, kind, ticket)
            except PunchError as err:
                raise ServiceValidationError(str(err)) from err
            return result if call.return_response else None

        return _run

    async def _punch(call: ServiceCall) -> ServiceResponse:
        try:
            result = await _runtime(hass).punch_clock.async_punch(call.data["pin"], call.data["action"])
        except PunchError as err:
            raise ServiceValidationError(str(err)) from err
        return result if call.return_response else None

    async def _keypad(call: ServiceCall) -> None:
        await _runtime(hass).punch_clock.async_press(
            call.data["key"], call.data.get("ticket_id"), call.data.get("query")
        )

    opt = SupportsResponse.OPTIONAL
    hass.services.async_register(DOMAIN, SERVICE_PUNCH, _punch, PUNCH_SCHEMA, opt)
    hass.services.async_register(DOMAIN, SERVICE_KEYPAD, _keypad, KEYPAD_SCHEMA)
    hass.services.async_register(DOMAIN, SERVICE_CLOCK_IN, _handler(ACTION_IN), JOB_SCHEMA, opt)
    hass.services.async_register(DOMAIN, SERVICE_SWITCH, _handler(None), JOB_SCHEMA, opt)
    hass.services.async_register(DOMAIN, SERVICE_CLOCK_OUT, _handler(ACTION_OUT), WHO_SCHEMA, opt)
    hass.services.async_register(DOMAIN, SERVICE_START_LUNCH, _handler(ACTION_LUNCH_START), WHO_SCHEMA, opt)
    hass.services.async_register(DOMAIN, SERVICE_END_LUNCH, _handler(ACTION_LUNCH_END), WHO_SCHEMA, opt)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: FieldConfigEntry) -> bool:
    api = FieldApi(async_get_clientsession(hass), entry.data[CONF_URL], entry.data[CONF_API_KEY])
    coordinator = FieldCoordinator(hass, entry, api)
    await coordinator.async_config_entry_first_refresh()

    photos = PhotoStore(hass, api)
    await photos.async_setup()
    await photos.async_sync(coordinator.data.people)

    async def _sync_photos() -> None:
        if coordinator.data and await photos.async_sync(coordinator.data.people):
            coordinator.async_update_listeners()

    entry.async_on_unload(
        coordinator.async_add_listener(lambda: hass.async_create_task(_sync_photos(), eager_start=False))
    )

    punch_clock = PunchClock(hass, entry, coordinator, photos)
    hub = dr.async_get(hass).async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={(DOMAIN, entry.entry_id)},
        name=NAME,
        manufacturer=MANUFACTURER,
        model="Time clock",
        configuration_url=api.url,
    )
    entry.runtime_data = FieldRuntime(
        api=api, coordinator=coordinator, punch_clock=punch_clock, photos=photos, hub_device_id=hub.id
    )
    entry.async_on_unload(punch_clock.async_shutdown)
    entry.async_on_unload(entry.add_update_listener(_async_options_updated))
    entry.async_create_background_task(hass, coordinator.async_listen(), f"{DOMAIN}_live_feed")

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def _async_options_updated(hass: HomeAssistant, entry: FieldConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: FieldConfigEntry) -> bool:
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
