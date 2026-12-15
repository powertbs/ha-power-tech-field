"""Where each employee's phone last was (from the time clock app), shown on the Map."""
from __future__ import annotations

from homeassistant.components.device_tracker import SourceType, TrackerEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .coordinator import FieldCoordinator
from .data import FieldConfigEntry, GeoPoint
from .entity import FieldEmployeeEntity, add_employee_entities


async def async_setup_entry(
    hass: HomeAssistant, entry: FieldConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    add_employee_entities(entry, async_add_entities, lambda c, eid: [EmployeeTracker(c, eid)])


class EmployeeTracker(FieldEmployeeEntity, TrackerEntity):
    _attr_translation_key = "location"
    _attr_icon = "mdi:map-marker-account"

    def __init__(self, coordinator: FieldCoordinator, employee_id: str) -> None:
        super().__init__(coordinator, employee_id, "location")

    @property
    def _point(self) -> GeoPoint | None:
        return self.person.gps if self.person else None

    @property
    def source_type(self) -> SourceType:
        return SourceType.GPS

    @property
    def latitude(self) -> float | None:
        return p.latitude if (p := self._point) else None

    @property
    def longitude(self) -> float | None:
        return p.longitude if (p := self._point) else None

    @property
    def location_accuracy(self) -> float:
        return p.accuracy if (p := self._point) else 0

    @property
    def extra_state_attributes(self) -> dict:
        p = self._point
        return {**self.person_attributes(), "gps_time": p.timestamp.isoformat() if p else None}
