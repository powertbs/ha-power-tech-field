"""Base entities."""
from __future__ import annotations

from collections.abc import Callable, Iterable

from homeassistant.core import callback
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity import Entity
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN, MANUFACTURER, NAME
from .coordinator import FieldCoordinator
from .data import FieldConfigEntry, Person


def hub_device(entry: FieldConfigEntry) -> DeviceInfo:
    return DeviceInfo(
        identifiers={(DOMAIN, entry.entry_id)},
        name=NAME,
        manufacturer=MANUFACTURER,
        model="Time clock",
        configuration_url=entry.runtime_data.api.url if hasattr(entry, "runtime_data") else None,
    )


# Home Assistant 2026.8+ links a child device by the parent's registry id; older versions
# by the parent's identifiers.
_HAS_VIA_ID = "via_device_id" in DeviceInfo.__annotations__


def _parent(entry) -> dict:
    hub_id = getattr(getattr(entry, "runtime_data", None), "hub_device_id", None)
    if _HAS_VIA_ID and hub_id:
        return {"via_device_id": hub_id}
    return {"via_device": (DOMAIN, entry.entry_id)}


class FieldEmployeeEntity(CoordinatorEntity[FieldCoordinator]):
    """An entity on one employee's device."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: FieldCoordinator, employee_id: str, key: str) -> None:
        super().__init__(coordinator)
        self.employee_id = employee_id
        entry_id = coordinator.config_entry.entry_id
        self._attr_unique_id = f"{entry_id}_{employee_id}_{key}"
        person = coordinator.data.people[employee_id]
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, f"{entry_id}_{employee_id}")},
            name=person.name,
            manufacturer=MANUFACTURER,
            model=f"Employee · {person.company_name}",
            **_parent(coordinator.config_entry),
        )

    @property
    def available(self) -> bool:
        return super().available and self.employee_id in self.coordinator.data.people

    @property
    def person(self) -> Person | None:
        return self.coordinator.data.people.get(self.employee_id)

    def person_attributes(self) -> dict:
        p = self.person
        cur = p.current if p else None
        return {
            "employee_id": self.employee_id,
            "employee_ref": p.external_ref if p else None,
            "company": p.company if p else None,
            "group": p.group if p else None,
            "status": p.status if p else None,
            "kind": cur.kind if cur else None,
            "job": cur.label if cur else None,
            "ticket": cur.ticket_number if cur else None,
            "customer": cur.customer if cur else None,
            "site": cur.site if cur else None,
            "since": cur.started.isoformat() if cur and cur.started else None,
            "first_in": p.first_in.isoformat() if p and p.first_in else None,
        }


def add_employee_entities(
    entry: FieldConfigEntry,
    async_add_entities: AddEntitiesCallback,
    factory: Callable[[FieldCoordinator, str], Iterable[Entity]],
) -> None:
    """Add entities for every employee, and for people added on the time clock later."""
    coordinator = entry.runtime_data.coordinator
    known: set[str] = set()

    @callback
    def _check() -> None:
        new = [eid for eid in coordinator.data.people if eid not in known]
        if new:
            known.update(new)
            async_add_entities([e for eid in new for e in factory(coordinator, eid)])

    _check()
    entry.async_on_unload(coordinator.async_add_listener(_check))
