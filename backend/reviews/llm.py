import json
import os
import time
import httpx


DEFAULT_MODELS = {
    "gemini": "gemini-flash-lite-latest",
    "openai": "gpt-4o-mini",
    "groq": "llama-3.3-70b-versatile",
    "anthropic": "claude-3-5-haiku-latest",
}


def get_llm_config():
    model_override = os.environ.get("LLM_MODEL", "").strip()
    env_keys = [
        ("gemini", "GEMINI_API_KEY"),
        ("openai", "OPENAI_API_KEY"),
        ("groq", "GROQ_API_KEY"),
        ("anthropic", "ANTHROPIC_API_KEY"),
    ]
    for provider, var in env_keys:
        key = os.environ.get(var, "").strip()
        if key:
            return provider, key, model_override or DEFAULT_MODELS[provider]
    return None


def is_llm_configured():
    return get_llm_config() is not None


def _parse_json(text):
    text = text.strip()
    if text.startswith("```"):
        lines = text.splitlines()
        # strip markdown code fences if the model wrapped the json
        if lines[-1].strip().startswith("```"):
            text = "\n".join(lines[1:-1])
        else:
            text = "\n".join(lines[1:])
    return json.loads(text)


def call_llm(system_prompt, user_prompt):
    cfg = get_llm_config()
    if not cfg:
        raise RuntimeError("No LLM API key configured.")
    provider, api_key, model = cfg

    last_error = "Unknown error"
    for attempt in range(4):
        try:
            if provider == "gemini":
                url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
                body = {
                    "system_instruction": {"parts": [{"text": system_prompt}]},
                    "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
                    "generationConfig": {"temperature": 0.1, "responseMimeType": "application/json"},
                }
                resp = httpx.post(url, json=body, timeout=60)
                if resp.status_code in (429, 500, 502, 503):
                    last_error = f"HTTP {resp.status_code}: {resp.text[:250]}"
                    time.sleep(3 * (attempt + 1))
                    continue
                resp.raise_for_status()
                text = resp.json()["candidates"][0]["content"]["parts"][0]["text"]
                return _parse_json(text)

            if provider in ("openai", "groq"):
                base = "https://api.openai.com/v1" if provider == "openai" else "https://api.groq.com/openai/v1"
                resp = httpx.post(
                    f"{base}/chat/completions",
                    headers={"Authorization": f"Bearer {api_key}"},
                    json={
                        "model": model,
                        "temperature": 0.1,
                        "response_format": {"type": "json_object"},
                        "messages": [
                            {"role": "system", "content": system_prompt},
                            {"role": "user", "content": user_prompt},
                        ],
                    },
                    timeout=60,
                )
                if resp.status_code in (429, 500, 502, 503):
                    last_error = f"HTTP {resp.status_code}: {resp.text[:250]}"
                    time.sleep(3 * (attempt + 1))
                    continue
                resp.raise_for_status()
                text = resp.json()["choices"][0]["message"]["content"]
                return _parse_json(text)

            if provider == "anthropic":
                resp = httpx.post(
                    "https://api.anthropic.com/v1/messages",
                    headers={"x-api-key": api_key, "anthropic-version": "2023-06-01"},
                    json={
                        "model": model,
                        "max_tokens": 4096,
                        "temperature": 0.1,
                        "system": system_prompt,
                        "messages": [{"role": "user", "content": user_prompt}],
                    },
                    timeout=60,
                )
                if resp.status_code in (429, 500, 502, 503):
                    last_error = f"HTTP {resp.status_code}: {resp.text[:250]}"
                    time.sleep(3 * (attempt + 1))
                    continue
                resp.raise_for_status()
                text = resp.json()["content"][0]["text"]
                return _parse_json(text)

        except httpx.TimeoutException as exc:
            last_error = str(exc)
            time.sleep(3 * (attempt + 1))

    raise RuntimeError(f"LLM call failed after retries ({last_error})")
