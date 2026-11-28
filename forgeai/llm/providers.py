"""Concrete LLM providers: Ollama (local, default) and any OpenAI-compatible endpoint."""
from __future__ import annotations

import json
import time
from typing import Optional

import requests

from forgeai.config import Settings
from forgeai.llm.base import LLMError, LLMResponse, RateLimited, TrackedLLM, UsageTracker


def _is_reasoning_model(model: str) -> bool:
    return bool(__import__("re").search(r"gpt-oss|qwen3|deepseek-r1|\bo[134]\b|o\d-mini|reason", model.lower()))


def _retry_after(r: "requests.Response") -> float:
    """Seconds to wait from Retry-After or x-ratelimit-reset-* headers (e.g. '7.5s', '1m2s'); default 10."""
    for h in ("retry-after", "x-ratelimit-reset-requests", "x-ratelimit-reset-tokens"):
        v = r.headers.get(h)
        if not v:
            continue
        try:
            return float(v)
        except ValueError:
            import re as _re

            m = _re.fullmatch(r"(?:(\d+)m)?(\d+(?:\.\d+)?)s", v.strip())
            if m:
                return float(m.group(1) or 0) * 60 + float(m.group(2))
    return 10.0


class OllamaProvider:
    name = "ollama"

    def __init__(self, model: str, host: str = "http://localhost:11434", timeout: int = 300, num_ctx: int = 8192):
        self.model = model
        self.host = host.rstrip("/")
        self.timeout = timeout
        self.num_ctx = num_ctx

    def complete(self, messages, *, json_mode=False, temperature=0.1, max_tokens=800, seed: Optional[int] = None) -> LLMResponse:
        options = {"temperature": temperature, "num_predict": max_tokens, "num_ctx": self.num_ctx}
        if seed is not None:
            options["seed"] = seed
        payload = {"model": self.model, "messages": messages, "stream": False, "options": options, "keep_alive": "30m"}
        if json_mode:
            payload["format"] = "json"
        payload["stream"] = True
        t0 = time.time()
        try:
            r = requests.post(f"{self.host}/api/chat", json=payload, timeout=(10, self.timeout), stream=True)
        except requests.RequestException as exc:
            raise LLMError(f"Ollama unreachable at {self.host}: {exc}") from exc
        if r.status_code == 404:
            raise LLMError(f"Ollama model '{self.model}' not found. Run: ollama pull {self.model}")
        if r.status_code >= 400:
            raise LLMError(f"Ollama error {r.status_code}: {r.text[:300]}")
        # Stream so we can stop early: small models in JSON mode often keep emitting whitespace after the
        # object is complete until num_predict is exhausted - minutes of wasted CPU per call.
        parts: list[str] = []
        depth, started, in_str, esc, ws_run = 0, False, False, False, 0
        tokens_in = tokens_out = 0
        stopped_early = False
        try:
            for line in r.iter_lines():
                if not line:
                    continue
                chunk = json.loads(line)
                piece = chunk.get("message", {}).get("content", "")
                parts.append(piece)
                tokens_out += 1
                if chunk.get("done"):
                    tokens_in = int(chunk.get("prompt_eval_count", 0) or 0)
                    tokens_out = int(chunk.get("eval_count", tokens_out) or tokens_out)
                    break
                if time.time() - t0 > self.timeout:
                    raise LLMError(f"generation exceeded {self.timeout}s")
                if not json_mode:
                    continue
                ws_run = ws_run + 1 if not piece.strip() else 0
                for ch in piece:
                    if in_str:
                        esc = (ch == "\\") and not esc
                        if ch == '"' and not esc:
                            in_str = False
                        continue
                    if ch == '"':
                        in_str = True
                    elif ch in "{[":
                        depth += 1
                        started = True
                    elif ch in "}]":
                        depth -= 1
                if (started and depth <= 0) or ws_run > 40:
                    stopped_early = True
                    break
        except requests.RequestException as exc:
            raise LLMError(f"Ollama stream error: {exc}") from exc
        finally:
            r.close()  # closing the stream makes Ollama abort the rest of the generation
        text = "".join(parts)
        return LLMResponse(
            text=text,
            model=self.model,
            tokens_in=tokens_in or len(json.dumps(messages)) // 4,  # estimate when the stream was cut early
            tokens_out=tokens_out,
            latency_s=time.time() - t0,
        )


