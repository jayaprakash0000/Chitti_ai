"""TEST DOUBLE ONLY. Imitates the OpenAI streaming API so the full app can be exercised without a key."""
import asyncio
import json

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, StreamingResponse

app = FastAPI()


@app.get("/v1/models")
def models():
    return {"data": [{"id": "test-model"}]}


@app.post("/v1/embeddings")
async def embeddings(r: Request):
    texts = (await r.json())["input"]
    return {"data": [{"embedding": [len(t) % 7 + 1.0, 1.0, 0.5]} for t in texts]}


@app.post("/v1/chat/completions")
async def chat(r: Request):
    body = await r.json()
    last = body["messages"][-1]
    who = "2.0" if "CHITTI 2.0" in body["messages"][0]["content"] else "1.0"

    async def gen():
        def ev(d):
            return f"data: {json.dumps(d)}\n\n"

        if last["role"] == "user" and last["content"].startswith("note:"):
            yield ev({"choices": [{"delta": {"tool_calls": [{"index": 0, "id": "c1", "function": {
                "name": "create_note", "arguments": json.dumps({"text": last["content"][5:]})}}]}}]})
        elif last["role"] == "user" and last["content"] == "slow":
            for i in range(100):
                yield ev({"choices": [{"delta": {"content": f"word{i} "}}]})
                await asyncio.sleep(0.1)
        else:
            memory = " I know you like Python." if "like Python" in body["messages"][0]["content"] else ""
            text = f"[test double {who}] Reply.{memory}\n\n```python\nprint('hi')\n```"
            for piece in [text[i:i + 8] for i in range(0, len(text), 8)]:
                yield ev({"choices": [{"delta": {"content": piece}}]})
                await asyncio.sleep(0.03)
            yield ev({"choices": [], "usage": {"prompt_tokens": 12, "completion_tokens": 9}})
        yield "data: [DONE]\n\n"

    return StreamingResponse(gen(), media_type="text/event-stream")
