"""Async client for the Power Tech Field time clock API."""
from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
import json
from typing import Any

import aiohttp

HEADERS = {"X-PTF-Source": "homeassistant"}


class FieldError(Exception):
    """Generic API error; the message is safe to show a person."""

    def __init__(self, message: str, code: str | None = None) -> None:
        super().__init__(message)
        self.code = code


class FieldAuthError(FieldError):
    """The API key was rejected or lacks permission."""


def normalize_url(url: str) -> str:
    url = url.strip().rstrip("/")
    if not url.startswith(("http://", "https://")):
        url = f"https://{url}"
    return url


class FieldApi:
    """Talks to the time clock server with an API key (permissions: read, clock)."""

    def __init__(self, session: aiohttp.ClientSession, url: str, api_key: str) -> None:
        self._session = session
        self.url = normalize_url(url)
        self._key = api_key.strip()

    def _headers(self, user: str | None = None) -> dict[str, str]:
        h = {**HEADERS, "Authorization": f"Bearer {self._key}"}
        if user:
            h["X-PTF-User"] = user
        return h

    async def _request(
        self,
        method: str,
        path: str,
        params: dict[str, str] | None = None,
        json_body: Any = None,
        user: str | None = None,
    ) -> dict:
        try:
            async with self._session.request(
                method,
                f"{self.url}{path}",
                params=params,
                json=json_body,
                headers=self._headers(user),
                timeout=aiohttp.ClientTimeout(total=30),
            ) as resp:
                try:
                    data = await resp.json(content_type=None)
                except ValueError:
                    data = None
                message = (
                    str(data.get("message") or data.get("error"))
                    if isinstance(data, dict) and (data.get("message") or data.get("error"))
                    else f"HTTP {resp.status}"
                )
                code = data.get("error") if isinstance(data, dict) else None
                if resp.status in (401, 403):
                    if resp.status == 401 or code in ("forbidden", "missing_scope", "scope"):
                        raise FieldAuthError(message, code)
                    raise FieldError(message, code)
                if resp.status >= 400:
                    raise FieldError(message, code)
                return data if isinstance(data, dict) else {}
        except (aiohttp.ClientError, asyncio.TimeoutError) as err:
            raise FieldError(f"Cannot reach the time clock: {err}") from err

    # ----- reads -------------------------------------------------------

    async def get_companies(self) -> list[dict]:
        return list((await self._request("GET", "/api/companies")).get("companies") or [])

    async def get_board(self, company: str) -> dict:
        return await self._request("GET", "/api/board", params={"companyId": company})

    async def get_timesheets(self, company: str, week: str | None = None) -> dict:
        params = {"companyId": company}
        if week:
            params["week"] = week
        return await self._request("GET", "/api/timesheets", params=params)

    async def get_status(self, employee_id: str) -> dict:
        return await self._request("GET", "/api/clock/status", params={"employeeId": employee_id})

    # ----- clocking ----------------------------------------------------

    async def _punch(self, path: str, employee: dict[str, str], user: str | None, **body: Any) -> dict:
        payload = {**employee, **{k: v for k, v in body.items() if v is not None}}
        return await self._request("POST", path, json_body=payload, user=user)

    async def clock_in(self, employee: dict[str, str], kind: str, ticket_ref: str | None = None, user: str | None = None) -> dict:
        return await self._punch("/api/clock/in", employee, user, kind=kind, ticketRef=ticket_ref)

    async def switch(self, employee: dict[str, str], kind: str, ticket_ref: str | None = None, user: str | None = None) -> dict:
        return await self._punch("/api/clock/switch", employee, user, kind=kind, ticketRef=ticket_ref)

    async def clock_out(self, employee: dict[str, str], user: str | None = None) -> dict:
        return await self._punch("/api/clock/out", employee, user)

    async def start_lunch(self, employee: dict[str, str], user: str | None = None) -> dict:
        return await self._punch("/api/clock/break/start", employee, user)

    async def end_lunch(self, employee: dict[str, str], user: str | None = None) -> dict:
        return await self._punch("/api/clock/break/end", employee, user)

    # ----- live feed ---------------------------------------------------

    async def stream(self, last_id: str | None) -> AsyncIterator[dict]:
        """Yield each event from the live feed until the connection drops."""
        headers = self._headers()
        headers["Accept"] = "text/event-stream"
        if last_id:
            headers["Last-Event-ID"] = last_id
        async with self._session.get(
            f"{self.url}/api/events/stream",
            headers=headers,
            timeout=aiohttp.ClientTimeout(total=None, sock_connect=30, sock_read=90),
        ) as resp:
            if resp.status in (401, 403):
                raise FieldAuthError(f"HTTP {resp.status}")
            if resp.status >= 400:
                raise FieldError(f"HTTP {resp.status}")
            event_id: str | None = None
            data_lines: list[str] = []
            async for raw in resp.content:
                line = raw.decode("utf-8", "replace").rstrip("\r\n")
                if not line:
                    if data_lines:
                        try:
                            event = json.loads("\n".join(data_lines))
                        except ValueError:
                            event = None
                        if isinstance(event, dict):
                            event.setdefault("id", event_id)
                            yield event
                    event_id, data_lines = None, []
                elif line.startswith(":"):
                    continue  # ping
                elif line.startswith("id:"):
                    event_id = line[3:].strip()
                elif line.startswith("data:"):
                    data_lines.append(line[5:].lstrip())