class OpenAICompatProvider:
    """Works with OpenAI, Groq, Together, vLLM, LM Studio, OpenRouter... anything exposing /chat/completions."""

    name = "openai"

    def __init__(self, model: str, base_url: str, api_key: str, timeout: int = 120):
        if not api_key:
            raise LLMError("OPENAI_API_KEY is not set; cannot use the openai-compatible provider")
        self.model = model
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.timeout = timeout

    def complete(self, messages, *, json_mode=False, temperature=0.1, max_tokens=800, seed: Optional[int] = None) -> LLMResponse:
        payload = {"model": self.model, "messages": messages, "temperature": temperature, "max_tokens": max_tokens}
        if seed is not None:
            payload["seed"] = seed
        if _is_reasoning_model(self.model):
            # Reasoning models spend tokens "thinking" before answering; give headroom so the JSON is not cut off,
            # and on Groq keep the reasoning short/hidden so it never leaks into the answer text.
            payload["max_tokens"] = max(max_tokens, 2048)
            if "groq.com" in self.base_url:
                if "gpt-oss" in self.model:
                    payload["reasoning_effort"] = "low"
                else:
                    payload["reasoning_format"] = "hidden"
        if json_mode:
            payload["response_format"] = {"type": "json_object"}
        t0 = time.time()
        try:
            r = requests.post(
                f"{self.base_url}/chat/completions",
                json=payload,
                headers={"Authorization": f"Bearer {self.api_key}"},
                timeout=self.timeout,
            )
        except requests.RequestException as exc:
            raise LLMError(f"API unreachable: {exc}") from exc
        if r.status_code == 429:
            raise RateLimited(f"API rate limit: {r.text[:200]}", _retry_after(r))
        if r.status_code >= 400:
            raise LLMError(f"API error {r.status_code}: {r.text[:300]}")
        data = r.json()
        usage = data.get("usage", {}) or {}
        return LLMResponse(
            text=data["choices"][0]["message"].get("content") or "",
            model=self.model,
            tokens_in=int(usage.get("prompt_tokens", 0)),
            tokens_out=int(usage.get("completion_tokens", 0)),
            latency_s=time.time() - t0,
        )


def make_provider(provider: str, model: str, settings: Settings):
    provider = (provider or "ollama").lower()
    if provider == "ollama":
        return OllamaProvider(model, settings.ollama_host, settings.llm_timeout_s, settings.llm_num_ctx)
    if provider in {"openai", "openai_compat", "api"}:
        return OpenAICompatProvider(model, settings.openai_base_url, settings.openai_api_key, settings.llm_timeout_s)
    raise LLMError(f"Unknown LLM provider '{provider}'")


def build_llms(settings: Settings, tracker: Optional[UsageTracker] = None) -> tuple[TrackedLLM, TrackedLLM]:
    """Return (worker_llm, judge_llm) sharing one usage tracker."""
    tracker = tracker or UsageTracker()
    worker = TrackedLLM(make_provider(settings.llm_provider, settings.llm_model, settings), tracker)
    judge = TrackedLLM(make_provider(settings.judge_provider, settings.judge_model, settings), tracker)
    return worker, judge


def check_ollama(settings: Settings) -> dict:
    """Health check used by the UI: which models are installed locally."""
    try:
        r = requests.get(f"{settings.ollama_host.rstrip('/')}/api/tags", timeout=5)
        r.raise_for_status()
        names = [m["name"] for m in r.json().get("models", [])]
        return {"ok": True, "models": names}
    except Exception as exc:
        return {"ok": False, "error": str(exc), "models": []}
