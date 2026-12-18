"""One in-process loop: push due reminders and apply file retention."""
import asyncio
import logging
from datetime import timedelta

from sqlalchemy import select, update

from . import push
from .db import Session
from .indexing import remove_file
from .models import CalendarEvent, Document, Note, User, now

log = logging.getLogger("chitti.scheduler")


async def recover():
    """Indexing interrupted by a restart can never finish, so say so."""
    async with Session() as db:
        await db.execute(update(Document).where(Document.status == "processing")
                         .values(status="failed", error="Interrupted by a server restart. Upload it again."))
        await db.commit()


async def tick():
    async with Session() as db:
        if push.configured():
            due = (await db.scalars(select(Note).where(Note.kind == "reminder", Note.done.is_(False),
                                                       Note.notified.is_(False), Note.due_at <= now()).limit(100))).all()
            for note in due:
                if await push.notify(db, note.user_id, "Chitti reminder", note.text[:200]):
                    note.notified = True
            soon = (await db.scalars(select(CalendarEvent).where(
                CalendarEvent.notified.is_(False), CalendarEvent.starts_at <= now() + timedelta(minutes=10),
                CalendarEvent.ends_at >= now()).limit(100))).all()
            for event in soon:
                if await push.notify(db, event.user_id, "Coming up", event.title):
                    event.notified = True
        for user in (await db.scalars(select(User))).all():
            days = (user.settings or {}).get("file_retention_days", 0)
            if days:
                old = await db.scalars(select(Document).where(Document.user_id == user.id,
                                                              Document.created_at < now() - timedelta(days=days)))
                for doc in old.all():
                    remove_file(user.id, doc.id)
                    await db.delete(doc)
        await db.commit()


async def run():
    while True:
        try:
            await tick()
        except Exception:
            log.exception("scheduler tick failed")
        await asyncio.sleep(30)
