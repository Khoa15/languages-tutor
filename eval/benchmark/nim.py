"""Small NIM client with disk cache, retries and concurrency. Key from env NIM_KEY only."""

import asyncio
import hashlib
import json
import os
import re
from pathlib import Path

import httpx

BASE = "https://integrate.api.nvidia.com/v1"
CACHE = Path(os.environ.get("EVAL_CACHE", "/tmp/eval-cache"))
CACHE.mkdir(parents=True, exist_ok=True)
SEM = asyncio.Semaphore(int(os.environ.get("NIM_CONC", "8")))
_client = None


def client():
    global _client
    if _client is None:
        _client = httpx.AsyncClient(timeout=180, headers={"Authorization": f"Bearer {os.environ['NIM_KEY']}"})
    return _client


def _key(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True).encode()).hexdigest()


async def post(path, body, tag=""):
    k = _key([path, body, tag])
    f = CACHE / f"{k}.json"
    if f.exists():
        return json.loads(f.read_text())
    async with SEM:
        for attempt in range(6):
            try:
                r = await client().post(BASE + path, json=body)
                if r.status_code == 200:
                    d = r.json()
                    f.write_text(json.dumps(d))
                    return d
                if r.status_code in (429, 500, 502, 503, 504):
                    await asyncio.sleep(2**attempt * 2)
                    continue
                return {"error": r.status_code, "body": r.text[:300]}
            except (httpx.TimeoutException, httpx.TransportError):
                await asyncio.sleep(2**attempt * 2)
        return {"error": "retries"}


async def chat(model, system, user, *, temperature=0.0, max_tokens=4096, tag=""):
    body = {
        "model": model,
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        "temperature": temperature,
        "max_tokens": max_tokens,
    }
    d = await post("/chat/completions", body, tag)
    if "choices" not in d:
        return None, d
    return d["choices"][0]["message"].get("content") or "", d.get("usage", {})


def extract_json(s):
    if not s:
        return None
    s = re.sub(r"<think>.*?</think>", "", s, flags=re.S)
    m = re.search(r"\{.*\}", s, re.S)
    if not m:
        return None
    try:
        return json.loads(m.group(0))
    except Exception:
        return None


async def cheap_json(model, system, prompt, tag=""):
    """Mirrors tutor.services.llm.cheap_json (system + 'Reply with a single JSON object only.')."""
    out, _ = await chat(model, system + "\nReply with a single JSON object only.", prompt, tag=tag)
    return extract_json(out)


async def embed(model, texts, input_type):
    out = []
    for i in range(0, len(texts), 32):
        d = await post(
            "/embeddings",
            {"model": model, "input": texts[i : i + 32], "input_type": input_type, "truncate": "END"},
        )
        if "data" not in d:
            raise RuntimeError(d)
        out += [e["embedding"] for e in sorted(d["data"], key=lambda e: e["index"])]
    return out
