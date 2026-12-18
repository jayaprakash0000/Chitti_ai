"""Tool registry. Tools marked confirm=True only run after the user approves the task."""
import asyncio
import json
from datetime import datetime, timedelta

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from . import gcal, mail, web
from .config import env, settings
from .models import CalendarEvent, Document, Memory, Note, Task, User, now
from .providers import embed
from .retrieval import search_chunks


class ToolError(Exception):
    pass


def untrusted(source: str, text: str) -> str:
    safe = text.replace("<untrusted", "&lt;untrusted").replace("</untrusted", "&lt;/untrusted")
    return f"<untrusted source={json.dumps(source)}>\n{safe}\n</untrusted>"


async def web_search(db, user, args, ctx):
    results = await web.search(str(args["query"]))
    ctx["sources"].extend({k: r[k] for k in ("title", "url", "site", "published")} for r in results)
    return untrusted("web search", json.dumps(results, ensure_ascii=False)) if results else "No results."


async def read_webpage(db, user, args, ctx):
    url = str(args["url"])
    return untrusted(url, await web.fetch_page(url))


async def search_documents(db, user, args, ctx):
    hits = await search_chunks(db, user.id, str(args["query"]))
    if not hits:
        return "No matching passages in the uploaded documents."
    ctx["documents"].extend({"name": n, "location": c.location} for n, c in hits)
    return "\n".join(untrusted(f"{n}, {c.location}", c.text) for n, c in hits)


async def save_memory(db: AsyncSession, user: User, args, ctx):
    prefs = user.settings or {}
    if not prefs.get("memory_enabled", True):
        raise ToolError("The user has turned memory off.")
    sensitive = bool(args.get("sensitive"))
    status = "active" if prefs.get("memory_auto_save") and not sensitive else "pending"
    text = str(args["content"])[:1000]
    vec = await embed([text])
    db.add(Memory(user_id=user.id, content=text, category=str(args.get("category", "general"))[:40], sensitive=sensitive,
                  status=status, embedding=vec[0][0] if vec else None, embed_model=vec[1] if vec else None))
    await db.commit()
    return "Saved." if status == "active" else "Proposed. It is stored only if the user approves it in the Memory panel."


async def create_note(db, user, args, ctx):
    db.add(Note(user_id=user.id, kind="note", text=str(args["text"])[:4000]))
    await db.commit()
    return "Note saved."


async def create_reminder(db, user, args, ctx):
    try:
        due = datetime.fromisoformat(str(args["due_at"]).replace("Z", "+00:00"))
    except ValueError as e:
        raise ToolError("due_at must be an ISO 8601 date-time with a timezone offset.") from e
    if due.tzinfo is None:
        raise ToolError("due_at needs a timezone offset.")
    db.add(Note(user_id=user.id, kind="reminder", text=str(args["text"])[:4000], due_at=due))
    await db.commit()
    return f"Reminder saved for {due.isoformat()}. It alerts only while the Chitti app is open."


async def list_notes(db, user, args, ctx):
    rows = (await db.scalars(select(Note).where(Note.user_id == user.id, Note.done.is_(False)).limit(50))).all()
    return json.dumps([{"kind": r.kind, "text": r.text, "due_at": r.due_at.isoformat() if r.due_at else None} for r in rows]) or "[]"


async def get_weather(db, user, args, ctx):
    try:
        async with web.client() as c:
            g = await c.get("https://geocoding-api.open-meteo.com/v1/search", params={"name": str(args["place"]), "count": 1})
            g.raise_for_status()
            found = g.json().get("results")
            if not found:
                raise ToolError("Place not found.")
            p = found[0]
            f = await c.get("https://api.open-meteo.com/v1/forecast", params={
                "latitude": p["latitude"], "longitude": p["longitude"], "timezone": "auto",
                "current": "temperature_2m,precipitation,wind_speed_10m",
                "daily": "temperature_2m_max,temperature_2m_min,precipitation_probability_max", "forecast_days": 3})
            f.raise_for_status()
    except httpx.HTTPError as e:
        raise ToolError(f"Weather service failed ({type(e).__name__}).") from e
    ctx["sources"].append({"title": "Open-Meteo forecast", "url": "https://open-meteo.com/", "site": "open-meteo.com", "published": None})
    data = f.json()
    return json.dumps({"place": f"{p['name']}, {p.get('country', '')}", "current": data["current"], "daily": data["daily"]})


