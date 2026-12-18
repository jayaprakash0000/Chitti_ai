import asyncio
import shutil
from datetime import datetime

from fastapi import APIRouter, BackgroundTasks, Depends, File, HTTPException, Response, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from . import files, tools, voice, web
from .auth import COOKIE, current_user, verify_password
from .chat import conv_out, messages_of, msg_out, persona_config
from .config import env, save_env_var, settings
from .db import get_db
from .indexing import index_document, remove_file
from .models import CalendarEvent, Conversation, Document, Memory, Note, Task, Usage, User, now
from .personas import CLASSIC_BEHAVIOURS, DEFAULT_CLASSIC_BEHAVIOUR, PERSONAS, classic_behaviour_options
from .providers import PROVIDERS, ProviderError, embed

router = APIRouter(prefix="/api")


def row(o, *fields):
    out = {}
    for f in fields:
        v = getattr(o, f)
        out[f] = v.isoformat() if isinstance(v, datetime) else v
    return out


async def mine(db, model, user, item_id):
    item = await db.get(model, item_id)
    if not item or item.user_id != user.id:
        raise HTTPException(404, "Not found.")
    return item


# ---- providers, settings, dashboard ----

def _mask_key(value: str) -> str:
    if not value:
        return ""
    return f"••••{value[-4:]}" if len(value) >= 8 else "••••"


@router.get("/providers")
async def providers(user: User = Depends(current_user)):
    return {
        n: {
            "configured": p.configured(),
            "key_var": p.key_var,
            "default_model": p.default_model(),
            "masked": _mask_key(p.key()),
            **({"base_url": env("OPENAI_BASE_URL")} if n == "openai" else {}),
        }
        for n, p in PROVIDERS.items()
    }


class ApiKeyIn(BaseModel):
    provider: str = Field(pattern=r"^(openai|anthropic|gemini)$")
    api_key: str = Field(min_length=4, max_length=500)
    base_url: str | None = Field(None, max_length=500)


@router.put("/providers/keys")
async def save_provider_key(body: ApiKeyIn, user: User = Depends(current_user)):
    p = PROVIDERS[body.provider]
    key = body.api_key.strip()
    if not key:
        raise HTTPException(400, "API key cannot be empty.")
    if body.provider == "openai" and body.base_url is not None:
        url = body.base_url.strip()
        if url and not url.startswith(("http://", "https://")):
            raise HTTPException(400, "Base URL must start with http:// or https://")
        save_env_var("OPENAI_BASE_URL", url)
    save_env_var(p.key_var, key)
    return {"ok": True, "provider": body.provider, "configured": p.configured(), "masked": _mask_key(p.key())}


@router.delete("/providers/keys/{name}")
async def remove_provider_key(name: str, user: User = Depends(current_user)):
    p = PROVIDERS.get(name)
    if not p:
        raise HTTPException(404, "Unknown provider.")
    save_env_var(p.key_var, "")
    if name == "openai":
        save_env_var("OPENAI_BASE_URL", "")
    return {"ok": True, "provider": name, "configured": False, "masked": ""}


@router.get("/providers/{name}/models")
async def models(name: str, user: User = Depends(current_user)):
    p = PROVIDERS.get(name)
    if not p:
        raise HTTPException(404, "Unknown provider.")
    if not p.configured():
        raise HTTPException(409, f"Set {p.key_var} on the server to list models.")
    try:
        return await p.models()
    except ProviderError as e:
        raise HTTPException(502, str(e)) from e


class PersonaSettings(BaseModel):
    provider: str = Field("", pattern=r"^(|openai|anthropic|gemini)$")
    model: str = Field("", max_length=100, pattern=r"^[\w.\-:/]*$")
    temperature: float | None = Field(None, ge=0, le=2)
    max_tokens: int = Field(4096, ge=64, le=64000)
    fallback_provider: str = Field("", pattern=r"^(|openai|anthropic|gemini)$")
    fallback_model: str = Field("", max_length=100, pattern=r"^[\w.\-:/]*$")
    voice_name: str = Field("", max_length=200)
    rate: float = Field(1.0, ge=0.5, le=2)
    pitch: float = Field(1.0, ge=0, le=2)


