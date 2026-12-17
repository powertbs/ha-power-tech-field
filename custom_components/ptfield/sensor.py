"""Sensors: status, current job and hours per employee, plus hub sensors for dashboards."""
from __future__ import annotations

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity, SensorStateClass
from homeassistant.const import UnitOfTime
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import STATUS_BREAK, STATUS_IN, STATUS_OUT
from .coordinator import FieldCoordinator
from .data import FieldConfigEntry, WeekHours
from .entity import FieldEmployeeEntity, add_employee_entities, hub_device
from .punch import PunchClock

OFF_THE_CLOCK = "Off the clock"


def _hhmm(hours: float) -> str:
    minutes = round(hours * 60)
    return f"{minutes // 60}h {minutes % 60:02d}m"


async def async_setup_entry(
    hass: HomeAssistant, entry: FieldConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    rt = entry.runtime_data
    async_add_entities(
        [
            ClockedInSensor(rt.coordinator, entry),
            KeypadDisplaySensor(rt.punch_clock, entry),
            KioskSensor(rt.punch_clock, entry),
            LastPunchSensor(rt.punch_clock, entry),
            TotalHoursSensor(rt.coordinator, entry, last_week=False),
            TotalHoursSensor(rt.coordinator, entry, last_week=True),
        ]
    )
    add_employee_entities(
        entry,
        async_add_entities,
        lambda c, eid: [
            StatusSensor(c, eid),
            CurrentJobSensor(c, eid),
            HoursTodaySensor(c, eid),
            HoursSensor(c, eid, last_week=False),
            HoursSensor(c, eid, last_week=True),
        ],
    )


class _Hours:
    _attr_device_class = SensorDeviceClass.DURATION
    _attr_native_unit_of_measurement = UnitOfTime.HOURS
    _attr_suggested_display_precision = 2
    _attr_state_class = SensorStateClass.MEASUREMENT


class StatusSensor(FieldEmployeeEntity, SensorEntity):
    """Working / On lunch / Off the clock."""

    _attr_translation_key = "status"
    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = [STATUS_IN, STATUS_BREAK, STATUS_OUT]

    def __init__(self, coordinator: FieldCoordinator, employee_id: str) -> None:
        super().__init__(coordinator, employee_id, "status")

    @property
    def native_value(self) -> str | None:
        return self.person.status if self.person else None

    @property
    def icon(self) -> str:
        status = self.native_value
        return {STATUS_IN: "mdi:account-hard-hat", STATUS_BREAK: "mdi:food"}.get(status, "mdi:account-off-outline")

    @property
    def extra_state_attributes(self) -> dict:
        return self.person_attributes()


class CurrentJobSensor(FieldEmployeeEntity, SensorEntity):
    """'#2486 Affordable Distributors', 'Travel', 'Office', 'Lunch' or 'Off the clock'."""

    _attr_translation_key = "current_job"
    _attr_icon = "mdi:briefcase-account"

    def __init__(self, coordinator: FieldCoordinator, employee_id: str) -> None:
        super().__init__(coordinator, employee_id, "current_job")

    @property
    def native_value(self) -> str:
        p = self.person
        if not p or not p.current:
            return OFF_THE_CLOCK
        return p.current.label[:255]

    @property
    def extra_state_attributes(self) -> dict:
        return self.person_attributes()


class HoursTodaySensor(_Hours, FieldEmployeeEntity, SensorEntity):
    _attr_translation_key = "hours_today"
    _attr_icon = "mdi:timer-outline"

    def __init__(self, coordinator: FieldCoordinator, employee_id: str) -> None:
        super().__init__(coordinator, employee_id, "hours_today")

    @property
    def native_value(self) -> float:
        return round(self.person.hours_today, 2) if self.person else 0.0

    @property
    def extra_state_attributes(self) -> dict:
        return {"formatted": _hhmm(self.native_value)}


class HoursSensor(_Hours, FieldEmployeeEntity, SensorEntity):
    """Hours worked this week / last week (from the time clock's own totals)."""

    def __init__(self, coordinator: FieldCoordinator, employee_id: str, last_week: bool) -> None:
        key = "hours_last_week" if last_week else "hours_this_week"
        super().__init__(coordinator, employee_id, key)
        self.last_week = last_week
        self._attr_translation_key = key
        self._attr_icon = "mdi:calendar-clock" if last_week else "mdi:clock-time-four-outline"

    @property
    def _week(self) -> WeekHours | None:
        data = self.coordinator.data
        return (data.last_week if self.last_week else data.this_week).get(self.employee_id)

    @property
    def native_value(self) -> float:
        return round(self._week.total, 2) if self._week else 0.0

    @property
    def extra_state_attributes(self) -> dict:
        w = self._week
        return {
            "formatted": _hhmm(w.total if w else 0),
            "week_start": w.week_start if w else None,
            "days": dict(w.days) if w else {},
        }


class TotalHoursSensor(_Hours, CoordinatorEntity[FieldCoordinator], SensorEntity):
    """Hours everyone worked together this week / last week."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: FieldCoordinator, entry: FieldConfigEntry, last_week: bool) -> None:
        super().__init__(coordinator)
        key = "hours_last_week" if last_week else "hours_this_week"
        self.last_week = last_week
        self._attr_translation_key = key
        self._attr_icon = "mdi:calendar-clock" if last_week else "mdi:clock-time-four-outline"
        self._attr_unique_id = f"{entry.entry_id}_{key}"
        self._attr_device_info = hub_device(entry)

    def _rows(self) -> list[tuple[str, WeekHours]]:
        data = self.coordinator.data
        weeks = data.last_week if self.last_week else data.this_week
        return sorted(((eid, w) for eid, w in weeks.items() if w.total > 0), key=lambda r: -r[1].total)

    @property
    def native_value(self) -> float:
        return round(sum(w.total for _, w in self._rows()), 2)

    @property
    def extra_state_attributes(self) -> dict:
        people = self.coordinator.data.people
        rows = self._rows()
        return {
            "formatted": _hhmm(sum(w.total for _, w in rows)),
            "week_start": rows[0][1].week_start if rows else None,
            "people": len(rows),
            "employees": [
                {
                    "employee_id": eid,
                    "name": people[eid].name if eid in people else None,
                    "hours": round(w.total, 2),
                    "formatted": _hhmm(w.total),
                }
                for eid, w in rows
            ],
        }


class ClockedInSensor(CoordinatorEntity[FieldCoordinator], SensorEntity):
    """How many people are on the clock, with the list as an attribute (for the Who's In card)."""

    _attr_has_entity_name = True
    _attr_translation_key = "clocked_in"
    _attr_icon = "mdi:account-group"
    _attr_native_unit_of_measurement = "employees"
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(self, coordinator: FieldCoordinator, entry: FieldConfigEntry) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry.entry_id}_clocked_in"
        self._attr_device_info = hub_device(entry)
        self._entry = entry

    @property
    def native_value(self) -> int:
        return len(self.coordinator.data.on_the_clock)

    @property
    def extra_state_attributes(self) -> dict:
        photos = self._entry.runtime_data.photos
        employees = []
        for p in self.coordinator.data.on_the_clock:
            cur = p.current
            employees.append(
                {
                    "employee_id": p.id,
                    "employee_ref": p.external_ref,
                    "name": p.name,
                    "first_name": p.first_name,
                    "company": p.company,
                    "picture": photos.url(p.id, p),
                    "gender": p.gender,
                    "status": p.status,
                    "kind": cur.kind if cur else None,
                    "job": cur.label if cur else None,
                    "ticket": cur.ticket_number if cur else None,
                    "customer": cur.customer if cur else None,
                    "site": cur.site if cur else None,
                    "since": cur.started.isoformat() if cur and cur.started else None,
                    "first_in": p.first_in.isoformat() if p.first_in else None,
                    "hours_today": round(p.hours_today, 2),
                    "latitude": p.gps.latitude if p.gps else None,
                    "longitude": p.gps.longitude if p.gps else None,
                }
            )
        employees.sort(key=lambda e: e["name"].lower())
        return {
            "employees": employees,
            "names": ", ".join(e["name"] for e in employees),
            "live": self.coordinator.live,
        }


class _PunchClockSensor(SensorEntity):
    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, punch_clock: PunchClock, entry: FieldConfigEntry, key: str) -> None:
        self.punch_clock = punch_clock
        self._attr_translation_key = key
        self._attr_unique_id = f"{entry.entry_id}_{key}"
        self._attr_device_info = hub_device(entry)

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(self.punch_clock.async_add_listener(self.async_write_ha_state))


