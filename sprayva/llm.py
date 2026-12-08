"""OpenAI-compatible LLM client (Groq free tier by default) with rate-limit backoff."""
from __future__ import annotations

import time

from openai import APIConnectionError, APIStatusError, OpenAI, RateLimitError

from . import config

_clients: dict = {}


def client(model: str | None = None) -> OpenAI:
    base_url, key = config.provider_for(model) if model else (config.LLM_BASE_URL, config.LLM_API_KEY)
    if not key:
        raise RuntimeError(f"No API key for {base_url}. Copy .env.example to .env and add your key.")
    if base_url not in _clients:
        _clients[base_url] = OpenAI(api_key=key, base_url=base_url, max_retries=0)
    return _clients[base_url]


def _retry_after(err) -> float:
    try:
        v = err.response.headers.get("retry-after")
        return float(v) if v else 0
    except Exception:
        return 0


def chat(model: str, messages: list, tools: list | None = None, temperature: float | None = None,
         max_tokens: int = 900, attempts: int = 10):
    """One chat completion. Returns (message, usage_dict, seconds)."""
    kwargs = dict(model=model, messages=messages, max_tokens=max_tokens,
                  temperature=config.TEMPERATURE if temperature is None else temperature)
    if tools:
        kwargs["tools"] = tools
        kwargs["tool_choice"] = "auto"
    if "gpt-oss" in model:
        kwargs["reasoning_effort"] = config.REASONING_EFFORT
    if "qwen" in model:
        kwargs["reasoning_effort"] = "none"
    delay = 4.0
    for i in range(attempts):
        t0 = time.time()
        try:
            resp = client(model).chat.completions.create(**kwargs)
            usage = resp.usage.model_dump() if resp.usage else {}
            return resp.choices[0].message, usage, time.time() - t0
        except RateLimitError as e:
            wait = max(_retry_after(e), delay)
            if wait > 120:  # daily quota exhausted: surface it instead of hanging
                raise
            time.sleep(wait)
            delay = min(delay * 2, 60)
        except APIStatusError as e:
            # unsupported param for a model -> drop it and retry once
            if e.status_code == 400 and "reasoning_effort" in str(e) and "reasoning_effort" in kwargs:
                kwargs.pop("reasoning_effort")
                continue
            if e.status_code >= 500 and i < attempts - 1:
                time.sleep(delay)
                continue
            raise
        except APIConnectionError:
            if i < attempts - 1:
                time.sleep(delay)
                continue
            raise
    raise RuntimeError("LLM call failed after retries")
