import asyncio

from . import files, voice
from .config import settings
from .db import Session
from .models import Chunk, Document
from .providers import embed


def remove_file(user_id: str, document_id: str):
    (settings.upload_dir / user_id / document_id).unlink(missing_ok=True)


async def index_document(document_id: str, ext: str):
    async with Session() as db:
        doc = await db.get(Document, document_id)
        if not doc:
            return
        try:
            data = (settings.upload_dir / doc.user_id / doc.id).read_bytes()
            if ext in files.AUDIO:
                parts = [("transcript", await voice.transcribe(doc.name, data, None))]
            else:
                parts = await asyncio.to_thread(files.extract, ext, data)
            pieces = files.chunk(parts)
            vectors = await embed([t for _, t in pieces])
            for i, (loc, text) in enumerate(pieces):
                db.add(Chunk(document_id=doc.id, ordinal=i, location=loc, text=text,
                             embedding=vectors[0][i] if vectors else None, embed_model=vectors[1] if vectors else None))
            doc.status = "ready"
        except (files.ExtractionError, voice.VoiceError) as e:
            doc.status, doc.error = "failed", str(e)
        except Exception as e:
            await db.rollback()
            doc = await db.get(Document, document_id)
            if not doc:  # deleted while processing
                return
            doc.status, doc.error = "failed", f"Processing failed ({type(e).__name__})."
        await db.commit()
