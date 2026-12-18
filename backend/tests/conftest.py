import json
import os
import tempfile

_tmp = tempfile.mkdtemp()
os.environ["CHITTI_SKIP_DOTENV"] = "1"
os.environ["CHITTI_ENV_FILE"] = f"{_tmp}/.env"
os.environ["DATABASE_URL"] = os.environ.get("TEST_DATABASE_URL", f"sqlite+aiosqlite:///{_tmp}/test.db")
os.environ["UPLOAD_DIR"] = f"{_tmp}/uploads"
os.environ["RATE_LIMIT_PER_MINUTE"] = "100000"
KEYS = ["OPENAI_API_KEY", "ANTHROPIC_API_KEY", "GEMINI_API_KEY", "TAVILY_API_KEY", "BRAVE_API_KEY",
        "SEARXNG_URL", "SMTP_HOST", "OPENAI_BASE_URL", "IMAP_HOST", "GOOGLE_CLIENT_ID", "APP_URL", "VAPID_PRIVATE_KEY"]
for k in KEYS:
    os.environ.pop(k, None)

import httpx
import pytest

from app import auth, gcal, providers, web
from app.db import Base, engine
from app.main import app


@pytest.fixture(scope="session", autouse=True)
async def schema():
    async with engine.begin() as c:
        await c.run_sync(Base.metadata.drop_all)
        await c.run_sync(Base.metadata.create_all)
    yield
    await engine.dispose()


@pytest.fixture(autouse=True)
def reset(monkeypatch):
    for k in KEYS:
        monkeypatch.delenv(k, raising=False)
    auth._hits.clear()
    providers.transport = web.transport = gcal.transport = None


def new_client():
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test", headers={"X-Chitti": "1"})


_n = 0


@pytest.fixture
async def make_user():
    clients = []

    async def make():
        global _n
        _n += 1
        c = new_client()
        clients.append(c)
        r = await c.post("/api/auth/register", json={"email": f"u{_n}@example.com", "password": "correct horse 1"})
        assert r.status_code == 200, r.text
        return c

    yield make
    for c in clients:
        await c.aclose()


@pytest.fixture
async def api(make_user):
    return await make_user()


def sse_body(events):
    return "".join(f"data: {json.dumps(e)}\n\n" for e in events) + "data: [DONE]\n\n"


def openai_text(text, tokens=(5, 3)):
    return [{"choices": [{"delta": {"content": text}}]},
            {"choices": [], "usage": {"prompt_tokens": tokens[0], "completion_tokens": tokens[1]}}]


def openai_tool(name, args):
    return [{"choices": [{"delta": {"tool_calls": [{"index": 0, "id": "c1", "function": {"name": name, "arguments": json.dumps(args)}}]}}]}]


class FakeOpenAI:
    """Test double for the provider HTTP API. Records request bodies."""

    def __init__(self, *turns):
        self.turns, self.requests = list(turns), []

    def __call__(self, request):
        if request.url.path.endswith("/embeddings"):
            return httpx.Response(500)
        self.requests.append(json.loads(request.content))
        turn = self.turns.pop(0)
        if isinstance(turn, int):
            return httpx.Response(turn, json={"error": {"message": "boom"}}, headers={"retry-after": "0"})
        return httpx.Response(200, text=sse_body(turn))


@pytest.fixture
def fake_openai(monkeypatch):
    def install(*turns):
        monkeypatch.setenv("OPENAI_API_KEY", "test-key")
        monkeypatch.setenv("OPENAI_MODEL", "test-model")
        fake = FakeOpenAI(*turns)
        providers.transport = httpx.MockTransport(fake)
        return fake

    return install


def events(text):
    out = []
    for block in text.strip().split("\n\n"):
        head, data = block.split("\n", 1)
        out.append((head[7:], json.loads(data[6:])))
    return out


async def say(client, cid, content="hello", **extra):
    r = await client.post(f"/api/conversations/{cid}/chat", json={"content": content, **extra})
    assert r.status_code == 200, r.text
    return events(r.text)


async def new_conv(client, persona="1.0"):
    return (await client.post("/api/conversations", json={"persona": persona})).json()["id"]
