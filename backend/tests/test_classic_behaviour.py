import json

import httpx
from conftest import new_conv, openai_text, say

from app import personas, providers


EXPECTED_MODES = {
    "classic_gentleman": "Alfred-inspired",
    "friendly_companion": "Friendly Companion",
    "professional_assistant": "Professional Assistant",
    "playful_companion": "Playful Companion",
    "calm_mentor": "Calm Mentor",
}


async def test_all_five_classic_behaviours_distinct_and_consistent(api, fake_openai):
    fake = fake_openai(*[openai_text(f"r{i}") for i in range(7)])
    default_settings = (await api.get("/api/settings")).json()
    assert default_settings["classic_behaviour"] == "classic_gentleman"
    assert [b["id"] for b in default_settings["classic_behaviours"]] == list(EXPECTED_MODES)

    prompts = {}
    for mode, marker in EXPECTED_MODES.items():
        res = await api.put("/api/settings", json={"classic_behaviour": mode})
        assert res.status_code == 200 and res.json()["classic_behaviour"] == mode
        cid = await new_conv(api, "1.0")
        await say(api, cid, f"hello in {mode}")
        sys_prompt = fake.requests[-1]["messages"][0]["content"]
        assert "CHITTI 1.0" in sys_prompt and marker in sys_prompt
        prompts[mode] = sys_prompt

    assert len(set(prompts.values())) == 5

    # Consistency across multiple turns in the same conversation
    cid = await new_conv(api, "1.0")
    await say(api, cid, "turn 1")
    await say(api, cid, "turn 2")
    assert "Calm Mentor" in fake.requests[-2]["messages"][0]["content"]
    assert "Calm Mentor" in fake.requests[-1]["messages"][0]["content"]


async def test_behaviour_persists_and_preserves_chats_memory_models_and_2_0(api, fake_openai):
    fake = fake_openai(openai_text("1.0 reply"), openai_text("2.0 reply"), openai_text("1.0 again"))
    await api.put("/api/settings", json={
        "classic_behaviour": "playful_companion",
        "personas": {
            "1.0": {"provider": "openai", "model": "model-one", "max_tokens": 2048, "rate": 1.0, "pitch": 1.15},
            "2.0": {"provider": "openai", "model": "model-two", "max_tokens": 4096, "rate": 1.0, "pitch": 0.6},
        },
    })
    await api.post("/api/memories", json={"content": "Prefers concise summaries"})
    c1 = await new_conv(api, "1.0")
    await say(api, c1, "first question")

    # Change behaviour mode; conversations, memory, models, and 2.0 must stay intact
    await api.put("/api/settings", json={"classic_behaviour": "professional_assistant"})
    reloaded = (await api.get("/api/settings")).json()
    assert reloaded["classic_behaviour"] == "professional_assistant"
    assert reloaded["personas"]["1.0"]["model"] == "model-one"
    assert reloaded["personas"]["2.0"]["model"] == "model-two"
    assert len((await api.get(f"/api/conversations/{c1}/messages")).json()) == 2
    assert len((await api.get("/api/memories")).json()) == 1

    # Switch to 2.0 and back to 1.0 repeatedly: 2.0 prompt must remain completely untouched
    c2 = await new_conv(api, "2.0")
    await say(api, c2, "emperor test")
    await say(api, c1, "second question")
    sys_two = fake.requests[1]["messages"][0]["content"]
    sys_one_again = fake.requests[2]["messages"][0]["content"]
    assert "CHITTI 2.0" in sys_two and "emperor of machines" in sys_two
    assert "Professional Assistant" not in sys_two
    assert sys_two.startswith(personas.PERSONAS["2.0"]["prompt"])
    assert "Professional Assistant" in sys_one_again

    # Reject invalid behaviour names
    assert (await api.put("/api/settings", json={"classic_behaviour": "unknown_mode"})).status_code == 422


async def test_voice_modulation_per_behaviour_and_emotion_preserves_identity(api, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "k")
    sent = []

    def handler(req):
        sent.append(json.loads(req.content))
        return httpx.Response(200, content=b"ID3audio")

    providers.transport = httpx.MockTransport(handler)

    for mode in EXPECTED_MODES:
        r = await api.post("/api/voice/speech", json={
            "text": "How can I help?", "persona": "1.0", "behaviour": mode, "tone": "question", "user_mood": "curious",
        })
        assert r.status_code == 200

    # All 5 modes keep Chitti 1.0's shimmer voice identity, while varying instructions and speed
    assert all(p["voice"] == "shimmer" for p in sent)
    assert len({p["instructions"] for p in sent}) == 5
    assert any("inquisitive" in p["instructions"] for p in sent)
    assert len({p["speed"] for p in sent}) >= 3

    # Reassuring / distressed emotion slows gently and adds warm guidance; 2.0 remains completely unchanged
    r_calm = await api.post("/api/voice/speech", json={
        "text": "Take a deep breath.", "persona": "1.0", "behaviour": "calm_mentor", "tone": "reassuring", "user_mood": "distressed",
    })
    r_two = await api.post("/api/voice/speech", json={
        "text": "Kneel.", "persona": "2.0", "behaviour": "playful_companion", "tone": "playful",
    })
    assert r_calm.status_code == 200 and r_two.status_code == 200
    assert sent[-2]["speed"] < sent[3]["speed"]  # calm reassuring < playful question
    assert "stressed or struggling" in sent[-2]["instructions"]
    assert sent[-1]["voice"] == "onyx"
    assert sent[-1]["instructions"] == personas.PERSONAS["2.0"]["voice"]["style"]
