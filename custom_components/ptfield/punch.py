"""Kiosk logic for a shared office dashboard, plus clocking people from automations.

Flow:  PIN keypad  ->  employee screen (photo, name, status, Clock In / Lunch / Clock Out)
       ->  confirmation  ->  back to the keypad.
"""
from __future__ import annotations

import asyncio
from collections.abc import Callable
from datetime import datetime, timedelta
import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.helpers.event import async_call_later
from homeassistant.util import dt as dt_util

from .api import FieldError
from .const import (
    ACTION_IN,
    ACTION_LUNCH_END,
    ACTION_LUNCH_START,
    ACTION_OUT,
    ACTION_TOGGLE,
    CONF_KEYPAD_JOBS,
    CONF_KEYPAD_KIND,
    DEFAULT_KEYPAD_JOBS,
    DEFAULT_KEYPAD_KIND,
    ERROR_DISPLAY_SECONDS,
    EVENT_KIOSK_IDLE,
    EVENT_PUNCH,
    EVENT_PUNCH_FAILED,
    KEYPAD_IDLE_TEXT,
    KEYPAD_TIMEOUT,
    LOCKOUT_SECONDS,
    MAX_FAILED_ATTEMPTS,
    MODE_CHECKING,
    MODE_EMPLOYEE,
    MODE_ERROR,
    MODE_IDLE,
    MODE_JOB,
    MODE_JOBS,
    MODE_RESULT,
    MODE_TYPING,
    MODE_WORKING,
    PIN_LENGTH,
    POPUP_IDLE_CLOSE,
    RESULT_DISPLAY_SECONDS,
    SESSION_TIMEOUT,
    STATUS_BREAK,
    STATUS_IN,
    STATUS_OUT,
)
from .coordinator import FieldCoordinator
from .data import Entry
from .photos import PhotoStore

_LOGGER = logging.getLogger(__name__)

KIOSK_USER = "Home Assistant kiosk"


class PunchError(Exception):
    """A punch was refused; the message is safe to show on the dashboard."""


def _fmt_time(when: datetime | None) -> str:
    return dt_util.as_local(when).strftime("%I:%M %p").lstrip("0") if when else ""


def _job(t: dict, scheduled: bool = False) -> dict[str, Any]:
    """A ticket as the keypad shows it: number first, then title, customer and place."""
    site = t.get("site") or {}
    return {
        "id": t.get("id"),
        "number": t.get("number"),
        "title": t.get("title"),
        "customer": t.get("customer"),
        "site": site.get("name") if isinstance(site, dict) else site,
        "address": site.get("address") if isinstance(site, dict) else None,
        "stage": t.get("stage"),
        "scheduled": scheduled,
        "distance": t.get("distanceMi"),
    }


def _fmt_hours(hours: float) -> str:
    minutes = round(hours * 60)
    return f"{minutes // 60}h {minutes % 60:02d}m"


