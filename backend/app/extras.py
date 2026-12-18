"""Calendar, external connections and push subscriptions."""
import json
import secrets

from cryptography.fernet import InvalidToken
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from . import gcal, mail, push, tools
from .auth import current_user
from .config import env, settings
from .db import get_db
from .models import CalendarEvent, Connection, PushSubscription, User

router = APIRouter(prefix="/api")
STATE_COOKIE = "chitti_oauth"


def event_out(e: CalendarEvent):
    return {"id": e.id, "title": e.title, "location": e.location, "starts_at": e.starts_at.isoformat(),
            "ends_at": e.ends_at.isoformat()}


async def all_events(db, user):
    return (await db.scalars(select(CalendarEvent).where(CalendarEvent.user_id == user.id)
                             .order_by(CalendarEvent.starts_at).limit(500))).all()


@router.get("/calendar")
async def calendar(user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    return [event_out(e) for e in await all_events(db, user)]


class EventIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    starts_at: str
    ends_at: str = ""
    location: str = Field("", max_length=200)


@router.post("/calendar")
async def add_event(body: EventIn, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    try:
        start, end = tools.event_times(body.model_dump())
    except tools.ToolError as e:
        raise HTTPException(400, str(e)) from e
    event = CalendarEvent(user_id=user.id, title=body.title, location=body.location, starts_at=start, ends_at=end)
    db.add(event)
    await db.commit()
    return event_out(event)


@router.delete("/calendar/{eid}")
async def remove_event(eid: str, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    event = await db.get(CalendarEvent, eid)
    if not event or event.user_id != user.id:
        raise HTTPException(404, "Not found.")
    await db.delete(event)
    await db.commit()
    return {"ok": True}


def _ics_text(value: str) -> str:
    return value.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\r", "").replace("\n", "\\n")


@router.get("/calendar.ics")
async def ics(user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    stamp = "%Y%m%dT%H%M%SZ"
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Chitti AI//EN"]
    for e in await all_events(db, user):
        lines += ["BEGIN:VEVENT", f"UID:{e.id}@chitti", f"DTSTAMP:{e.starts_at.strftime(stamp)}",
                  f"DTSTART:{e.starts_at.strftime(stamp)}", f"DTEND:{e.ends_at.strftime(stamp)}",
                  f"SUMMARY:{_ics_text(e.title)}", f"LOCATION:{_ics_text(e.location)}", "END:VEVENT"]
    return Response("\r\n".join([*lines, "END:VCALENDAR", ""]), media_type="text/calendar",
                    headers={"Content-Disposition": 'attachment; filename="chitti.ics"'})


# ---- connections ----

@router.get("/connections")
async def connections(user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    listed = mail.allowed(user.email)
    return {"google": {"configured": gcal.configured(), "connected": bool(await gcal.connection(db, user.id))},
            "email_send": mail.smtp_configured() and listed, "email_read": mail.imap_configured() and listed}


@router.post("/connections/google/start")
async def google_start(response: Response, user: User = Depends(current_user)):
    if not gcal.configured():
        raise HTTPException(409, "Set GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET, APP_URL and SECRET_KEY on the server.")
    state = secrets.token_urlsafe(24)
    # Lax, because Google's redirect back is a cross-site navigation.
    response.set_cookie(STATE_COOKIE, gcal.box().encrypt(json.dumps([user.id, state]).encode()).decode(),
                        httponly=True, samesite="lax", secure=settings.cookie_secure, max_age=600, path="/")
    return {"url": gcal.consent_url(state)}


@router.get("/connections/google/callback")
async def google_callback(request: Request, code: str = "", state: str = "", db: AsyncSession = Depends(get_db)):
    home = env("APP_URL").rstrip("/") or ""
    try:
        user_id, expected = json.loads(gcal.box().decrypt(request.cookies.get(STATE_COOKIE, "").encode(), ttl=600))
        if not code or not secrets.compare_digest(state, expected):
            raise ValueError
        secret = await gcal.exchange(code)
    except (InvalidToken, ValueError, gcal.GoogleError):
        return RedirectResponse(f"{home}/?connected=failed", 303)
    await db.execute(delete(Connection).where(Connection.user_id == user_id, Connection.service == "google"))
    db.add(Connection(user_id=user_id, service="google", secret=secret))
    await db.commit()
    response = RedirectResponse(f"{home}/?connected=google", 303)
    response.delete_cookie(STATE_COOKIE, path="/")
    return response


@router.delete("/connections/google")
async def google_disconnect(user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    await db.execute(delete(Connection).where(Connection.user_id == user.id, Connection.service == "google"))
    await db.commit()
    return {"ok": True}


# ---- push ----

@router.get("/push/key")
async def push_key(user: User = Depends(current_user)):
    return {"key": env("VAPID_PUBLIC_KEY") if push.configured() else None}


class Keys(BaseModel):
    p256dh: str = Field(max_length=200)
    auth: str = Field(max_length=100)


class Subscription(BaseModel):
    endpoint: str = Field(max_length=1000)
    keys: Keys


@router.post("/push/subscribe")
async def subscribe(body: Subscription, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    if not push.valid_endpoint(body.endpoint):
        raise HTTPException(400, "Unrecognised push service.")
    await db.execute(delete(PushSubscription).where(PushSubscription.endpoint == body.endpoint))
    db.add(PushSubscription(user_id=user.id, endpoint=body.endpoint, keys=body.keys.model_dump()))
    await db.commit()
    return {"ok": True}
