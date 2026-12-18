import json

import anyio
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import delete, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from . import tools
from .auth import current_user
from .db import Session, get_db
from .models import Conversation, Message, Task, Usage, User, now
from .personas import PERSONAS, system_prompt
from .providers import PROVIDERS, ProviderError
from .retrieval import relevant_memories, search_chunks

router = APIRouter(prefix="/api")
HISTORY_CHARS = 60_000
MAX_ROUNDS = 6


def persona_config(user: User, persona: str) -> dict:
    saved = (user.settings or {}).get("personas", {}).get(persona, {})
    provider = saved.get("provider") or next((n for n, p in PROVIDERS.items() if p.configured()), "openai")
    p = PROVIDERS.get(provider, PROVIDERS["openai"])
    return {"provider": p.name, "model": saved.get("model") or p.default_model(),
            "temperature": saved.get("temperature"), "max_tokens": saved.get("max_tokens") or 4096,
            "fallback_provider": saved.get("fallback_provider") or "", "fallback_model": saved.get("fallback_model") or ""}


async def owned(db: AsyncSession, user: User, conversation_id: str) -> Conversation:
    c = await db.get(Conversation, conversation_id)
    if not c or c.user_id != user.id:
        raise HTTPException(404, "Conversation not found.")
    return c


def conv_out(c: Conversation):
    return {"id": c.id, "persona": c.persona, "title": c.title, "pinned": c.pinned, "archived": c.archived,
            "updated_at": c.updated_at.isoformat()}


def msg_out(m: Message):
    return {"id": m.id, "role": m.role, "content": m.content, "meta": m.meta, "created_at": m.created_at.isoformat()}


async def messages_of(db: AsyncSession, conversation_id: str) -> list[Message]:
    return list((await db.scalars(select(Message).where(Message.conversation_id == conversation_id)
                                  .order_by(Message.created_at, Message.id))).all())


class NewConversation(BaseModel):
    persona: str = Field(pattern=r"^[12]\.0$")


