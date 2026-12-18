"""Optional server speech (OpenAI audio API). The browser's own speech engine is the default."""
import httpx
from fastapi import APIRouter, Depends, File, Form, HTTPException, Response, UploadFile
from pydantic import BaseModel, Field

from .auth import current_user
from .config import env, settings
from .models import User
from .personas import PERSONAS, resolve_classic_behaviour
from .providers import PROVIDERS, client

router = APIRouter(prefix="/api/voice")

TONE_DIRECTIONS = {
    "question": "Use natural upward conversational inflection at the end of questions, sounding genuinely inquisitive.",
    "excited": "Deliver with bright enthusiasm and natural energy without sounding over-acted.",
    "playful": "Use expressive pitch movement, light warmth, and natural comedic timing.",
    "reassuring": "Speak softly, warmly, and empathetically, offering steady comfort and calm.",
    "explanatory": "Articulate clearly and confidently with smooth transitions between ideas.",
    "affirmation": "Deliver with composed warmth and polite assurance.",
    "neutral": "Speak naturally like a real person in live conversation, with smooth flow between sentences.",
}

MOOD_DIRECTIONS = {
    "distressed": "The user may be stressed or struggling; keep your tone gentle, reassuring, and supportive.",
    "excited": "Match the user's positive energy warmly.",
    "curious": "Sound engaged and attentive.",
    "humorous": "Keep a light, warm smile in your delivery.",
}

TONE_SPEED = {
    "question": 1.01,
    "excited": 1.04,
    "playful": 1.03,
    "reassuring": 0.95,
    "explanatory": 0.99,
    "affirmation": 1.0,
    "neutral": 1.0,
}


class VoiceError(Exception):
    pass


def configured() -> bool:
    return bool(env("OPENAI_API_KEY"))


async def _post(path: str, **kw) -> httpx.Response:
    if not configured():
        raise VoiceError("Server speech needs OPENAI_API_KEY.")
    p = PROVIDERS["openai"]
    try:
        async with client() as c:
            r = await c.post(f"{p.base()}{path}", headers=p.headers(), **kw)
            r.raise_for_status()
            return r
    except httpx.HTTPError as e:
        raise VoiceError(f"Speech service failed ({type(e).__name__}).") from e


async def transcribe(name: str, data: bytes, language: str | None) -> str:
    form = {"model": env("OPENAI_STT_MODEL", "whisper-1")}
    if language:
        form["language"] = language.split("-")[0]
    r = await _post("/audio/transcriptions", data=form, files={"file": (name, data)})
    text = r.json().get("text", "").strip()
    if not text:
        raise VoiceError("No speech was recognised.")
    return text


@router.post("/transcribe")
async def stt(file: UploadFile = File(...), language: str = Form(""), user: User = Depends(current_user)):
    data = await file.read(settings.max_upload_bytes + 1)
    if len(data) > settings.max_upload_bytes:
        raise HTTPException(413, "The recording is too large.")
    try:
        return {"text": await transcribe(file.filename or "speech.webm", data, language if language != "auto" else None)}
    except VoiceError as e:
        raise HTTPException(503, str(e)) from e


class Speech(BaseModel):
    text: str = Field(min_length=1, max_length=4096)
    persona: str = Field(pattern=r"^[12]\.0$")
    speed: float = Field(1.0, ge=0.5, le=2)
    behaviour: str = Field("", max_length=40)
    tone: str = Field("", max_length=40)
    user_mood: str = Field("", max_length=40)


def build_classic_instructions(behaviour: str | None, tone: str = "", user_mood: str = "") -> tuple[str, float, str]:
    beh = resolve_classic_behaviour(behaviour)
    v = beh["voice"]
    parts = [
        v["style"],
        TONE_DIRECTIONS.get(tone or "neutral", TONE_DIRECTIONS["neutral"]),
    ]
    if user_mood in MOOD_DIRECTIONS:
        parts.append(MOOD_DIRECTIONS[user_mood])
    parts.append("Deliver at a natural human conversational speed with smooth transitions between sentences and no robotic pauses.")
    rate = v["rate"] * TONE_SPEED.get(tone or "neutral", 1.0)
    return v["openai_voice"], rate, " ".join(parts)


@router.post("/speech")
async def tts(body: Speech, user: User = Depends(current_user)):
    model = env("OPENAI_TTS_MODEL", "gpt-4o-mini-tts")
    if body.persona == "1.0":
        selected = body.behaviour or (user.settings or {}).get("classic_behaviour")
        voice_id, rate_mult, instructions = build_classic_instructions(selected, body.tone, body.user_mood)
        speed = round(max(0.5, min(2.0, body.speed * rate_mult)), 3)
        payload = {"model": model, "input": body.text, "voice": voice_id, "speed": speed}
        if model.startswith("gpt-4o"):
            payload["instructions"] = instructions
    else:
        cfg = PERSONAS[body.persona]["voice"]
        payload = {"model": model, "input": body.text, "voice": cfg["openai_voice"], "speed": body.speed}
        if model.startswith("gpt-4o"):  # only the expressive models accept acting directions
            payload["instructions"] = cfg["style"]
    try:
        r = await _post("/audio/speech", json=payload)
    except VoiceError as e:
        raise HTTPException(503, str(e)) from e
    return Response(r.content, media_type="audio/mpeg")