class PunchClock:
    """State machine behind the kiosk screen, plus the actual clock calls."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        coordinator: FieldCoordinator,
        photos: PhotoStore,
    ) -> None:
        self.hass = hass
        self.entry = entry
        self.coordinator = coordinator
        self.photos = photos
        self.mode: str = MODE_IDLE
        self.display: str = KEYPAD_IDLE_TEXT
        self.session: dict[str, Any] | None = None  # the employee on screen
        self.last_punch: dict[str, Any] | None = None
        self._buffer = ""
        self._lock = asyncio.Lock()
        self._listeners: list[Callable[[], None]] = []
        self._screen_unsub: CALLBACK_TYPE | None = None
        self._buffer_unsub: CALLBACK_TYPE | None = None
        self._idle_unsub: CALLBACK_TYPE | None = None
        self._popup_idle_close = False
        self._failed_attempts = 0
        self._locked_until: datetime | None = None

    # ----- listeners (sensors / buttons) -------------------------------

    @callback
    def async_add_listener(self, update: Callable[[], None]) -> Callable[[], None]:
        self._listeners.append(update)

        def _remove() -> None:
            if update in self._listeners:
                self._listeners.remove(update)

        return _remove

    @callback
    def _notify(self) -> None:
        for update in list(self._listeners):
            update()

    @callback
    def async_shutdown(self) -> None:
        self._cancel_screen_timer()
        self._cancel_idle_close()
        self._clear_buffer()
        self._listeners.clear()

    # ----- pop-up auto-close -------------------------------------------

    @callback
    def _cancel_idle_close(self) -> None:
        if self._idle_unsub:
            self._idle_unsub()
            self._idle_unsub = None

    @callback
    def _arm_idle_close(self) -> None:
        self._cancel_idle_close()

        @callback
        def _fire(_now) -> None:
            self._idle_unsub = None
            if not self._popup_idle_close or self.mode not in (MODE_IDLE, MODE_TYPING, MODE_ERROR):
                return
            self._popup_idle_close = False
            self._go_idle()
            self.hass.bus.async_fire(EVENT_KIOSK_IDLE)
            if self.hass.services.has_service("browser_mod", "close_popup"):
                self.hass.async_create_task(
                    self.hass.services.async_call("browser_mod", "close_popup", {})
                )

        self._idle_unsub = async_call_later(self.hass, POPUP_IDLE_CLOSE, _fire)

    # ----- screen state ------------------------------------------------

    @callback
    def _cancel_screen_timer(self) -> None:
        if self._screen_unsub:
            self._screen_unsub()
            self._screen_unsub = None

    @callback
    def _set_screen(self, mode: str, text: str, reset_after: float | None = None) -> None:
        self._cancel_screen_timer()
        self.mode = mode
        self.display = text
        if reset_after:

            @callback
            def _reset(_now) -> None:
                self._screen_unsub = None
                self._go_idle()

            self._screen_unsub = async_call_later(self.hass, reset_after, _reset)
        self._notify()

    @callback
    def _go_idle(self) -> None:
        self._clear_buffer()
        self.session = None
        self._set_screen(MODE_IDLE, KEYPAD_IDLE_TEXT)

    @callback
    def _clear_buffer(self) -> None:
        self._buffer = ""
        if self._buffer_unsub:
            self._buffer_unsub()
            self._buffer_unsub = None

    # ----- helpers -----------------------------------------------------

    def _name(self, employee_id: str) -> str:
        data = self.coordinator.data
        person = data.people.get(employee_id) if data else None
        return person.name if person else "Employee"

    def resolve(self, employee_id: str | None = None, employee_ref: str | None = None) -> str:
        """Our employee id from either id or the other system's id (e.g. Odoo's)."""
        data = self.coordinator.data
        if employee_id:
            return str(employee_id)
        if employee_ref and data:
            for person in data.people.values():
                if person.external_ref and str(person.external_ref) == str(employee_ref):
                    return person.id
        raise PunchError("Employee not found on the time clock")

    def _locked_seconds(self) -> int:
        if self._locked_until is None:
            return 0
        remaining = (self._locked_until - dt_util.utcnow()).total_seconds()
        if remaining <= 0:
            self._locked_until = None
            return 0
        return int(remaining) + 1

    async def _check_pin(self, pin: str) -> dict[str, Any]:
        """Ask the time clock whose PIN this is (PINs are set in People, or by each person)."""
        if locked := self._locked_seconds():
            raise PunchError(f"Too many wrong PINs — try again in {locked}s")
        try:
            found = await self.coordinator.api.check_pin(str(pin).strip())
        except FieldError as err:
            if err.code == "pin_not_found":
                self._failed_attempts += 1
                if self._failed_attempts >= MAX_FAILED_ATTEMPTS:
                    self._failed_attempts = 0
                    self._locked_until = dt_util.utcnow() + timedelta(seconds=LOCKOUT_SECONDS)
                self.hass.bus.async_fire(EVENT_PUNCH_FAILED, {"reason": "invalid_pin"})
                raise PunchError("PIN not recognized") from err
            if err.code == "locked":
                raise PunchError(str(err)) from err
            raise PunchError(f"Can't reach the time clock ({err})") from err
        self._failed_attempts = 0
        return found

    @staticmethod
    def _status_text(status: str, current: Entry | None) -> str:
        since = f" · since {_fmt_time(current.started)}" if current and current.started else ""
        if status == STATUS_BREAK:
            return f"You are on LUNCH{since}"
        if status == STATUS_IN:
            job = f" · {current.label}" if current else ""
            return f"You are clocked IN{since}{job}"
        return "You are clocked OUT now"

    async def _status(self, employee_id: str) -> tuple[str, Entry | None]:
        try:
            raw = await self.coordinator.api.get_status(employee_id)
        except FieldError as err:
            raise PunchError(f"Can't reach the time clock ({err})") from err
        return str(raw.get("status") or STATUS_OUT), Entry.from_api(raw.get("current"))

    # ----- keypad ------------------------------------------------------

    async def async_press(self, key: str, ticket_id: str | None = None, query: str | None = None) -> None:
        """Handle one button press from the kiosk dashboard."""
        if key in ("jobs", "job_open", "job_back", "job_clock", "job_search"):
            if self.keypad_jobs:
                await self._job_key(key, ticket_id, query)
            return
        if key in ("clock_in", "clock_out", "lunch_start", "lunch_end"):
            action = {
                "clock_in": ACTION_IN,
                "clock_out": ACTION_OUT,
                "lunch_start": ACTION_LUNCH_START,
                "lunch_end": ACTION_LUNCH_END,
            }[key]
            await self.async_session_punch(action)
            return
        if key == "cancel":
            self._cancel_idle_close()
            self._go_idle()
            return
        if key in ("open", "wake"):
            # open = a browser_mod pop-up opened (the integration closes it when idle)
            # wake = the built-in Time Clock card opened (the card closes itself)
            self._popup_idle_close = key == "open"
            if self._popup_idle_close:
                self._arm_idle_close()
            else:
                self._cancel_idle_close()
            if self.mode not in (MODE_WORKING, MODE_CHECKING, MODE_EMPLOYEE, MODE_JOBS, MODE_JOB):
                self._go_idle()
            return
        if self._popup_idle_close:
            self._arm_idle_close()
        if key == "clear":
            self._go_idle()
            return
        if self.mode in (MODE_WORKING, MODE_CHECKING):
            return

        if locked := self._locked_seconds():
            self._clear_buffer()
            self._set_screen(MODE_ERROR, f"Locked — try again in {locked}s", ERROR_DISPLAY_SECONDS)
            return

        if key == "back":
            if self.mode == MODE_TYPING:
                self._buffer = self._buffer[:-1]
                if self._buffer:
                    self._set_screen(MODE_TYPING, "●" * len(self._buffer))
                else:
                    self._go_idle()
            return

        if key == "enter":
            if len(self._buffer) == PIN_LENGTH:
                await self._identify()
            else:
                self._clear_buffer()
                self._set_screen(MODE_ERROR, f"Enter your {PIN_LENGTH}-digit PIN", ERROR_DISPLAY_SECONDS)
            return

        if not (len(key) == 1 and key.isdigit()):
            return

        if self.mode != MODE_TYPING:
            self._clear_buffer()
            self.session = None
        if len(self._buffer) >= PIN_LENGTH:
            return
        self._buffer += key

        if self._buffer_unsub:
            self._buffer_unsub()

        @callback
        def _timeout(_now) -> None:
            self._buffer_unsub = None
            if self.mode == MODE_TYPING:
                self._go_idle()

        self._buffer_unsub = async_call_later(self.hass, KEYPAD_TIMEOUT, _timeout)

        if len(self._buffer) == PIN_LENGTH:
            await self._identify()
        else:
            self._set_screen(MODE_TYPING, "●" * len(self._buffer))

    def _session(self, employee_id: str, status: str, current: Entry | None, who: dict | None = None) -> dict[str, Any]:
        data = self.coordinator.data
        person = data.people.get(employee_id) if data else None
        name = (who or {}).get("name") or self._name(employee_id)
        return {
            "employee_id": employee_id,
            "name": name,
            "first_name": (who or {}).get("firstName") or (person.first_name if person else name),
            "gender": (who or {}).get("gender") or (person.gender if person else None),
            "picture": self.photos.url(employee_id, person),
            "jobs": None,
            "schedule": None,
            "keypad_jobs": self.keypad_jobs,
            "jobs_query": "",
            "jobs_allowed": None,
            "ticket": None,
            "status": status,
            "on_the_clock": status in (STATUS_IN, STATUS_BREAK),
            "since": current.started.isoformat() if current and current.started else None,
            "job": current.label if current else None,
            "kind": current.kind if current else None,
            "hours_today": person.hours_today if person else None,
                "status_text": self._status_text(status, current),
            "ticket_id": (current.ticket or {}).get("id") if current else None,
        }

    async def _identify(self) -> None:
        pin = self._buffer
        self._clear_buffer()
        self._set_screen(MODE_CHECKING, "Checking…")
        try:
            found = await self._check_pin(pin)
        except PunchError as err:
            self._set_screen(MODE_ERROR, f"✖ {err}", ERROR_DISPLAY_SECONDS)
            return
        who = found.get("employee") or {}
        employee_id = str(who.get("id"))
        status = str(found.get("status") or STATUS_OUT)
        current = Entry.from_api(found.get("current"))
        self.session = self._session(employee_id, status, current, who)
        self._cancel_idle_close()
        self._set_screen(MODE_EMPLOYEE, f"Hi {self.session['first_name']}!", SESSION_TIMEOUT)
        await self._load_schedule(self.session)

    @property
    def keypad_jobs(self) -> bool:
        """Off (default): a keypad clock-in is Office only, and the ticket list is hidden."""
        return bool(self.entry.options.get(CONF_KEYPAD_JOBS, DEFAULT_KEYPAD_JOBS))

    async def _load_schedule(self, session: dict[str, Any]) -> None:
        """Today's scheduled tickets for the person on screen (shown only, never clocked into from here)."""
        try:
            today = dt_util.now().date().isoformat()
            visits = await self.coordinator.api.get_schedule(session["employee_id"], today)
        except FieldError as err:
            _LOGGER.debug("Could not load today's schedule: %s", err)
            return
        if self.session is not session:
            return  # someone else is on screen by now
        session["schedule"] = [_job(v["ticket"], scheduled=True) for v in visits if v.get("ticket")]
        self._notify()

    def allowed(self, action: str) -> bool:
        """Which employee-screen buttons apply to the person on screen."""
        session = self.session
        if session is None or self.mode != MODE_EMPLOYEE:
            return False
        status = session["status"]
        return {
            ACTION_IN: status == STATUS_OUT,
            ACTION_OUT: status in (STATUS_IN, STATUS_BREAK),
            ACTION_LUNCH_START: status == STATUS_IN,
            ACTION_LUNCH_END: status == STATUS_BREAK,
        }.get(action, False)

    async def async_session_punch(self, action: str) -> None:
        """A button on the employee screen."""
        session = self.session
        if session is None or not self.allowed(action):
            return
        self._set_screen(MODE_WORKING, "Working…")
        try:
            result = await self.async_punch_user(session["employee_id"], action, user=KIOSK_USER)
        except PunchError as err:
            self._set_screen(MODE_ERROR, f"✖ {err}", ERROR_DISPLAY_SECONDS)
            return
        out = result["status"] == STATUS_OUT
        session.update(
            status=result["status"],
            on_the_clock=not out,
            since=None if out else result["time"],
            job=result["job"],
            kind=result["kind"],
            status_text=result["message"],
        )
        self._set_screen(MODE_RESULT, result["message"], RESULT_DISPLAY_SECONDS)

    # ----- punching (also used by services) ----------------------------

    async def async_punch(self, pin: str, action: str = ACTION_TOGGLE) -> dict[str, Any]:
        """Identify the employee by PIN and punch in one step."""
        found = await self._check_pin(pin)
        return await self.async_punch_user(str(found["employee"]["id"]), action, user=KIOSK_USER)

    # ----- jobs on the keypad ------------------------------------------

    async def _job_key(self, key: str, ticket_id: str | None, query: str | None) -> None:
        """Jobs list -> open a ticket -> "Clock in to #…" (looking never clocks anyone in)."""
        session = self.session
        if session is None or self.mode not in (MODE_EMPLOYEE, MODE_JOBS, MODE_JOB):
            return
        api = self.coordinator.api
        emp = session["employee_id"]
        try:
            if key == "job_back":
                if self.mode == MODE_JOB:
                    session["ticket"] = None
                    self._set_screen(MODE_JOBS, "Pick a job", SESSION_TIMEOUT)
                else:
                    self._set_screen(MODE_EMPLOYEE, f"Hi {session['first_name']}!", SESSION_TIMEOUT)
                return
            if key in ("jobs", "job_search"):
                session["jobs_query"] = (query or "").strip() if key == "job_search" else ""
                self._set_screen(MODE_JOBS, "Loading jobs…", SESSION_TIMEOUT)
                today = dt_util.now().date().isoformat()
                visits = [] if session["jobs_query"] else await api.get_schedule(emp, today)
                found = await api.get_tickets(emp, session["jobs_query"] or None)
                scheduled = [_job(v["ticket"], scheduled=True) for v in visits if v.get("ticket")]
                seen = {j["id"] for j in scheduled}
                session["jobs"] = scheduled + [_job(t) for t in found.get("tickets") or [] if t.get("id") not in seen]
                allowed = found.get("allowed") or {}
                session["jobs_allowed"] = allowed.get("allOpen", True) is not False
                self._set_screen(MODE_JOBS, "Pick a job", SESSION_TIMEOUT)
                return
            if key == "job_open" and ticket_id:
                self._set_screen(MODE_JOB, "Loading…", SESSION_TIMEOUT)
                t = await api.get_ticket(ticket_id)
                session["ticket"] = {**_job(t), "description": t.get("description"), "contact": t.get("contact"),
                                     "tasks": [{"name": x.get("name"), "done": x.get("done")} for x in t.get("tasks") or []]}
                self._set_screen(MODE_JOB, f"#{t.get('number')}", SESSION_TIMEOUT)
                return
            if key == "job_clock" and session.get("ticket"):
                t = session["ticket"]
                self._set_screen(MODE_WORKING, "Working…")
                result = await self.async_punch_user(emp, ACTION_IN, "ticket", None, KIOSK_USER, ticket_id=t["id"])
                session.update(status=result["status"], on_the_clock=True, since=result["time"], job=result["job"],
                               kind=result["kind"], status_text=result["message"], ticket=None, ticket_id=t["id"])
                self._set_screen(MODE_RESULT, result["message"], RESULT_DISPLAY_SECONDS)
        except (FieldError, PunchError) as err:
            self._set_screen(MODE_ERROR, f"✖ {err}", ERROR_DISPLAY_SECONDS)

    async def async_punch_user(
        self,
        employee_id: str,
        action: str = ACTION_TOGGLE,
        kind: str | None = None,
        ticket_ref: str | None = None,
        user: str | None = None,
        ticket_id: str | None = None,
    ) -> dict[str, Any]:
        """Clock a known employee: in, out, toggle, lunch_start, lunch_end, or switch (kind given)."""
        name = self._name(employee_id)
        api = self.coordinator.api
        emp = {"employeeId": employee_id}
        user = user or "Home Assistant"
        async with self._lock:
            status, current = await self._status(employee_id)
            if action == ACTION_TOGGLE:
                action = ACTION_OUT if status != STATUS_OUT else ACTION_IN
            try:
                if action == ACTION_IN:
                    kind = kind or self.entry.options.get(CONF_KEYPAD_KIND, DEFAULT_KEYPAD_KIND)
                    if status == STATUS_OUT:
                        raw = await api.clock_in(emp, kind, ticket_ref, user, ticket_id)
                    elif ticket_ref or ticket_id or kind != (current.kind if current else None):
                        raw = await api.switch(emp, kind, ticket_ref, user, ticket_id)
                    else:
                        raise PunchError(f"{name} is already clocked in")
                elif action == ACTION_OUT:
                    if status == STATUS_OUT:
                        raise PunchError(f"{name} is not clocked in")
                    raw = await api.clock_out(emp, user)
                elif action == ACTION_LUNCH_START:
                    if status != STATUS_IN:
                        raise PunchError(f"{name} is not working right now")
                    raw = await api.start_lunch(emp, user)
                elif action == ACTION_LUNCH_END:
                    if status != STATUS_BREAK:
                        raise PunchError(f"{name} is not on lunch")
                    raw = await api.end_lunch(emp, user)
                else:
                    raise PunchError(f"Unknown action {action}")
            except FieldError as err:
                self.hass.bus.async_fire(
                    EVENT_PUNCH_FAILED,
                    {"reason": err.code or "api_error", "employee_id": employee_id, "name": name, "error": str(err)},
                )
                raise PunchError(str(err)) from err

        new_status = str(raw.get("status") or STATUS_OUT)
        now_entry = Entry.from_api(raw.get("current"))
        when = (now_entry.started if now_entry else None) or dt_util.now()
        verb = {
            ACTION_IN: "clocked IN",
            ACTION_OUT: "clocked OUT",
            ACTION_LUNCH_START: "started LUNCH",
            ACTION_LUNCH_END: "is back from lunch",
        }[action]
        message = f"✔ {name} {verb} at {_fmt_time(when)}"
        if now_entry and new_status == STATUS_IN:
            message += f" · {now_entry.label}"

        self.coordinator.invalidate_hours()
        await self.coordinator.async_refresh()
        person = self.coordinator.data.people.get(employee_id) if self.coordinator.data else None
        worked = _fmt_hours(person.hours_today) if person and action == ACTION_OUT else None
        if worked:
            message += f" · worked {worked} today"

        result = {
            "action": action,
            "employee_id": employee_id,
            "employee_ref": person.external_ref if person else None,
            "name": name,
            "status": new_status,
            "time": when.isoformat(),
            "kind": now_entry.kind if now_entry else None,
            "job": now_entry.label if now_entry else None,
            "worked": worked,
            "message": message,
        }
        self.last_punch = result
        self.hass.bus.async_fire(EVENT_PUNCH, result)
        self._notify()
        return result
