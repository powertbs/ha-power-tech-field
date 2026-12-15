"""Kiosk buttons for the employee screen. A button that doesn't apply is unavailable (grayed out)."""
from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import ACTION_IN, ACTION_LUNCH_END, ACTION_LUNCH_START, ACTION_OUT
from .data import FieldConfigEntry
from .entity import hub_device
from .punch import PunchClock

BUTTONS = {
    ACTION_IN: ("clock_in", "mdi:login"),
    ACTION_OUT: ("clock_out", "mdi:logout"),
    ACTION_LUNCH_START: ("start_lunch", "mdi:food"),
    ACTION_LUNCH_END: ("end_lunch", "mdi:food-off"),
}


async def async_setup_entry(
    hass: HomeAssistant, entry: FieldConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    pc = entry.runtime_data.punch_clock
    async_add_entities(KioskButton(pc, entry, action) for action in BUTTONS)


class KioskButton(ButtonEntity):
    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, punch_clock: PunchClock, entry: FieldConfigEntry, action: str) -> None:
        self.punch_clock = punch_clock
        self.action = action
        key, icon = BUTTONS[action]
        self._attr_translation_key = key
        self._attr_icon = icon
        self._attr_unique_id = f"{entry.entry_id}_kiosk_{key}"
        self._attr_device_info = hub_device(entry)

    @property
    def available(self) -> bool:
        return self.punch_clock.allowed(self.action)

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(self.punch_clock.async_add_listener(self.async_write_ha_state))

    async def async_press(self) -> None:
        await self.punch_clock.async_session_punch(self.action)