class Preferences(BaseModel):
    personas: dict[str, PersonaSettings] | None = None
    classic_behaviour: str | None = Field(
        None, pattern=r"^(classic_gentleman|friendly_companion|professional_assistant|playful_companion|calm_mentor)$"
    )
    language: str | None = Field(None, pattern=r"^(auto|en-IN|en-US|te-IN|hi-IN|ta-IN)$")
    volume: float | None = Field(None, ge=0, le=1)
    autoplay: bool | None = None
    voice_engine: str | None = Field(None, pattern=r"^(browser|server)$")
    memory_enabled: bool | None = None
    memory_auto_save: bool | None = None
    web_enabled: bool | None = None
    cinematic: bool | None = None
    transition_seconds: float | None = Field(None, ge=1.5, le=8)
    reduced_motion: bool | None = None
    file_retention_days: int | None = Field(None, ge=0, le=3650)


def settings_out(user: User):
    saved = user.settings or {}
    base = {"classic_behaviour": DEFAULT_CLASSIC_BEHAVIOUR, "language": "auto", "volume": 1.0, "autoplay": True,
            "voice_engine": "browser", "memory_enabled": True, "memory_auto_save": False, "web_enabled": True,
            "cinematic": True, "transition_seconds": 3.5, "reduced_motion": False, "file_retention_days": 0}
    base.update({k: v for k, v in saved.items() if k not in ("personas", "classic_behaviours")})
    if base["classic_behaviour"] not in CLASSIC_BEHAVIOURS:
        base["classic_behaviour"] = DEFAULT_CLASSIC_BEHAVIOUR
    base["classic_behaviours"] = classic_behaviour_options()
    base["personas"] = {}
    for key, persona in PERSONAS.items():
        v = persona["voice"]
        stored = saved.get("personas", {}).get(key, {})
        base["personas"][key] = {**PersonaSettings(rate=v["rate"], pitch=v["pitch"]).model_dump(), **stored,
                                 **{k: persona_config(user, key)[k] for k in ("provider", "model")}}
    return base


@router.get("/settings")
async def get_settings(user: User = Depends(current_user)):
    return settings_out(user)


