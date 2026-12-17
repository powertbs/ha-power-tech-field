"""Constants for the Power Tech Field integration."""
from __future__ import annotations

from datetime import timedelta

DOMAIN = "ptfield"
NAME = "Power Tech Field"
MANUFACTURER = "Power Tech Field"

CONF_URL = "url"
CONF_API_KEY = "api_key"

# Dashboard cards and images shipped with the integration (frontend/).
STATIC_URL = f"/{DOMAIN}_static"
CARDS_URL = f"{STATIC_URL}/ptfield-cards.js"
CARDS_VERSION = "0.3.0"  # bump with the JS so browsers fetch the new file

# Options
# PINs, photos and male/female are set in People on the time clock (each person can change their own PIN).
CONF_KEYPAD_KIND = "keypad_kind"  # what a keypad clock-in records: office | shop
CONF_KEYPAD_JOBS = "keypad_jobs"  # let people clock in to a ticket on the keypad (off: Office only)
CONF_SCAN_INTERVAL = "scan_interval"
CONF_GPS_MAX_AGE = "gps_max_age"

DEFAULT_KEYPAD_KIND = "office"
DEFAULT_KEYPAD_JOBS = False
DEFAULT_SCAN_INTERVAL = 60  # seconds; the live feed refreshes sooner on every change
DEFAULT_GPS_MAX_AGE = 120  # minutes

# How often to re-read the company list, and the weekly hours.
COMPANIES_REFRESH = timedelta(hours=1)
HOURS_REFRESH = timedelta(minutes=5)

# Keypad behaviour
PIN_LENGTH = 4
KEYPAD_IDLE_TEXT = "Enter your PIN"
KEYPAD_TIMEOUT = 20  # seconds before a half-typed PIN is cleared
SESSION_TIMEOUT = 30  # seconds the employee screen stays up without a button press
RESULT_DISPLAY_SECONDS = 3
ERROR_DISPLAY_SECONDS = 4
MAX_FAILED_ATTEMPTS = 5
LOCKOUT_SECONDS = 60
POPUP_IDLE_CLOSE = 8  # close a browser_mod pop-up when the PIN screen is untouched this long

# Kiosk screen modes (state of the Kiosk sensor)
MODE_IDLE = "idle"
MODE_TYPING = "typing"
MODE_CHECKING = "checking"
MODE_WORKING = "working"
MODE_EMPLOYEE = "employee"
MODE_RESULT = "result"
MODE_ERROR = "error"
MODE_JOBS = "jobs"  # list of today's jobs and open tickets
MODE_JOB = "job"  # one ticket, with "Clock in to #…"

# Local photo override: /config/www/ptfield/<employee_id or first_last>.<ext>
PHOTO_DIR = "ptfield"
PHOTO_URL = "/ptfield_photos"
PHOTO_EXTENSIONS = ("jpg", "jpeg", "png", "webp")

# Status of a person (from the time clock)
STATUS_IN = "in"
STATUS_BREAK = "break"
STATUS_OUT = "out"

ACTION_TOGGLE = "toggle"
ACTION_IN = "in"
ACTION_OUT = "out"
ACTION_LUNCH_START = "lunch_start"
ACTION_LUNCH_END = "lunch_end"
ACTIONS = [ACTION_TOGGLE, ACTION_IN, ACTION_OUT, ACTION_LUNCH_START, ACTION_LUNCH_END]

KINDS = ["office", "shop", "travel", "ticket"]

KEYS = [
    "0", "1", "2", "3", "4", "5", "6", "7", "8", "9",
    "back", "clear", "enter", "cancel",
    "clock_in", "clock_out", "lunch_start", "lunch_end", "open", "wake",
    "jobs", "job_open", "job_back", "job_clock", "job_search",
]
JOB_KEYS = ("jobs", "job_open", "job_back", "job_clock", "job_search")

EVENT_PUNCH = f"{DOMAIN}_punch"  # a punch made from Home Assistant
EVENT_PUNCH_FAILED = f"{DOMAIN}_punch_failed"
EVENT_KIOSK_IDLE = f"{DOMAIN}_kiosk_idle"
EVENT_TIME_ENTRY = f"{DOMAIN}_time_entry"  # any change on the time clock (phone, web, Odoo, HA)

SERVICE_PUNCH = "punch"
SERVICE_KEYPAD = "keypad"
SERVICE_CLOCK_IN = "clock_in"
SERVICE_CLOCK_OUT = "clock_out"
SERVICE_SWITCH = "switch"
SERVICE_START_LUNCH = "start_lunch"
SERVICE_END_LUNCH = "end_lunch"
