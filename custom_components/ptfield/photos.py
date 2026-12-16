"""Employee photos for the kiosk and Who's In card.

Photos are set in People on the time clock. The integration keeps a copy in
/config/www/ptfield/<employee_id>_<version>.jpg (served at /ptfield_photos/) so dashboards
can show them, and fetches a new copy when the photo changes. Without one, the cards
show a male / female placeholder picture (also set in People).

A photo uploaded in Home Assistant (options -> Replace a photo) is kept in
/config/www/ptfield/override/<employee_id>.<ext> and wins over the time clock photo.
Remove it to go back to the person's own photo.
"""
from __future__ import annotations

import logging
from pathlib import Path
import shutil

from homeassistant.components.http import StaticPathConfig
from homeassistant.core import HomeAssistant

from .api import FieldApi
from .const import PHOTO_DIR, PHOTO_EXTENSIONS, PHOTO_URL
from .data import Person

_LOGGER = logging.getLogger(__name__)
_REGISTERED = "ptfield_photo_path_registered"
_EXT = {"image/png": "png", "image/webp": "webp"}


class PhotoStore:
    def __init__(self, hass: HomeAssistant, api: FieldApi) -> None:
        self.hass = hass
        self.api = api
        self.dir = Path(hass.config.path("www", PHOTO_DIR))
        self.override_dir = self.dir / "override"
        self._urls: dict[str, str] = {}
        self._versions: dict[str, int] = {}
        self._overrides: dict[str, str] = {}

    async def async_setup(self) -> None:
        """Create the folder, serve it (once per HA run) and pick up copies already saved."""

        def _prepare() -> dict[str, tuple[str, int]]:
            self.override_dir.mkdir(parents=True, exist_ok=True)
            found: dict[str, tuple[str, int]] = {}
            for f in self.dir.iterdir():
                uid, _, ver = f.stem.rpartition("_")
                if f.is_file() and uid and ver.isdigit():
                    found[uid] = (f.name, int(ver))
            return found

        for uid, (name, ver) in (await self.hass.async_add_executor_job(_prepare)).items():
            self._urls[uid] = f"{PHOTO_URL}/{name}"
            self._versions[uid] = ver
        await self.async_scan_overrides()
        if not self.hass.data.get(_REGISTERED):
            await self.hass.http.async_register_static_paths(
                [StaticPathConfig(PHOTO_URL, str(self.dir), False)]
            )
            self.hass.data[_REGISTERED] = True

    def url(self, employee_id: str, employee: Person | None = None) -> str | None:
        """Home Assistant photo first, then the person's own photo; None = male/female picture."""
        uid = str(employee_id)
        return self._overrides.get(uid) or self._urls.get(uid)

    def has_override(self, employee_id: str) -> bool:
        return str(employee_id) in self._overrides

    async def async_scan_overrides(self) -> None:
        def _scan() -> dict[str, str]:
            found: dict[str, str] = {}
            if self.override_dir.is_dir():
                for f in self.override_dir.iterdir():
                    if f.is_file() and f.suffix.lstrip(".").lower() in PHOTO_EXTENSIONS:
                        # ?v= makes browsers fetch it again when the photo is replaced
                        found[f.stem] = f"{PHOTO_URL}/override/{f.name}?v={int(f.stat().st_mtime)}"
            return found

        self._overrides = await self.hass.async_add_executor_job(_scan)

    def _remove_override_sync(self, uid: str) -> None:
        if self.override_dir.is_dir():
            for f in self.override_dir.iterdir():
                if f.is_file() and f.stem == uid:
                    f.unlink()

    def save_override_sync(self, employee_id: str, source: Path) -> None:
        """Copy an uploaded file in as override/<employee_id>.<ext> (runs in executor)."""
        ext = source.suffix.lstrip(".").lower()
        if ext not in PHOTO_EXTENSIONS:
            raise ValueError(ext)
        uid = str(employee_id)
        self.override_dir.mkdir(parents=True, exist_ok=True)
        self._remove_override_sync(uid)
        shutil.copyfile(source, self.override_dir / f"{uid}.{ext}")

    async def async_remove_override(self, employee_id: str) -> None:
        await self.hass.async_add_executor_job(self._remove_override_sync, str(employee_id))

    async def async_sync(self, people: dict[str, Person]) -> bool:
        """Download new or changed photos, drop removed ones. True if anything changed."""
        changed = False
        for uid, person in people.items():
            want = person.photo_version
            if want == self._versions.get(uid):
                continue
            got = await self.api.get_photo(uid) if want else None
            name = None
            if got:
                data, ctype = got
                name = f"{uid}_{want}.{_EXT.get(ctype.split(';')[0], 'jpg')}"
            await self.hass.async_add_executor_job(self._replace, uid, name, got[0] if got else None)
            if name:
                self._urls[uid], self._versions[uid] = f"{PHOTO_URL}/{name}", want
            else:
                self._urls.pop(uid, None)
                self._versions.pop(uid, None)
            changed = True
        return changed

    def _replace(self, uid: str, name: str | None, data: bytes | None) -> None:
        for f in self.dir.iterdir():
            if f.is_file() and f.stem.rpartition("_")[0] == uid:
                f.unlink()
        if name and data:
            (self.dir / name).write_bytes(data)