@router.put("/settings")
async def put_settings(body: Preferences, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    data = body.model_dump(exclude_none=True)
    if body.personas:
        if set(body.personas) - set(PERSONAS):
            raise HTTPException(400, "Unknown personality.")
        data["personas"] = {**(user.settings or {}).get("personas", {}),
                            **{k: v.model_dump() for k, v in body.personas.items()}}
    user.settings = {**(user.settings or {}), **data}
    await db.commit()
    return settings_out(user)


@router.get("/dashboard")
async def dashboard(persona: str = "1.0", user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    cfg = persona_config(user, persona)

    async def count(model, *where):
        return await db.scalar(select(func.count()).select_from(model).where(model.user_id == user.id, *where))

    usage = (await db.execute(select(Usage.provider, Usage.model, func.sum(Usage.input_tokens), func.sum(Usage.output_tokens))
                              .where(Usage.user_id == user.id).group_by(Usage.provider, Usage.model))).all()
    recent = await db.scalars(select(Conversation).where(Conversation.user_id == user.id)
                              .order_by(Conversation.updated_at.desc()).limit(5))
    return {
        "persona": persona, "provider": cfg["provider"], "model": cfg["model"],
        "provider_connected": PROVIDERS[cfg["provider"]].configured(),
        "services": {"web_search": web.search_provider(), "email": tools.email_configured(),
                     "server_voice": voice.configured()},
        "usage": [{"provider": p, "model": m, "input_tokens": i, "output_tokens": o} for p, m, i, o in usage],
        "recent": [conv_out(c) for c in recent],
        "counts": {"memories": await count(Memory, Memory.status == "active"),
                   "pending_memories": await count(Memory, Memory.status == "pending"),
                   "documents": await count(Document),
                   "waiting_tasks": await count(Task, Task.status == "awaiting_confirmation")},
    }


# ---- memory ----

MEMORY_FIELDS = ("id", "content", "category", "status", "sensitive", "created_at", "updated_at")


class MemoryIn(BaseModel):
    content: str = Field(min_length=1, max_length=1000)
    category: str = Field("general", max_length=40)
    sensitive: bool = False
    consent: bool = False


async def embed_into(m: Memory):
    vec = await embed([m.content])
    m.embedding, m.embed_model = (vec[0][0], vec[1]) if vec else (None, None)


@router.get("/memories")
async def memories(user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    rows = await db.scalars(select(Memory).where(Memory.user_id == user.id).order_by(Memory.updated_at.desc()))
    return [row(m, *MEMORY_FIELDS) for m in rows]


@router.post("/memories")
async def add_memory(body: MemoryIn, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    if body.sensitive and not body.consent:
        raise HTTPException(400, "Saving sensitive information needs your explicit consent.")
    m = Memory(user_id=user.id, content=body.content, category=body.category, sensitive=body.sensitive)
    await embed_into(m)
    db.add(m)
    await db.commit()
    return row(m, *MEMORY_FIELDS)


@router.put("/memories/{mid}")
async def edit_memory(mid: str, body: MemoryIn, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    m = await mine(db, Memory, user, mid)
    if body.sensitive and not body.consent:
        raise HTTPException(400, "Saving sensitive information needs your explicit consent.")
    m.content, m.category, m.sensitive, m.updated_at = body.content, body.category, body.sensitive, now()
    await embed_into(m)
    await db.commit()
    return row(m, *MEMORY_FIELDS)


class SummaryIn(BaseModel):
    persona: str = Field("1.0", pattern=r"^[12]\.0$")


@router.post("/memories/summary")
async def summarize_memories(body: SummaryIn, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    """A read-only overview written by the model; nothing new is stored."""
    cfg = persona_config(user, body.persona)
    provider = PROVIDERS[cfg["provider"]]
    if not provider.configured() or not cfg["model"]:
        raise HTTPException(409, "Configure a provider and model first.")
    rows = (await db.scalars(select(Memory).where(Memory.user_id == user.id, Memory.status == "active",
                                                  Memory.sensitive.is_(False)))).all()
    if not rows:
        return {"summary": "Nothing to summarize yet."}
    out = ""
    try:
        async for kind, value in provider.stream(
                cfg["model"], "Summarize these saved facts about the user, grouped by theme. Add nothing that is not listed.",
                [{"role": "user", "content": "\n".join(f"- {m.content}" for m in rows)[:20000]}], [], None, 1000):
            if kind == "text":
                out += value
    except ProviderError as e:
        raise HTTPException(502, str(e)) from e
    return {"summary": out}


@router.post("/memories/{mid}/approve")
async def approve_memory(mid: str, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    m = await mine(db, Memory, user, mid)
    m.status, m.updated_at = "active", now()
    await db.commit()
    return row(m, *MEMORY_FIELDS)


@router.delete("/memories/{mid}")
async def forget(mid: str, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    await db.delete(await mine(db, Memory, user, mid))
    # A rolling conversation summary could still contain the deleted fact, so rebuild them from messages.
    for c in await db.scalars(select(Conversation).where(Conversation.user_id == user.id)):
        c.summary, c.summarized_count = "", 0
    await db.commit()
    return {"ok": True}


# ---- documents ----

DOC_FIELDS = ("id", "name", "mime", "size", "status", "error", "created_at")


@router.get("/documents")
async def documents(user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    rows = await db.scalars(select(Document).where(Document.user_id == user.id).order_by(Document.created_at.desc()))
    return [row(d, *DOC_FIELDS) for d in rows]


@router.post("/documents")
async def upload(jobs: BackgroundTasks, file: UploadFile = File(...), user: User = Depends(current_user),
                 db: AsyncSession = Depends(get_db)):
    data = await file.read(settings.max_upload_bytes + 1)
    if len(data) > settings.max_upload_bytes:
        raise HTTPException(413, "The file is too large.")
    name = (file.filename or "file").replace("\\", "/").split("/")[-1][:255]
    try:
        ext = await asyncio.to_thread(files.validate, name, data)
    except files.ExtractionError as e:
        raise HTTPException(415, str(e)) from e
    doc = Document(user_id=user.id, name=name, mime=files.TYPES[ext], size=len(data))
    db.add(doc)
    await db.flush()
    folder = settings.upload_dir / user.id
    folder.mkdir(parents=True, exist_ok=True)
    (folder / doc.id).write_bytes(data)  # the client file name is never used as a path
    await db.commit()
    jobs.add_task(index_document, doc.id, ext)
    return row(doc, *DOC_FIELDS)


@router.get("/documents/{did}/audio")
async def audio(did: str, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    doc = await mine(db, Document, user, did)
    path = settings.upload_dir / user.id / doc.id
    if not doc.mime.startswith("audio/") or not path.is_file():
        raise HTTPException(404, "No audio for this file.")
    return FileResponse(path, media_type=doc.mime)


@router.get("/documents/{did}/download")
async def download(did: str, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    doc = await mine(db, Document, user, did)
    path = settings.upload_dir / user.id / doc.id
    if not path.is_file():
        raise HTTPException(404, "The stored file is missing.")
    return FileResponse(path, filename=doc.name, media_type="application/octet-stream",
                        headers={"X-Content-Type-Options": "nosniff"})


@router.delete("/documents/{did}")
async def delete_doc(did: str, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    doc = await mine(db, Document, user, did)
    remove_file(user.id, doc.id)
    await db.delete(doc)
    await db.commit()
    return {"ok": True}


# ---- tasks, notes, reminders ----

TASK_FIELDS = ("id", "tool", "args", "status", "result", "created_at")


@router.get("/tasks")
async def tasks(user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    rows = await db.scalars(select(Task).where(Task.user_id == user.id).order_by(Task.created_at.desc()).limit(100))
    return [row(t, *TASK_FIELDS) for t in rows]


class Decision(BaseModel):
    approve: bool


@router.post("/tasks/{tid}/decision")
async def decide(tid: str, body: Decision, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    task = await db.scalar(select(Task).where(Task.id == tid, Task.user_id == user.id).with_for_update())
    if not task:
        raise HTTPException(404, "Not found.")
    if task.status != "awaiting_confirmation":
        raise HTTPException(409, "This task was already handled.")
    if not body.approve:
        task.status, task.result = "cancelled", "Cancelled by user."
        await db.commit()
    else:
        task.status = "running"
        await db.commit()
        await tools.execute(db, user, task, {"sources": [], "documents": []})
    return row(task, *TASK_FIELDS)


NOTE_FIELDS = ("id", "kind", "text", "due_at", "done", "created_at")


@router.get("/notes")
async def notes(user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    rows = await db.scalars(select(Note).where(Note.user_id == user.id).order_by(Note.created_at.desc()).limit(200))
    return [row(n, *NOTE_FIELDS) for n in rows]


@router.post("/notes/{nid}/done")
async def note_done(nid: str, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    n = await mine(db, Note, user, nid)
    n.done = True
    await db.commit()
    return {"ok": True}


@router.delete("/notes/{nid}")
async def note_delete(nid: str, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    await db.delete(await mine(db, Note, user, nid))
    await db.commit()
    return {"ok": True}


# ---- privacy: export and account deletion ----

@router.get("/account/export")
async def export(user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    async def all_of(model):
        return (await db.scalars(select(model).where(model.user_id == user.id))).all()

    conversations = [{**conv_out(c), "messages": [msg_out(m) for m in await messages_of(db, c.id)]}
                     for c in await all_of(Conversation)]
    return {"email": user.email, "settings": user.settings, "conversations": conversations,
            "memories": [row(m, *MEMORY_FIELDS) for m in await all_of(Memory)],
            "documents": [row(d, *DOC_FIELDS) for d in await all_of(Document)],
            "notes": [row(n, *NOTE_FIELDS) for n in await all_of(Note)],
            "calendar": [row(e, "title", "location", "starts_at", "ends_at") for e in await all_of(CalendarEvent)],
            "tasks": [row(t, *TASK_FIELDS) for t in await all_of(Task)]}


class Password(BaseModel):
    password: str = Field(max_length=200)


@router.post("/account/delete")
async def delete_account(body: Password, response: Response, user: User = Depends(current_user),
                         db: AsyncSession = Depends(get_db)):
    if not verify_password(body.password, user.password_hash):
        raise HTTPException(403, "Wrong password.")
    shutil.rmtree(settings.upload_dir / user.id, ignore_errors=True)
    await db.execute(delete(User).where(User.id == user.id))
    await db.commit()
    response.delete_cookie(COOKIE, path="/")
    return {"ok": True}
