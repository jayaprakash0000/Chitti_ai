"""Streaming adapters for OpenAI (and compatible), Anthropic and Gemini.

Neutral history: {"role": "user"|"assistant", "content": str}
  assistant may carry "tool_calls": [{"id","name","args"}]
  tool results: {"role": "tool", "id", "name", "content"}
Events: ("text", str) ("tool_call", dict) ("usage", (in, out))
"""
import asyncio
import json

import httpx

from .config import env

RETRY_STATUS = {408, 429, 500, 502, 503, 529}
transport: httpx.AsyncBaseTransport | None = None  # tests inject a MockTransport


class ProviderError(Exception):
    pass


def client() -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=transport, timeout=httpx.Timeout(float(env("AI_TIMEOUT_SECONDS", "60")), connect=10))


class Provider:
    name = ""
    key_var = ""
    model_var = ""

    def key(self): return env(self.key_var)
    def configured(self): return bool(self.key())
    def default_model(self): return env(self.model_var)

    async def _sse(self, url: str, headers: dict, body: dict):
        """POST and yield decoded SSE payloads. Retries only before the first byte."""
        for attempt in range(3):
            delay = 2 ** attempt
            try:
                async with client() as c, c.stream("POST", url, headers=headers, json=body) as r:
                    if r.status_code >= 400:
                        text = (await r.aread()).decode(errors="replace")
                        if r.status_code in RETRY_STATUS and attempt < 2:
                            after = r.headers.get("retry-after", "")
                            await asyncio.sleep(min(float(after), 20) if after.isdigit() else delay)
                            continue
                        raise ProviderError(f"{self.name} returned {r.status_code}: {_message(text)}")
                    async for line in r.aiter_lines():
                        if line.startswith("data:"):
                            data = line[5:].strip()
                            if data and data != "[DONE]":
                                yield json.loads(data)
                    return
            except (httpx.ConnectError, httpx.ConnectTimeout) as e:
                if attempt == 2:
                    raise ProviderError(f"Cannot reach {self.name}: {type(e).__name__}") from e
                await asyncio.sleep(delay)
            except httpx.HTTPError as e:
                raise ProviderError(f"{self.name} connection failed: {type(e).__name__}") from e

    async def _get(self, url: str, headers: dict) -> dict:
        try:
            async with client() as c:
                r = await c.get(url, headers=headers)
        except httpx.HTTPError as e:
            raise ProviderError(f"Cannot reach {self.name}: {type(e).__name__}") from e
        if r.status_code >= 400:
            raise ProviderError(f"{self.name} returned {r.status_code}: {_message(r.text)}")
        return r.json()


def _message(text: str) -> str:
    try:
        err = json.loads(text)
        if isinstance(err, list):
            err = err[0]
        return str(err["error"]["message"])[:300]
    except Exception:
        return "request failed"


class OpenAI(Provider):
    name, key_var, model_var = "openai", "OPENAI_API_KEY", "OPENAI_MODEL"

    def base(self): return env("OPENAI_BASE_URL", "https://api.openai.com/v1").rstrip("/")
    def headers(self): return {"Authorization": f"Bearer {self.key()}"}

    async def models(self):
        data = await self._get(f"{self.base()}/models", self.headers())
        return sorted(m["id"] for m in data.get("data", []))

    async def stream(self, model, system, history, tools, temperature, max_tokens):
        msgs = [{"role": "system", "content": system}]
        for m in history:
            if m["role"] == "tool":
                msgs.append({"role": "tool", "tool_call_id": m["id"], "content": m["content"]})
            elif m.get("tool_calls"):
                msgs.append({"role": "assistant", "content": m["content"] or None, "tool_calls": [
                    {"id": t["id"], "type": "function", "function": {"name": t["name"], "arguments": json.dumps(t["args"])}}
                    for t in m["tool_calls"]]})
            else:
                msgs.append({"role": m["role"], "content": m["content"]})
        body = {"model": model, "messages": msgs, "stream": True, "stream_options": {"include_usage": True},
                "max_completion_tokens": max_tokens}
        if temperature is not None:
            body["temperature"] = temperature
        if tools:
            body["tools"] = [{"type": "function", "function": t} for t in tools]
        calls: dict[int, dict] = {}
        async for ev in self._sse(f"{self.base()}/chat/completions", self.headers(), body):
            if ev.get("usage"):
                yield "usage", (ev["usage"].get("prompt_tokens", 0), ev["usage"].get("completion_tokens", 0))
            for ch in ev.get("choices", []):
                d = ch.get("delta", {})
                if d.get("content"):
                    yield "text", d["content"]
                for tc in d.get("tool_calls") or []:
                    slot = calls.setdefault(tc.get("index", 0), {"id": "", "name": "", "raw": ""})
                    fn = tc.get("function", {})
                    slot["id"] = tc.get("id") or slot["id"]
                    slot["name"] += fn.get("name") or ""
                    slot["raw"] += fn.get("arguments") or ""
        for slot in calls.values():
            yield "tool_call", {"id": slot["id"], "name": slot["name"], "args": _args(slot["raw"])}