class KeypadDisplaySensor(_PunchClockSensor):
    _attr_icon = "mdi:dialpad"

    def __init__(self, punch_clock: PunchClock, entry: FieldConfigEntry) -> None:
        super().__init__(punch_clock, entry, "keypad_display")

    @property
    def native_value(self) -> str:
        return self.punch_clock.display


class KioskSensor(_PunchClockSensor):
    """Drives the Time Clock card. State: idle | typing | checking | employee | working | result | error."""

    _attr_icon = "mdi:tablet-dashboard"

    def __init__(self, punch_clock: PunchClock, entry: FieldConfigEntry) -> None:
        super().__init__(punch_clock, entry, "kiosk")

    @property
    def native_value(self) -> str:
        return self.punch_clock.mode

    @property
    def entity_picture(self) -> str | None:
        session = self.punch_clock.session
        return session.get("picture") if session else None

    @property
    def extra_state_attributes(self) -> dict:
        s = self.punch_clock.session or {}
        return {
            "display": self.punch_clock.display,
            "employee_id": s.get("employee_id"),
            "employee_name": s.get("name"),
            "first_name": s.get("first_name"),
            "picture": s.get("picture"),
            "status": s.get("status"),
            "on_the_clock": s.get("on_the_clock"),
            "status_text": s.get("status_text"),
            "since": s.get("since"),
            "job": s.get("job"),
            "kind": s.get("kind"),
            "gender": s.get("gender"),
            "jobs": s.get("jobs"),
            "schedule": s.get("schedule"),
            "keypad_jobs": s.get("keypad_jobs"),
            "jobs_query": s.get("jobs_query"),
            "jobs_allowed": s.get("jobs_allowed"),
            "ticket": s.get("ticket"),
            "ticket_id": s.get("ticket_id"),
        }


class LastPunchSensor(_PunchClockSensor):
    _attr_icon = "mdi:clock-check"

    def __init__(self, punch_clock: PunchClock, entry: FieldConfigEntry) -> None:
        super().__init__(punch_clock, entry, "last_punch")

    @property
    def native_value(self) -> str | None:
        last = self.punch_clock.last_punch
        return last["message"][:255] if last else None

    @property
    def extra_state_attributes(self) -> dict:
        return dict(self.punch_clock.last_punch or {})
