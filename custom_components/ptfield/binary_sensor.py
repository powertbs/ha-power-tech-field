"""'On the clock' per employee (on while working or on lunch)."""
from __future__ import annotations

from homeassistant.components.binary_sensor import BinarySensorEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .coordinator import FieldCoordinator
from .data import FieldConfigEntry
from .entity import FieldEmployeeEntity, add_employee_entities


async def async_setup_entry(
    hass: HomeAssistant, entry: FieldConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    add_employee_entities(entry, async_add_entities, lambda c, eid: [OnTheClockSensor(c, eid)])


class OnTheClockSensor(FieldEmployeeEntity, BinarySensorEntity):
    _attr_translation_key = "on_the_clock"
    _attr_icon = "mdi:account-clock"

    def __init__(self, coordinator: FieldCoordinator, employee_id: str) -> None:
        super().__init__(coordinator, employee_id, "on_the_clock")

    @property
    def is_on(self) -> bool:
        return bool(self.person and self.person.on_the_clock)

    @property
    def entity_picture(self) -> str | None:
        return self.coordinator.config_entry.runtime_data.photos.url(self.employee_id, self.person)

    @property
    def extra_state_attributes(self) -> dict:
        return self.person_attributes()