def _args(raw: str) -> dict:
    try:
        value = json.loads(raw or "{}")
        return value if isinstance(value, dict) else {}
    except json.JSONDecodeError:
        return {}


class Anthropic(Provider):
    name, key_var, model_var = "anthropic", "ANTHROPIC_API_KEY", "ANTHROPIC_MODEL"
    base = "https://api.anthropic.com/v1"

    def headers(self): return {"x-api-key": self.key(), "anthropic-version": "2023-06-01"}

    async def models(self):
        data = await self._get(f"{self.base}/models?limit=100", self.headers())
        return [m["id"] for m in data.get("data", [])]

    async def stream(self, model, system, history, tools, temperature, max_tokens):
        msgs: list[dict] = []
        for m in history:
            if m["role"] == "tool":
                block = {"type": "tool_result", "tool_use_id": m["id"], "content": m["content"]}
                if msgs and msgs[-1]["role"] == "user" and isinstance(msgs[-1]["content"], list):
                    msgs[-1]["content"].append(block)
                else:
                    msgs.append({"role": "user", "content": [block]})
            elif m.get("tool_calls"):
                blocks = [{"type": "text", "text": m["content"]}] if m["content"] else []
                blocks += [{"type": "tool_use", "id": t["id"], "name": t["name"], "input": t["args"]} for t in m["tool_calls"]]
                msgs.append({"role": "assistant", "content": blocks})
            else:
                msgs.append({"role": m["role"], "content": m["content"]})
        body = {"model": model, "system": system, "messages": msgs, "stream": True, "max_tokens": max_tokens}
        # Some current Claude models reject sampling parameters, so temperature is only sent when the user set one.
        if temperature is not None:
            body["temperature"] = min(temperature, 1.0)
        if tools:
            body["tools"] = [{"name": t["name"], "description": t["description"], "input_schema": t["parameters"]} for t in tools]
        calls: dict[int, dict] = {}
        tokens_in = 0
        async for ev in self._sse(f"{self.base}/messages", self.headers(), body):
            kind = ev.get("type")
            if kind == "message_start":
                tokens_in = ev["message"].get("usage", {}).get("input_tokens", 0)
            elif kind == "content_block_start" and ev["content_block"]["type"] == "tool_use":
                calls[ev["index"]] = {"id": ev["content_block"]["id"], "name": ev["content_block"]["name"], "raw": ""}
            elif kind == "content_block_delta":
                d = ev["delta"]
                if d["type"] == "text_delta":
                    yield "text", d["text"]
                elif d["type"] == "input_json_delta":
                    calls[ev["index"]]["raw"] += d["partial_json"]
            elif kind == "message_delta":
                yield "usage", (tokens_in, ev.get("usage", {}).get("output_tokens", 0))
            elif kind == "error":
                raise ProviderError(f"anthropic: {ev.get('error', {}).get('message', 'stream error')}")
        for c in calls.values():
            yield "tool_call", {"id": c["id"], "name": c["name"], "args": _args(c["raw"])}


