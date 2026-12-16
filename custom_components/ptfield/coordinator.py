"""Keeps everyone's status, location and hours up to date.

Polls the time clock (who's working, weekly hours) and listens to its live feed,
so a punch from the phone, the website, Odoo or Home Assistant shows up within seconds.
"""
from __future__ import annotations

import asyncio
from datetime import date, datetime, timedelta
import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .api import FieldApi, FieldAuthError, FieldError
from .const import (
    COMPANIES_REFRESH,
    CONF_GPS_MAX_AGE,
    CONF_SCAN_INTERVAL,
    DEFAULT_GPS_MAX_AGE,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
    EVENT_TIME_ENTRY,
    HOURS_REFRESH,
)
from .data import Entry, FieldData, GeoPoint, Person, WeekHours, parse_time

_LOGGER = logging.getLogger(__name__)

LIVE_TYPES = ("time_entry.", "gps.point", "employee.updated", "week.")


def _week(raw: dict) -> dict[str, WeekHours]:
    out: dict[str, WeekHours] = {}
    for p in raw.get("people") or []:
        emp = p.get("employee") or {}
        if not emp.get("id"):
            continue
        totals = p.get("totals") or {}
        out[str(emp["id"])] = WeekHours(
            week_start=str(raw.get("weekStart") or ""),
            total=float(totals.get("worked") or 0),
            days={str(d.get("date")): float(d.get("worked") or 0) for d in p.get("days") or []},
        )
    return out


class FieldCoordinator(DataUpdateCoordinator[FieldData]):
    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, api: FieldApi) -> None:
        super().__init__(
            hass,
            _LOGGER,
            name=DOMAIN,
            config_entry=entry,
            update_interval=timedelta(
                seconds=entry.options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)
            ),
        )
        self.api = api
        self.companies: list[dict] = []
        self._companies_at: datetime | None = None
        self._hours: tuple[dict[str, WeekHours], dict[str, WeekHours]] = ({}, {})
        self._hours_at: datetime | None = None
        self._last_event: str | None = None
        self.live = False

    @property
    def gps_max_age(self) -> timedelta:
        return timedelta(minutes=self.config_entry.options.get(CONF_GPS_MAX_AGE, DEFAULT_GPS_MAX_AGE))

    def invalidate_hours(self) -> None:
        self._hours_at = None

    async def _async_update_data(self) -> FieldData:
        now = dt_util.utcnow()
        try:
            if not self.companies or self._companies_at is None or now - self._companies_at > COMPANIES_REFRESH:
                self.companies = await self.api.get_companies()
                self._companies_at = now
            people: dict[str, Person] = {}
            for company in self.companies:
                board = await self.api.get_board(str(company.get("id")))
                for raw in board.get("people") or []:
                    person = self._person(raw, company, now)
                    people[person.id] = person
        except FieldAuthError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except FieldError as err:
            raise UpdateFailed(str(err)) from err

        await self._refresh_hours(now)
        return FieldData(people=people, this_week=self._hours[0], last_week=self._hours[1])

    def _person(self, raw: dict, company: dict, now: datetime) -> Person:
        gps = None
        last = raw.get("lastGps") or None
        if last and last.get("lat") is not None and last.get("lng") is not None:
            stamp = parse_time(last.get("recorded_at"))
            if stamp and now - stamp <= self.gps_max_age:
                gps = GeoPoint(
                    latitude=float(last["lat"]),
                    longitude=float(last["lng"]),
                    accuracy=float(last.get("accuracy_m") or 0),
                    timestamp=stamp,
                )
        return Person(
            id=str(raw.get("id")),
            name=str(raw.get("name") or "").strip(),
            external_ref=raw.get("externalRef"),
            company=str(company.get("code") or company.get("id")),
            company_name=str(company.get("name") or company.get("code") or ""),
            group=raw.get("group"),
            status=str(raw.get("status") or "out"),
            current=Entry.from_api(raw.get("current")),
            gps=gps,
            first_in=parse_time(raw.get("firstInToday")),
            hours_today=float(raw.get("hoursToday") or 0),
            gender=raw.get("gender"),
            photo_version=int(raw["photoVersion"]) if raw.get("photoVersion") else None,
        )

    async def _refresh_hours(self, now: datetime) -> None:
        """This week's and last week's hours per person. Failures keep the old numbers."""
        if self._hours_at is not None and now - self._hours_at < HOURS_REFRESH:
            return
        this: dict[str, WeekHours] = {}
        last: dict[str, WeekHours] = {}
        try:
            for company in self.companies:
                cid = str(company.get("id"))
                current = await self.api.get_timesheets(cid)
                this.update(_week(current))
                start = date.fromisoformat(str(current.get("weekStart")))
                last.update(_week(await self.api.get_timesheets(cid, (start - timedelta(days=7)).isoformat())))
        except FieldAuthError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except (FieldError, ValueError) as err:
            _LOGGER.warning("Could not read weekly hours from the time clock: %s", err)
            return
        self._hours = (this, last)
        self._hours_at = now

    # ----- live feed ---------------------------------------------------

    async def async_listen(self) -> None:
        """Follow the live feed forever; reconnect with back-off. Runs as a background task."""
        delay = 5
        while True:
            try:
                async for event in self.api.stream(self._last_event):
                    delay = 5
                    self.live = True
                    if event.get("id"):
                        self._last_event = str(event["id"])
                    self._handle(event)
            except asyncio.CancelledError:
                raise
            except FieldAuthError:
                _LOGGER.warning("The time clock refused the live feed; using polling only")
                self.live = False
                return
            except Exception as err:  # noqa: BLE001
                _LOGGER.debug("Live feed dropped: %s", err)
            self.live = False
            await asyncio.sleep(delay)
            delay = min(delay * 2, 300)

    def _handle(self, event: dict) -> None:
        etype = str(event.get("type") or "")
        if not etype.startswith(LIVE_TYPES):
            return
        if etype.startswith(("time_entry.", "week.")):
            self.invalidate_hours()
        if etype.startswith("time_entry."):
            entry = event.get("data") or {}
            emp = entry.get("employee") or {}
            ticket = entry.get("ticket") or {}
            self.hass.bus.async_fire(
                EVENT_TIME_ENTRY,
                {
                    "type": etype.split(".", 1)[1],
                    "employee_id": emp.get("id"),
                    "employee_ref": emp.get("externalRef"),
                    "name": emp.get("name"),
                    "kind": entry.get("kind"),
                    "ticket": ticket.get("number"),
                    "customer": ticket.get("customer"),
                    "started_at": entry.get("startedAt"),
                    "ended_at": entry.get("endedAt"),
                    "source": entry.get("source"),
                },
            )
        self.hass.async_create_task(self.async_request_refresh())
