import uuid
from datetime import datetime, timezone

from pgvector.sqlalchemy import Vector
from sqlalchemy import JSON, Boolean, DateTime, ForeignKey, Integer, String, Text, TypeDecorator, false
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base

Embedding = JSON().with_variant(Vector(), "postgresql")


class UTCDateTime(TypeDecorator):
    """Always store and return UTC. SQLite would otherwise silently drop the offset."""
    impl = DateTime(timezone=True)
    cache_ok = True

    def process_bind_param(self, value, dialect):
        return value.astimezone(timezone.utc) if value and value.tzinfo else value

    def process_result_value(self, value, dialect):
        if value is None:
            return None
        return value.astimezone(timezone.utc) if value.tzinfo else value.replace(tzinfo=timezone.utc)


def uid() -> str:
    return uuid.uuid4().hex


def now() -> datetime:
    return datetime.now(timezone.utc)


def pk():
    return mapped_column(String(32), primary_key=True, default=uid)


def owner():
    return mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)


def stamp():
    return mapped_column(UTCDateTime, default=now)


class User(Base):
    __tablename__ = "users"
    id: Mapped[str] = pk()
    email: Mapped[str] = mapped_column(String(254), unique=True)
    password_hash: Mapped[str] = mapped_column(String(300))
    settings: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = stamp()


class AuthSession(Base):
    __tablename__ = "auth_sessions"
    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[str] = owner()
    expires_at: Mapped[datetime] = mapped_column(UTCDateTime)


class Conversation(Base):
    __tablename__ = "conversations"
    id: Mapped[str] = pk()
    user_id: Mapped[str] = owner()
    persona: Mapped[str] = mapped_column(String(8))
    title: Mapped[str] = mapped_column(String(200), default="New conversation")
    pinned: Mapped[bool] = mapped_column(Boolean, default=False)
    archived: Mapped[bool] = mapped_column(Boolean, default=False)
    summary: Mapped[str] = mapped_column(Text, default="")
    summarized_count: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = stamp()
    updated_at: Mapped[datetime] = stamp()


class Message(Base):
    __tablename__ = "messages"
    id: Mapped[str] = pk()
    conversation_id: Mapped[str] = mapped_column(ForeignKey("conversations.id", ondelete="CASCADE"), index=True)
    role: Mapped[str] = mapped_column(String(10))
    content: Mapped[str] = mapped_column(Text)
    meta: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = stamp()


class Memory(Base):
    __tablename__ = "memories"
    id: Mapped[str] = pk()
    user_id: Mapped[str] = owner()
    content: Mapped[str] = mapped_column(Text)
    category: Mapped[str] = mapped_column(String(40), default="general")
    status: Mapped[str] = mapped_column(String(10), default="active")  # active | pending
    sensitive: Mapped[bool] = mapped_column(Boolean, default=False)
    embedding: Mapped[list | None] = mapped_column(Embedding, nullable=True)
    embed_model: Mapped[str | None] = mapped_column(String(80), nullable=True)
    created_at: Mapped[datetime] = stamp()
    updated_at: Mapped[datetime] = stamp()


class Document(Base):
    __tablename__ = "documents"
    id: Mapped[str] = pk()
    user_id: Mapped[str] = owner()
    name: Mapped[str] = mapped_column(String(255))
    mime: Mapped[str] = mapped_column(String(100))
    size: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(12), default="processing")
    error: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = stamp()


class Chunk(Base):
    __tablename__ = "chunks"
    id: Mapped[str] = pk()
    document_id: Mapped[str] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"), index=True)
    ordinal: Mapped[int] = mapped_column(Integer)
    location: Mapped[str] = mapped_column(String(120))
    text: Mapped[str] = mapped_column(Text)
    embedding: Mapped[list | None] = mapped_column(Embedding, nullable=True)
    embed_model: Mapped[str | None] = mapped_column(String(80), nullable=True)


class Note(Base):
    __tablename__ = "notes"
    id: Mapped[str] = pk()
    user_id: Mapped[str] = owner()
    kind: Mapped[str] = mapped_column(String(10))  # note | reminder
    text: Mapped[str] = mapped_column(Text)
    due_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    done: Mapped[bool] = mapped_column(Boolean, default=False)
    notified: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    created_at: Mapped[datetime] = stamp()


class Task(Base):
    __tablename__ = "tasks"
    id: Mapped[str] = pk()
    user_id: Mapped[str] = owner()
    tool: Mapped[str] = mapped_column(String(40))
    args: Mapped[dict] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(String(24))
    result: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = stamp()


class Usage(Base):
    __tablename__ = "usage"
    id: Mapped[str] = pk()
    user_id: Mapped[str] = owner()
    persona: Mapped[str] = mapped_column(String(8))
    provider: Mapped[str] = mapped_column(String(20))
    model: Mapped[str] = mapped_column(String(100))
    input_tokens: Mapped[int] = mapped_column(Integer, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = stamp()


class CalendarEvent(Base):
    __tablename__ = "calendar_events"
    id: Mapped[str] = pk()
    user_id: Mapped[str] = owner()
    title: Mapped[str] = mapped_column(String(200))
    location: Mapped[str] = mapped_column(String(200), default="")
    starts_at: Mapped[datetime] = mapped_column(UTCDateTime)
    ends_at: Mapped[datetime] = mapped_column(UTCDateTime)
    notified: Mapped[bool] = mapped_column(Boolean, default=False)


class PushSubscription(Base):
    __tablename__ = "push_subscriptions"
    id: Mapped[str] = pk()
    user_id: Mapped[str] = owner()
    endpoint: Mapped[str] = mapped_column(String(1000), unique=True)
    keys: Mapped[dict] = mapped_column(JSON)


class Connection(Base):
    """A linked external account. The refresh token is encrypted."""
    __tablename__ = "connections"
    id: Mapped[str] = pk()
    user_id: Mapped[str] = owner()
    service: Mapped[str] = mapped_column(String(20))
    secret: Mapped[str] = mapped_column(Text)


class ResetToken(Base):
    __tablename__ = "reset_tokens"
    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[str] = owner()
    expires_at: Mapped[datetime] = mapped_column(UTCDateTime)