class Gemini(Provider):
    name, key_var, model_var = "gemini", "GEMINI_API_KEY", "GEMINI_MODEL"
    base = "https://generativelanguage.googleapis.com/v1beta"

    def headers(self): return {"x-goog-api-key": self.key()}

    async def models(self):
        data = await self._get(f"{self.base}/models?pageSize=200", self.headers())
        return [m["name"].removeprefix("models/") for m in data.get("models", [])
                if "generateContent" in m.get("supportedGenerationMethods", [])]

    async def stream(self, model, system, history, tools, temperature, max_tokens):
        contents: list[dict] = []
        for m in history:
            if m["role"] == "tool":
                part = {"functionResponse": {"name": m["name"], "response": {"result": m["content"]}}}
                role = "user"
                parts = [part]
            elif m.get("tool_calls"):
                role = "model"
                # Gemini requires its own parts (including thought signatures) to be echoed back unchanged.
                parts = ([{"text": m["content"]}] if m["content"] else []) + [
                    t.get("raw") or {"functionCall": {"name": t["name"], "args": t["args"]}} for t in m["tool_calls"]]
            else:
                role = "model" if m["role"] == "assistant" else "user"
                parts = [{"text": m["content"]}]
            if contents and contents[-1]["role"] == role:
                contents[-1]["parts"] += parts
            else:
                contents.append({"role": role, "parts": list(parts)})
        config = {"maxOutputTokens": max_tokens}
        if temperature is not None:
            config["temperature"] = temperature
        body = {"systemInstruction": {"parts": [{"text": system}]}, "contents": contents, "generationConfig": config}
        if tools:
            body["tools"] = [{"functionDeclarations": tools}]
        usage, n = None, 0
        async for ev in self._sse(f"{self.base}/models/{model}:streamGenerateContent?alt=sse", self.headers(), body):
            u = ev.get("usageMetadata")
            if u:
                usage = (u.get("promptTokenCount", 0), u.get("candidatesTokenCount", 0))
            for cand in ev.get("candidates", []):
                for p in cand.get("content", {}).get("parts", []):
                    if p.get("text") and not p.get("thought"):
                        yield "text", p["text"]
                    elif "functionCall" in p:
                        n += 1
                        fc = p["functionCall"]
                        yield "tool_call", {"id": f"gem{n}", "name": fc["name"], "args": fc.get("args", {}), "raw": p}
        if usage:
            yield "usage", usage


PROVIDERS = {p.name: p for p in (OpenAI(), Anthropic(), Gemini())}


async def embed(texts: list[str]) -> tuple[list[list[float]], str] | None:
    """Embed with whichever embedding provider has a key. None means keyword search only."""
    try:
        async with client() as c:
            if env("OPENAI_API_KEY"):
                model = env("OPENAI_EMBED_MODEL", "text-embedding-3-small")
                p = PROVIDERS["openai"]
                out = []
                for i in range(0, len(texts), 64):
                    r = await c.post(f"{p.base()}/embeddings", headers=p.headers(), json={"model": model, "input": texts[i:i + 64]})
                    r.raise_for_status()
                    out += [d["embedding"] for d in r.json()["data"]]
                return out, model
            if env("GEMINI_API_KEY"):
                model = env("GEMINI_EMBED_MODEL", "gemini-embedding-001")
                p = PROVIDERS["gemini"]
                out = []
                for i in range(0, len(texts), 64):
                    reqs = [{"model": f"models/{model}", "content": {"parts": [{"text": t}]}} for t in texts[i:i + 64]]
                    r = await c.post(f"{p.base}/models/{model}:batchEmbedContents", headers=p.headers(), json={"requests": reqs})
                    r.raise_for_status()
                    out += [e["values"] for e in r.json()["embeddings"]]
                return out, model
    except (httpx.HTTPError, KeyError, ValueError):
        return None
    return None
