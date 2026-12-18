import hashlib
import hmac
import secrets
import time
from collections import defaultdict, deque
from datetime import timedelta

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from . import mail
from .config import env, settings
from .db import get_db
from .models import AuthSession, ResetToken, User, now

COOKIE = "chitti_session"
TTL = timedelta(days=14)
router = APIRouter(prefix="/api/auth")
_hits: dict[str, deque] = defaultdict(deque)


def rate_limit(key: str, limit: int):
    """In-process sliding window. Use a shared store when running several workers."""
    q, t = _hits[key], time.monotonic()
    while q and t - q[0] > 60:
        q.popleft()
    if len(q) >= limit:
        raise HTTPException(429, "Too many requests. Please wait a minute.")
    q.append(t)


def hash_password(password: str, salt: bytes | None = None) -> str:
    salt = salt or secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1)
    return f"{salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    salt = stored.split("$")[0]
    return hmac.compare_digest(hash_password(password, bytes.fromhex(salt)), stored)


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


async def current_user(request: Request, db: AsyncSession = Depends(get_db)) -> User:
    token = request.cookies.get(COOKIE)
    row = await db.get(AuthSession, _digest(token)) if token else None
    if row:
        if row.expires_at > now():
            user = await db.get(User, row.user_id)
            if user:
                rate_limit(f"user:{user.id}", settings.rate_limit_per_minute)
                return user
    raise HTTPException(401, "Please sign in.")


class Credentials(BaseModel):
    email: str = Field(pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$", max_length=254)
    password: str = Field(min_length=10, max_length=200)


async def _start(db: AsyncSession, user: User, response: Response):
    token = secrets.token_urlsafe(32)
    db.add(AuthSession(token_hash=_digest(token), user_id=user.id, expires_at=now() + TTL))
    await db.commit()
    response.set_cookie(COOKIE, token, httponly=True, samesite="strict", secure=settings.cookie_secure,
                        max_age=int(TTL.total_seconds()), path="/")
    return {"id": user.id, "email": user.email}


@router.post("/register")
async def register(body: Credentials, response: Response, db: AsyncSession = Depends(get_db)):
    rate_limit("register", 30)  # requests arrive through the web proxy, so client IPs are not meaningful
    if not settings.allow_registration:
        raise HTTPException(403, "Registration is disabled.")
    email = body.email.lower()
    if await db.scalar(select(func.count()).select_from(User).where(User.email == email)):
        raise HTTPException(409, "That email is already registered.")
    user = User(email=email, password_hash=hash_password(body.password), settings={})
    db.add(user)
    await db.flush()
    return await _start(db, user, response)


@router.post("/login")
async def login(body: Credentials, response: Response, db: AsyncSession = Depends(get_db)):
    rate_limit(f"login:{body.email.lower()}", 10)
    user = await db.scalar(select(User).where(User.email == body.email.lower()))
    if not user or not verify_password(body.password, user.password_hash):
        raise HTTPException(401, "Wrong email or password.")
    return await _start(db, user, response)


@router.post("/logout")
async def logout(request: Request, response: Response, db: AsyncSession = Depends(get_db)):
    token = request.cookies.get(COOKIE)
    if token:
        await db.execute(delete(AuthSession).where(AuthSession.token_hash == _digest(token)))
        await db.commit()
    response.delete_cookie(COOKIE, path="/")
    return {"ok": True}


@router.get("/me")
async def me(user: User = Depends(current_user)):
    return {"id": user.id, "email": user.email}


class Forgot(BaseModel):
    email: str = Field(max_length=254)


@router.get("/options")
async def options():
    return {"password_reset": bool(mail.smtp_configured() and env("APP_URL"))}


@router.post("/forgot")
async def forgot(body: Forgot, jobs: BackgroundTasks, db: AsyncSession = Depends(get_db)):
    if not (mail.smtp_configured() and env("APP_URL")):
        raise HTTPException(503, "Password reset needs SMTP_HOST, SMTP_FROM and APP_URL on the server.")
    rate_limit(f"forgot:{body.email.lower()}", 3)
    user = await db.scalar(select(User).where(User.email == body.email.lower()))
    if user:
        token = secrets.token_urlsafe(32)
        db.add(ResetToken(token_hash=_digest(token), user_id=user.id, expires_at=now() + timedelta(minutes=30)))
        await db.commit()
        link = f"{env('APP_URL').rstrip('/')}/?reset={token}"
        jobs.add_task(mail.send, user.email, "Reset your Chitti password",
                      f"Open this link within 30 minutes to choose a new password:\n\n{link}\n")
    return {"ok": True}  # same answer whether or not the account exists


class Reset(BaseModel):
    token: str = Field(max_length=100)
    password: str = Field(min_length=10, max_length=200)


@router.post("/reset")
async def reset(body: Reset, db: AsyncSession = Depends(get_db)):
    rate_limit("reset", 30)
    row = await db.get(ResetToken, _digest(body.token))
    if not row or row.expires_at < now():
        raise HTTPException(400, "This reset link is invalid or has expired.")
    user = await db.get(User, row.user_id)
    user.password_hash = hash_password(body.password)
    await db.execute(delete(AuthSession).where(AuthSession.user_id == user.id))
    await db.execute(delete(ResetToken).where(ResetToken.user_id == user.id))
    await db.commit()
    return {"ok": True}
