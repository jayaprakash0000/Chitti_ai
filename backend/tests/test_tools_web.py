import httpx
import pytest
from conftest import new_conv, openai_text, openai_tool, say

from app import mail, web


async def test_search_returns_real_sources(api, fake_openai, monkeypatch):
    fake_openai(openai_tool("web_search", {"query": "mars"}), openai_text("Found it."))
    monkeypatch.setenv("TAVILY_API_KEY", "k")
    web.transport = httpx.MockTransport(lambda r: httpx.Response(200, json={"results": [
        {"title": "Mars", "url": "https://example.org/mars", "content": "red", "published_date": "2026-01-02"}]}))
    out = await say(api, await new_conv(api, "2.0"), "research mars")
    assert ("state", {"state": "SEARCHING"}) in out
    assert out[-1][1]["message"]["meta"]["sources"][0]["url"] == "https://example.org/mars"


async def test_search_outage_is_reported(api, fake_openai, monkeypatch):
    fake = fake_openai(openai_tool("web_search", {"query": "mars"}), openai_text("Search failed."))
    monkeypatch.setenv("TAVILY_API_KEY", "k")
    web.transport = httpx.MockTransport(lambda r: httpx.Response(503))
    out = await say(api, await new_conv(api), "research mars")
    assert any(e == "tool" and d["status"] == "failed" for e, d in out)
    assert fake.requests[1]["messages"][-1]["content"].startswith("Failed:")


async def test_unconfigured_search_is_not_offered(api, fake_openai):
    fake = fake_openai(openai_text("x"))
    await say(api, await new_conv(api))
    names = {t["function"]["name"] for t in fake.requests[0]["tools"]}
    assert "web_search" not in names and "send_email" not in names


@pytest.mark.parametrize("url", ["http://127.0.0.1/", "http://169.254.169.254/latest", "http://10.0.0.1/", "file:///etc/passwd",
                                 "http://[::1]/", "http://localhost/", "http://example.com:22/"])
async def test_ssrf_blocked(url):
    with pytest.raises(web.WebError):
        await web.fetch_page(url)


async def test_email_requires_confirmation(api, fake_openai, monkeypatch):
    monkeypatch.setenv("SMTP_HOST", "smtp.invalid")
    monkeypatch.setenv("SMTP_FROM", "c@example.com")
    monkeypatch.setenv("EMAIL_ALLOWED_USERS", (await api.get("/api/auth/me")).json()["email"])
    sent = []

    class FakeSMTP:
        def __init__(self, *a, **k): pass
        def __enter__(self): return self
        def __exit__(self, *a): pass
        def starttls(self): pass
        def send_message(self, m): sent.append(m["To"])

    monkeypatch.setattr(mail.smtplib, "SMTP", FakeSMTP)
    args = {"to": "friend@example.com", "subject": "Hi", "body": "Hello"}
    fake_openai(openai_tool("send_email", args), openai_text("Please approve."))
    await say(api, await new_conv(api), "email my friend")
    task = (await api.get("/api/tasks")).json()[0]
    assert task["status"] == "awaiting_confirmation" and sent == []
    done = await api.post(f"/api/tasks/{task['id']}/decision", json={"approve": True})
    assert done.json()["status"] == "completed" and sent == ["friend@example.com"]
    again = await api.post(f"/api/tasks/{task['id']}/decision", json={"approve": True})
    assert again.status_code == 409 and len(sent) == 1


async def test_reminder_and_note(api, fake_openai):
    fake_openai(openai_tool("create_reminder", {"text": "study", "due_at": "2030-01-01T09:00:00+05:30"}), openai_text("Set."))
    await say(api, await new_conv(api), "remind me")
    note = (await api.get("/api/notes")).json()[0]
    assert note["kind"] == "reminder" and note["due_at"]


async def test_voice_endpoints_need_key(api):
    r = await api.post("/api/voice/speech", json={"text": "hi", "persona": "2.0"})
    assert r.status_code == 503 and "OPENAI_API_KEY" in r.json()["detail"]

