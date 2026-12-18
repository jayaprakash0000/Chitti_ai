"""Web Push (VAPID), so reminders arrive while the app is closed."""
import asyncio
import json
from urllib.parse import urlparse

from pywebpush import WebPushException, webpush
from sqlalchemy import select

from .config import env
from .models import PushSubscription

# Only real browser push services, so a subscription cannot point the server at an internal address.
HOSTS = ("fcm.googleapis.com", "updates.push.services.mozilla.com", ".push.apple.com", ".notify.windows.com")


def configured() -> bool:
    return bool(env("VAPID_PRIVATE_KEY") and env("VAPID_PUBLIC_KEY"))


def valid_endpoint(url: str) -> bool:
    p = urlparse(url)
    host = p.hostname or ""
    return p.scheme == "https" and any(host == h or (h.startswith(".") and host.endswith(h)) for h in HOSTS)


async def notify(db, user_id: str, title: str, body: str) -> bool:
    """True if at least one push service accepted the message."""
    delivered = False
    for sub in (await db.scalars(select(PushSubscription).where(PushSubscription.user_id == user_id))).all():
        try:
            await asyncio.to_thread(
                webpush, subscription_info={"endpoint": sub.endpoint, "keys": sub.keys},
                data=json.dumps({"title": title, "body": body}), vapid_private_key=env("VAPID_PRIVATE_KEY"),
                vapid_claims={"sub": env("VAPID_SUBJECT", "mailto:admin@example.com")}, timeout=10)
            delivered = True
        except WebPushException as e:
            if e.response is not None and e.response.status_code in (404, 410):
                await db.delete(sub)
        except Exception:  # network trouble: try again on the next tick
            pass
    return delivered