def email_configured() -> bool:
    return mail.smtp_configured()


async def send_email(db, user, args, ctx):
    if not email_configured():
        raise ToolError("Email is not configured. Set SMTP_HOST and SMTP_FROM.")
    if not mail.allowed(user.email):
        raise ToolError("This account is not listed in EMAIL_ALLOWED_USERS.")
    try:
        await mail.send(str(args["to"]), str(args["subject"]), str(args["body"]))
    except mail.MailError as e:
        raise ToolError(str(e)) from e
    return "The mail server accepted the message."


async def read_email(db, user, args, ctx):
    if not (mail.imap_configured() and mail.allowed(user.email)):
        raise ToolError("Inbox access is not configured for this account.")
    try:
        messages = await mail.inbox(str(args.get("search", "")))
    except mail.MailError as e:
        raise ToolError(str(e)) from e
    ctx["private"] = True  # blocks web requests for the rest of this reply
    return untrusted("email inbox", json.dumps(messages, ensure_ascii=False)) if messages else "No matching messages."


def when(value) -> datetime:
    try:
        moment = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError as e:
        raise ToolError("Times must be ISO 8601 with a timezone offset.") from e
    if moment.tzinfo is None:
        raise ToolError("Times need a timezone offset.")
    return moment


def event_times(args):
    start = when(args["starts_at"])
    end = when(args["ends_at"]) if args.get("ends_at") else start + timedelta(hours=1)
    if end <= start:
        raise ToolError("The event must end after it starts.")
    return start, end


async def create_calendar_event(db, user, args, ctx):
    start, end = event_times(args)
    db.add(CalendarEvent(user_id=user.id, title=str(args["title"])[:200], location=str(args.get("location", ""))[:200],
                         starts_at=start, ends_at=end))
    await db.commit()
    return f"Added to the Chitti calendar: {start.isoformat()}."


async def list_calendar_events(db, user, args, ctx):
    start = when(args["from_time"]) if args.get("from_time") else now()
    end = when(args["to_time"]) if args.get("to_time") else start + timedelta(days=14)
    rows = (await db.scalars(select(CalendarEvent).where(CalendarEvent.user_id == user.id, CalendarEvent.ends_at >= start,
                             CalendarEvent.starts_at <= end).order_by(CalendarEvent.starts_at).limit(100))).all()
    out = {"chitti_calendar": [{"id": e.id, "title": e.title, "starts_at": e.starts_at.isoformat(),
                                "ends_at": e.ends_at.isoformat(), "location": e.location} for e in rows]}
    try:
        if await gcal.connection(db, user.id):
            out["google_calendar"] = await gcal.events(db, user.id, start, end)
    except gcal.GoogleError as e:
        out["google_calendar_error"] = str(e)
    return untrusted("calendar", json.dumps(out, ensure_ascii=False))


async def create_google_event(db, user, args, ctx):
    start, end = event_times(args)
    try:
        link = await gcal.create(db, user.id, str(args["title"]), start, end, str(args.get("location", "")))
    except gcal.GoogleError as e:
        raise ToolError(str(e)) from e
    return f"Google Calendar created the event: {link}"


async def delete_calendar_event(db, user, args, ctx):
    event = await db.get(CalendarEvent, str(args["event_id"]))
    if not event or event.user_id != user.id:
        raise ToolError("Event not found.")
    title = event.title
    await db.delete(event)
    await db.commit()
    return f"Deleted {title}."


async def delete_document(db, user, args, ctx):
    doc = await db.get(Document, str(args["document_id"]))
    if not doc or doc.user_id != user.id:
        raise ToolError("Document not found.")
    name = doc.name
    (settings.upload_dir / user.id / doc.id).unlink(missing_ok=True)
    await db.delete(doc)
    await db.commit()
    return f"Deleted {name}."


async def list_documents(db, user, args, ctx):
    rows = (await db.scalars(select(Document).where(Document.user_id == user.id))).all()
    return json.dumps([{"id": d.id, "name": d.name, "status": d.status} for d in rows])


