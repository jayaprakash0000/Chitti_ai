import math
import re

from pgvector.sqlalchemy import Vector
from sqlalchemy import select, type_coerce
from sqlalchemy.ext.asyncio import AsyncSession

from .models import Chunk, Document, Memory
from .providers import embed

STOP = set("a an the and or of to in is are was were be it this that my your i you me on for with what how do does".split())


def words(text: str) -> set[str]:
    # \w plus Indic combining marks, so Telugu, Hindi and Tamil words stay whole.
    return {w for w in re.findall(r"[\wऀ-ൿ]+", text.lower()) if w not in STOP and len(w) > 1}


def cosine(a, b) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    norm = math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(y * y for y in b))
    return dot / norm if norm else 0.0


async def _rank(db: AsyncSession, model, query: str, filters: list, text_attr: str, limit: int):
    """Hybrid: vector similarity (pgvector on Postgres) plus keyword overlap."""
    q_words = words(query)
    embedded = await embed([query])
    vec, name = (embedded[0][0], embedded[1]) if embedded else (None, None)
    semantic: dict[str, float] = {}
    if vec is not None and db.bind.dialect.name == "postgresql":
        dist = type_coerce(model.embedding, Vector).cosine_distance(vec)
        stmt = select(model.id, dist).where(*filters, model.embed_model == name).order_by(dist).limit(limit * 4)
        semantic = {i: 1 - d for i, d in (await db.execute(stmt)).all()}
    rows = (await db.scalars(select(model).where(*filters))).all()
    scored = []
    for row in rows:
        sim = semantic.get(row.id, 0.0)
        if vec is not None and db.bind.dialect.name != "postgresql" and row.embed_model == name and row.embedding is not None:
            sim = cosine(vec, row.embedding)
        overlap = len(q_words & words(getattr(row, text_attr))) / max(len(q_words), 1)
        score = overlap + (sim if sim > 0.3 else 0)
        if score > 0:
            scored.append((score, row))
    scored.sort(key=lambda s: s[0], reverse=True)
    return [r for _, r in scored[:limit]]


async def relevant_memories(db: AsyncSession, user_id: str, query: str, limit: int = 8):
    active = [Memory.user_id == user_id, Memory.status == "active"]
    hits = await _rank(db, Memory, query, active, "content", limit)
    # Standing preferences apply to every conversation, whatever the wording of the question.
    prefs = (await db.scalars(select(Memory).where(*active, Memory.category == "preference").limit(10))).all()
    return list({m.id: m for m in [*prefs, *hits]}.values())


async def search_chunks(db: AsyncSession, user_id: str, query: str, document_ids: list[str] | None = None, limit: int = 6):
    docs = select(Document.id).where(Document.user_id == user_id, Document.status == "ready")
    if document_ids:
        docs = docs.where(Document.id.in_(document_ids))
    hits = await _rank(db, Chunk, query, [Chunk.document_id.in_(docs)], "text", limit)
    names = dict((await db.execute(select(Document.id, Document.name).where(Document.user_id == user_id))).all())
    return [(names[h.document_id], h) for h in hits]
