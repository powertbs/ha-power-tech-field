"""Data models shared across the integration."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import TYPE_CHECKING, Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.util import dt as dt_util

from .const import STATUS_BREAK, STATUS_IN

if TYPE_CHECKING:
    from .api import FieldApi
    from .coordinator import FieldCoordinator
    from .photos import PhotoStore
    from .punch import PunchClock

KIND_LABELS = {"travel": "Travel", "office": "Office", "shop": "Shop", "break": "Lunch", "pto": "Time off"}


def parse_time(value: Any) -> datetime | None:
    return dt_util.parse_datetime(str(value)) if value else None


@dataclass
class Entry:
    """What someone is on right now (one line of their timesheet)."""

    id: str
    kind: str  # travel | ticket | office | shop | break
    started: datetime | None
    ticket: dict | None = None

    @classmethod
    def from_api(cls, raw: dict | None) -> Entry | None:
        if not raw:
            return None
        return cls(
            id=str(raw.get("id")),
            kind=str(raw.get("kind") or ""),
            started=parse_time(raw.get("startedAt")),
            ticket=raw.get("ticket") or None,
        )

    @property
    def ticket_number(self) -> str | None:
        return str(self.ticket.get("number")) if self.ticket and self.ticket.get("number") else None

    @property
    def customer(self) -> str | None:
        return self.ticket.get("customer") if self.ticket else None

    @property
    def site(self) -> str | None:
        return self.ticket.get("site") if self.ticket else None

    @property
    def label(self) -> str:
        """Short text: '#2486 Affordable Distributors', 'Travel', 'Office', 'Lunch'."""
        if self.kind == "ticket":
            num = f"#{self.ticket_number}" if self.ticket_number else "Job"
            who = self.customer or (self.ticket or {}).get("title")
            return f"{num} {who}".strip() if who else num
        return KIND_LABELS.get(self.kind, self.kind.title() or "On the clock")


@dataclass
class GeoPoint:
    latitude: float
    longitude: float
    accuracy: float
    timestamp: datetime


@dataclass
class Person:
    id: str
    name: str
    external_ref: str | None
    company: str  # company code
    company_name: str
    group: str | None
    status: str = "out"  # in | break | out
    current: Entry | None = None
    gps: GeoPoint | None = None
    first_in: datetime | None = None
    hours_today: float = 0.0
    gender: str | None = None  # male | female (People on the time clock), for the placeholder picture
    photo_version: int | None = None  # changes when the photo in People changes

    @property
    def first_name(self) -> str:
        return self.name.split(" ", 1)[0] if self.name else ""

    @property
    def on_the_clock(self) -> bool:
        return self.status in (STATUS_IN, STATUS_BREAK)


@dataclass
class WeekHours:
    week_start: str
    total: float
    days: dict[str, float]  # "YYYY-MM-DD" -> hours


@dataclass
class FieldData:
    people: dict[str, Person] = field(default_factory=dict)  # keyed by employee id
    this_week: dict[str, WeekHours] = field(default_factory=dict)
    last_week: dict[str, WeekHours] = field(default_factory=dict)

    @property
    def on_the_clock(self) -> list[Person]:
        return [p for p in self.people.values() if p.on_the_clock]


@dataclass
class FieldRuntime:
    api: FieldApi
    coordinator: FieldCoordinator
    punch_clock: PunchClock
    photos: PhotoStore
    hub_device_id: str | None = None


type FieldConfigEntry = ConfigEntry[FieldRuntime]
