import httpx
from conftest import new_conv, openai_text, say, sse_body

from app import providers


async def test_missing_key_is_reported_not_faked(api):
    out = await say(api, await new_conv(api))
    assert out[-1][0] == "error" and "OPENAI_API_KEY" in out[-1][1]["message"]


async def test_streaming_history_usage_and_separate_personalities(api, fake_openai):
    fake = fake_openai(openai_text("Hi friend"), openai_text("Ha! You again."))
    one, two = await new_conv(api, "1.0"), await new_conv(api, "2.0")
    out = await say(api, one, "hello")
    assert ("delta", {"text": "Hi friend"}) in out and out[-1][0] == "done"
    await say(api, two, "hello")
    sys1, sys2 = (r["messages"][0]["content"] for r in fake.requests)
    assert "CHITTI 1.0" in sys1 and "CHITTI 2.0" in sys2 and sys1 != sys2
    assert len(fake.requests[1]["messages"]) == 2  # no 1.0 history leaks into 2.0
    assert len((await api.get("/api/conversations?persona=1.0")).json()) == 1
    assert len((await api.get(f"/api/conversations/{one}/messages")).json()) == 2
    assert (await api.get("/api/dashboard")).json()["usage"][0]["input_tokens"] == 10


async def test_shared_memory_and_deletion(api, fake_openai):
    fake = fake_openai(openai_text("a"), openai_text("b"))
    mid = (await api.post("/api/memories", json={"content": "Favourite language is Python"})).json()["id"]
    await say(api, await new_conv(api, "2.0"), "what is my favourite language?")
    assert "Python" in fake.requests[0]["messages"][0]["content"]
    await api.delete(f"/api/memories/{mid}")
    await say(api, await new_conv(api, "1.0"), "what is my favourite language?")
    assert "Python" not in fake.requests[1]["messages"][0]["content"]


async def test_regenerate_and_edit(api, fake_openai):
    fake_openai(openai_text("first"), openai_text("second"), openai_text("third"))
    cid = await new_conv(api)
    await say(api, cid, "q1")
    await say(api, cid, "", regenerate=True)
    msgs = (await api.get(f"/api/conversations/{cid}/messages")).json()
    assert [m["content"] for m in msgs] == ["q1", "second"]
    await say(api, cid, "q1 edited", edit_message_id=msgs[0]["id"])
    msgs = (await api.get(f"/api/conversations/{cid}/messages")).json()
    assert [m["content"] for m in msgs] == ["q1 edited", "third"]


async def test_retry_then_success_and_hard_failure(api, fake_openai):
    fake = fake_openai(429, openai_text("ok"), 401)
    cid = await new_conv(api)
    assert (await say(api, cid))[-1][0] == "done" and len(fake.requests) == 2
    last = (await say(api, cid))[-1]
    assert last[0] == "error" and "401" in last[1]["message"]


async def test_provider_fallback_to_anthropic(api, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "k")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "k")

    def handler(req):
        if req.url.host == "api.openai.com":
            return httpx.Response(400, json={"error": {"message": "bad"}})
        return httpx.Response(200, text=sse_body([
            {"type": "message_start", "message": {"usage": {"input_tokens": 2}}},
            {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": "from backup"}},
            {"type": "message_delta", "usage": {"output_tokens": 2}}]))

    providers.transport = httpx.MockTransport(handler)
    await api.put("/api/settings", json={"personas": {"1.0": {
        "provider": "openai", "model": "m", "fallback_provider": "anthropic", "fallback_model": "claude-sonnet-5-5"}}})
    out = await say(api, await new_conv(api))
    assert any(e == "notice" for e, _ in out)
    assert out[-1][1]["message"]["meta"]["provider"] == "anthropic"


async def test_gemini_adapter(api, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "k")
    providers.transport = httpx.MockTransport(lambda r: httpx.Response(200, text=sse_body([
        {"candidates": [{"content": {"parts": [{"text": "namaste"}]}}],
         "usageMetadata": {"promptTokenCount": 1, "candidatesTokenCount": 1}}])) if "stream" in r.url.path else httpx.Response(500))
    await api.put("/api/settings", json={"personas": {"1.0": {"provider": "gemini", "model": "gemini-test"}}})
    assert (await say(api, await new_conv(api)))[-1][1]["message"]["content"] == "namaste"


async def test_search_pin_archive_delete(api, fake_openai):
    fake_openai(openai_text("answer about volcanoes"))
    cid = await new_conv(api)
    await say(api, cid, "tell me things")
    assert len((await api.get("/api/conversations?persona=1.0&q=volcano")).json()) == 1
    assert (await api.get("/api/conversations?persona=1.0&q=%25zz")).json() == []
    await api.patch(f"/api/conversations/{cid}", json={"archived": True, "title": "Lava", "pinned": True})
    assert (await api.get("/api/conversations?persona=1.0")).json() == []
    await api.delete(f"/api/conversations/{cid}")
    assert (await api.get(f"/api/conversations/{cid}/messages")).status_code == 404
