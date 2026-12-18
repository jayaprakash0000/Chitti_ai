"""Google Calendar through the official OAuth 2.0 and Calendar v3 REST APIs."""
import base64
import hashlib
from datetime import datetime
from urllib.parse import urlencode

import httpx
from cryptography.fernet import Fernet, InvalidToken
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from .config import env
from .models import Connection

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
EVENTS_URL = "https://www.googleapis.com/calendar/v3/calendars/primary/events"
SCOPE = "https://www.googleapis.com/auth/calendar.events"
transport: httpx.AsyncBaseTransport | None = None


class GoogleError(Exception):
    pass


def configured() -> bool:
    return all(env(k) for k in ("GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET", "APP_URL", "SECRET_KEY"))


def box() -> Fernet:
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(env("SECRET_KEY").encode()).digest()))


def redirect_uri() -> str:
    return env("APP_URL").rstrip("/") + "/api/connections/google/callback"


def consent_url(state: str) -> str:
    return AUTH_URL + "?" + urlencode({"client_id": env("GOOGLE_CLIENT_ID"), "redirect_uri": redirect_uri(),
                                       "response_type": "code", "scope": SCOPE, "access_type": "offline",
                                       "prompt": "consent", "state": state})


async def _request(method: str, url: str, **kw) -> dict:
    try:
        async with httpx.AsyncClient(transport=transport, timeout=20) as c:
            r = await c.request(method, url, **kw)
            r.raise_for_status()
            return r.json()
    except (httpx.HTTPError, ValueError) as e:
        raise GoogleError(f"Google request failed ({type(e).__name__}).") from e


async def exchange(code: str) -> str:
    data = await _request("POST", TOKEN_URL, data={
        "code": code, "client_id": env("GOOGLE_CLIENT_ID"), "client_secret": env("GOOGLE_CLIENT_SECRET"),
        "redirect_uri": redirect_uri(), "grant_type": "authorization_code"})
    if not data.get("refresh_token"):
        raise GoogleError("Google did not grant offline access.")
    return box().encrypt(data["refresh_token"].encode()).decode()


async def connection(db: AsyncSession, user_id: str) -> Connection | None:
    return await db.scalar(select(Connection).where(Connection.user_id == user_id, Connection.service == "google"))


async def _headers(db: AsyncSession, user_id: str) -> dict:
    conn = await connection(db, user_id)
    if not conn or not configured():
        raise GoogleError("Google Calendar is not connected.")
    try:
        refresh = box().decrypt(conn.secret.encode()).decode()
    except InvalidToken as e:
        raise GoogleError("The stored Google connection is unreadable. Reconnect it.") from e
    data = await _request("POST", TOKEN_URL, data={
        "refresh_token": refresh, "client_id": env("GOOGLE_CLIENT_ID"), "client_secret": env("GOOGLE_CLIENT_SECRET"),
        "grant_type": "refresh_token"})
    return {"Authorization": f"Bearer {data['access_token']}"}


async def events(db, user_id: str, start: datetime, end: datetime) -> list[dict]:
    data = await _request("GET", EVENTS_URL, headers=await _headers(db, user_id), params={
        "timeMin": start.isoformat(), "timeMax": end.isoformat(), "singleEvents": "true", "orderBy": "startTime",
        "maxResults": 50})
    return [{"title": e.get("summary", "(untitled)"), "starts_at": e["start"].get("dateTime") or e["start"].get("date"),
             "ends_at": e["end"].get("dateTime") or e["end"].get("date"), "location": e.get("location", "")}
            for e in data.get("items", [])]


async def create(db, user_id: str, title: str, start: datetime, end: datetime, location: str) -> str:
    data = await _request("POST", EVENTS_URL, headers=await _headers(db, user_id), json={
        "summary": title, "location": location, "start": {"dateTime": start.isoformat()},
        "end": {"dateTime": end.isoformat()}})
    if not data.get("id"):
        raise GoogleError("Google did not confirm the event.")
    return data.get("htmlLink", data["id"])