@router.post("/conversations")
async def create(body: NewConversation, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    c = Conversation(user_id=user.id, persona=body.persona)
    db.add(c)
    await db.commit()
    return conv_out(c)


@router.get("/conversations")
async def listing(persona: str, q: str = "", archived: bool = False,
                  user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    stmt = select(Conversation).where(Conversation.user_id == user.id, Conversation.persona == persona,
                                      Conversation.archived == archived)
    if q:
        hit = select(Message.conversation_id).where(Message.content.icontains(q, autoescape=True))
        stmt = stmt.where(or_(Conversation.title.icontains(q, autoescape=True), Conversation.id.in_(hit)))
    rows = await db.scalars(stmt.order_by(Conversation.pinned.desc(), Conversation.updated_at.desc()).limit(200))
    return [conv_out(c) for c in rows]


class Patch(BaseModel):
    title: str | None = Field(None, min_length=1, max_length=200)
    pinned: bool | None = None
    archived: bool | None = None


@router.patch("/conversations/{cid}")
async def patch(cid: str, body: Patch, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    c = await owned(db, user, cid)
    for k, v in body.model_dump(exclude_none=True).items():
        setattr(c, k, v)
    await db.commit()
    return conv_out(c)


@router.delete("/conversations/{cid}")
async def remove(cid: str, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    await db.delete(await owned(db, user, cid))
    await db.commit()
    return {"ok": True}


@router.get("/conversations/{cid}/messages")
async def history(cid: str, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    await owned(db, user, cid)
    return [msg_out(m) for m in await messages_of(db, cid)]


async def summarize(provider, model, previous: str, old: list[Message]) -> str:
    text = "\n".join(f"{m.role}: {m.content[:2000]}" for m in old)
    out = ""
    async for kind, value in provider.stream(
            model, "Summarize the conversation for later context. Keep facts, decisions and open tasks. Be concise.",
            [{"role": "user", "content": f"Earlier summary:\n{previous}\n\nNew messages:\n{text}"}], [], None, 800):
        if kind == "text":
            out += value
    return out


class ChatRequest(BaseModel):
    content: str = Field("", max_length=30_000)
    regenerate: bool = False
    edit_message_id: str | None = None
    document_ids: list[str] = Field(default_factory=list, max_length=20)
    timezone: str = Field("UTC", max_length=60)
    spoken: bool = False  # the reply will be read aloud


@router.post("/conversations/{cid}/chat")
async def chat(cid: str, body: ChatRequest, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    conv = await owned(db, user, cid)
    cfg = persona_config(user, conv.persona)
    msgs = await messages_of(db, cid)

    if body.edit_message_id or body.regenerate:
        if body.edit_message_id:
            idx = next((i for i, m in enumerate(msgs) if m.id == body.edit_message_id and m.role == "user"), None)
        else:
            idx = next((i for i in range(len(msgs) - 1, -1, -1) if msgs[i].role == "user"), None)
        if idx is None:
            raise HTTPException(400, "Nothing to regenerate.")
        content = body.content.strip() or msgs[idx].content
        await db.execute(delete(Message).where(Message.id.in_([m.id for m in msgs[idx:]])))
        msgs = msgs[:idx]
        if conv.summarized_count > len(msgs):
            conv.summary, conv.summarized_count = "", 0
    else:
        content = body.content.strip()
    if not content:
        raise HTTPException(400, "Message is empty.")

    user_msg = Message(conversation_id=cid, role="user", content=content, meta={"document_ids": body.document_ids})
    db.add(user_msg)
    if conv.title == "New conversation":
        conv.title = content[:60]
    conv.updated_at = now()
    await db.commit()
    return StreamingResponse(run(user.id, cid, cfg, [*msgs, user_msg], body), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no"})


def sse(event: str, data) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


async def run(user_id: str, cid: str, cfg: dict, msgs: list[Message], body: ChatRequest):
    """Own DB session: the stream outlives the request scope."""
    async with Session() as db:
        user = await db.get(User, user_id)
        conv = await db.get(Conversation, cid)
        query = msgs[-1].content
        ctx = {"sources": [], "documents": []}
        text, used_tokens = "", [0, 0]
        provider, model = PROVIDERS[cfg["provider"]], cfg["model"]
        saved = False

        async def persist(partial: bool):
            nonlocal saved
            if saved or not (text or ctx["sources"]):
                return None
            saved = True
            m = Message(conversation_id=cid, role="assistant", content=text, meta={
                "provider": provider.name, "model": model, "stopped": partial,
                "sources": list({s["url"]: s for s in ctx["sources"]}.values()),
                "documents": list({(d["name"], d["location"]): d for d in ctx["documents"]}.values())})
            db.add(m)
            if any(used_tokens):
                db.add(Usage(user_id=user_id, persona=conv.persona, provider=provider.name, model=model,
                             input_tokens=used_tokens[0], output_tokens=used_tokens[1]))
            await db.commit()
            return m

        try:
            if not provider.configured():
                raise ProviderError(f"{provider.name} is not connected. Set {provider.key_var} on the server.")
            if not model:
                raise ProviderError(f"No model selected for Chitti {conv.persona}. Choose one in Settings.")
            yield sse("state", {"state": "THINKING"})
            prefs = user.settings or {}
            linked = await tools.accounts(db, user)

            # Short-term context, with older turns folded into a stored summary.
            recent = msgs[conv.summarized_count:]
            if sum(len(m.content) for m in recent) > HISTORY_CHARS and len(recent) > 8:
                old = recent[:-6]
                conv.summary = await summarize(provider, model, conv.summary, old)
                conv.summarized_count += len(old)
                await db.commit()
                recent = recent[-6:]

            classic_behaviour = prefs.get("classic_behaviour") if conv.persona == "1.0" else None
            system = system_prompt(conv.persona, body.spoken, behaviour=classic_behaviour) + f"\nCurrent time (UTC): {now().isoformat(timespec='minutes')}. User timezone: {body.timezone}."
            if prefs.get("memory_enabled", True):
                memories = await relevant_memories(db, user_id, query)
                if memories:
                    system += "\nUser-approved memories:\n" + "\n".join(f"- {m.content}" for m in memories)
            if conv.summary:
                system += f"\nSummary of earlier messages:\n{conv.summary}"

            history = [{"role": m.role, "content": m.content} for m in recent if m.content]
            if body.document_ids:
                yield sse("state", {"state": "READING_FILE"})
                hits = await search_chunks(db, user_id, query, body.document_ids, limit=10)
                if not hits:  # "summarize this" shares no words with the file, so take its opening passages
                    hits = await first_chunks(db, user_id, body.document_ids)
                ctx["documents"].extend({"name": n, "location": c.location} for n, c in hits)
                attached = "\n".join(tools.untrusted(f"{n}, {c.location}", c.text) for n, c in hits)
                history[-1]["content"] += "\n\nPassages from attached files (partial; use search_documents for more):\n" + attached

            for _ in range(MAX_ROUNDS):
                calls = []
                attempts = [(provider, model)]
                fb = PROVIDERS.get(cfg["fallback_provider"])
                if fb and fb.configured() and (cfg["fallback_model"] or fb.default_model()) and fb is not provider:
                    attempts.append((fb, cfg["fallback_model"] or fb.default_model()))
                round_text = ""
                for i, (p, mdl) in enumerate(attempts):
                    try:
                        async for kind, value in p.stream(mdl, system, history, tools.available(prefs, linked),
                                                          cfg["temperature"], cfg["max_tokens"]):
                            if kind == "text":
                                round_text += value
                                text += value
                                yield sse("delta", {"text": value})
                            elif kind == "tool_call":
                                calls.append(value)
                            else:
                                used_tokens[0] += value[0]
                                used_tokens[1] += value[1]
                        provider, model = p, mdl
                        break
                    except ProviderError as e:
                        if round_text or calls or i == len(attempts) - 1:
                            raise
                        yield sse("notice", {"message": f"{e} Switching to {attempts[i + 1][0].name}."})
                        history = [_portable(h) for h in history]
                if not calls:
                    break
                history.append({"role": "assistant", "content": round_text, "tool_calls": calls})
                for call in calls:
                    spec = tools.TOOLS.get(call["name"])
                    if not spec or call["name"] not in {t["name"] for t in tools.available(prefs, linked)}:
                        result = "Failed: that tool is not available."
                    else:
                        task = Task(user_id=user_id, tool=call["name"], args=call["args"], status="running")
                        if spec["confirm"]:
                            task.status, result = "awaiting_confirmation", "awaiting confirmation"
                            db.add(task)
                            await db.commit()
                        else:
                            yield sse("state", {"state": spec["state"]})
                            yield sse("tool", {"name": call["name"], "status": "running"})
                            result = await tools.execute(db, user, task, ctx)
                        yield sse("tool", {"name": call["name"], "status": task.status, "task_id": task.id})
                    history.append({"role": "tool", "id": call["id"], "name": call["name"], "content": result})
                yield sse("state", {"state": "THINKING"})
            message = await persist(False)
            if message is None:
                raise ProviderError("The model returned an empty reply. Try again.")
            yield sse("done", {"message": msg_out(message)})
        except ProviderError as e:
            await persist(True)
            yield sse("error", {"message": str(e)})
        except Exception:
            await db.rollback()
            yield sse("error", {"message": "Something went wrong while generating the reply."})
            raise
        finally:
            # The client pressed Stop or disconnected: keep what was already generated.
            if not saved and text:
                with anyio.CancelScope(shield=True):
                    await persist(True)


def _portable(entry: dict) -> dict:
    if entry.get("tool_calls"):
        return {**entry, "tool_calls": [{k: v for k, v in t.items() if k != "raw"} for t in entry["tool_calls"]]}
    return entry


async def first_chunks(db: AsyncSession, user_id: str, ids: list[str]):
    from .models import Chunk, Document
    stmt = (select(Document.name, Chunk).join(Chunk, Chunk.document_id == Document.id)
            .where(Document.user_id == user_id, Document.id.in_(ids), Document.status == "ready")
            .order_by(Chunk.ordinal).limit(12))
    return [(n, c) for n, c in (await db.execute(stmt)).all()]