def _spec(fn, description, props, confirm=False, state="EXECUTING_TASK", needs=None, optional=(), account=None):
    return {"fn": fn, "confirm": confirm, "state": state, "needs": needs, "account": account, "schema": {
        "name": fn.__name__, "description": description, "parameters": {
            "type": "object", "properties": {k: {"type": t} for k, t in props.items()},
            "required": [k for k in props if k not in optional]}}}


TOOLS = {s["schema"]["name"]: s for s in [
    _spec(web_search, "Search the web for current information.", {"query": "string"}, state="SEARCHING", needs=web.search_provider),
    _spec(read_webpage, "Read the text of a public web page.", {"url": "string"}, state="SEARCHING"),
    _spec(search_documents, "Search the user's uploaded files.", {"query": "string"}, state="READING_FILE"),
    _spec(list_documents, "List the user's uploaded files with their ids.", {}),
    _spec(save_memory, "Remember something about the user across conversations.",
          {"content": "string", "category": "string", "sensitive": "boolean"}, optional=("category",)),
    _spec(create_note, "Save a note.", {"text": "string"}),
    _spec(create_reminder, "Set a reminder. due_at is ISO 8601 with offset.", {"text": "string", "due_at": "string"}),
    _spec(list_notes, "List open notes and reminders.", {}),
    _spec(get_weather, "Current weather and 3-day forecast.", {"place": "string"}, state="SEARCHING"),
    _spec(send_email, "Send an email. Needs user confirmation.", {"to": "string", "subject": "string", "body": "string"},
          confirm=True, needs=email_configured, account="email"),
    _spec(read_email, "Read recent inbox messages, optionally matching a search word.", {"search": "string"},
          state="SEARCHING", needs=mail.imap_configured, account="email", optional=("search",)),
    _spec(create_calendar_event, "Add an event to the built-in Chitti calendar. Times are ISO 8601 with offset.",
          {"title": "string", "starts_at": "string", "ends_at": "string", "location": "string"}, optional=("ends_at", "location")),
    _spec(list_calendar_events, "List calendar events (Chitti and connected Google). Defaults to the next 14 days.",
          {"from_time": "string", "to_time": "string"}, optional=("from_time", "to_time")),
    _spec(create_google_event, "Add an event to the user's Google Calendar. Needs user confirmation.",
          {"title": "string", "starts_at": "string", "ends_at": "string", "location": "string"}, confirm=True,
          needs=gcal.configured, account="google", optional=("ends_at", "location")),
    _spec(delete_calendar_event, "Delete a Chitti calendar event. Needs user confirmation.", {"event_id": "string"}, confirm=True),
    _spec(delete_document, "Delete an uploaded file. Needs user confirmation.", {"document_id": "string"}, confirm=True),
]}


async def accounts(db: AsyncSession, user: User) -> set[str]:
    found = set()
    if mail.allowed(user.email):
        found.add("email")
    if await gcal.connection(db, user.id):
        found.add("google")
    return found


def available(prefs: dict, linked: set[str]) -> list[dict]:
    out = []
    for name, spec in TOOLS.items():
        if spec["needs"] and not spec["needs"]():
            continue
        if spec["account"] and spec["account"] not in linked:
            continue
        if name in ("web_search", "read_webpage") and not prefs.get("web_enabled", True):
            continue
        if name == "save_memory" and not prefs.get("memory_enabled", True):
            continue
        out.append(spec["schema"])
    return out


async def execute(db: AsyncSession, user: User, task: Task, ctx: dict) -> str:
    """Run a task and record what really happened."""
    spec = TOOLS[task.tool]
    try:
        missing = [k for k in spec["schema"]["parameters"]["required"] if k not in task.args]
        if missing:
            raise ToolError(f"Missing arguments: {', '.join(missing)}")
        if ctx.get("private") and task.tool in ("web_search", "read_webpage", "get_weather"):
            raise ToolError("Web requests are blocked after reading email in the same reply. Ask in a new message.")
        result = await spec["fn"](db, user, task.args, ctx)
        task.status = "completed"
    except (ToolError, web.WebError) as e:
        result, task.status = f"Failed: {e}", "failed"
    except Exception as e:  # a broken tool must not break the chat
        await db.rollback()
        result, task.status = f"Failed: unexpected {type(e).__name__}", "failed"
    task.result = result[:4000]
    db.add(task)
    await db.commit()
    return result
