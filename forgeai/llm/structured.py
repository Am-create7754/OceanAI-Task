"""Structured (JSON) generation with validation and self-repair, tuned for small models."""
from __future__ import annotations

import json
import logging
import re
from typing import Any, Optional, Type, TypeVar

from pydantic import BaseModel, ValidationError

from forgeai.llm.base import BudgetExceeded, LLMError, TrackedLLM
from forgeai.prompts import render

log = logging.getLogger(__name__)
T = TypeVar("T", bound=BaseModel)

_FENCE = re.compile(r"```(?:json)?\s*(.*?)```", re.S)


def extract_json(text: str) -> Any:
    """Best-effort JSON extraction from model output (fenced blocks, leading prose, trailing commas)."""
    if not text:
        raise ValueError("empty model output")
    candidates = [text.strip()]
    candidates += [m.strip() for m in _FENCE.findall(text)]
    for opener, closer in (("{", "}"), ("[", "]")):
        start, end = text.find(opener), text.rfind(closer)
        if start != -1 and end > start:
            candidates.append(text[start : end + 1])
    for cand in candidates:
        for variant in (cand, re.sub(r",\s*([}\]])", r"\1", cand)):
            try:
                return json.loads(variant)
            except Exception:
                continue
    raise ValueError(f"no parseable JSON in output: {text[:200]!r}")


class StructuredResult:
    def __init__(self, value: Any, raw: str, attempts: int, prompt: str):
        self.value = value
        self.raw = raw
        self.attempts = attempts
        self.prompt = prompt


def generate_json(
    llm: TrackedLLM,
    prompt_name: str,
    *,
    purpose: str,
    model_cls: Optional[Type[T]] = None,
    system: Optional[str] = None,
    retries: int = 2,
    temperature: float = 0.1,
    max_tokens: int = 900,
    seed: Optional[int] = None,
    **variables: Any,
) -> StructuredResult:
    """Render a prompt file, call the model in JSON mode and validate the result.

    On parse/validation failure the error is fed back to the model ("repair turn").
    Raises LLMError if all attempts fail - callers decide on an explicit fallback.
    """
    prompt = render(prompt_name, **variables)
    messages = []
    if system:
        messages.append({"role": "system", "content": system})
    messages.append({"role": "user", "content": prompt})
    last_err = ""
    raw = ""
    for attempt in range(1, retries + 2):
        try:
            resp = llm.complete(
                messages, purpose=purpose, json_mode=True, temperature=temperature, max_tokens=max_tokens, seed=seed
            )
        except BudgetExceeded:
            raise
        raw = resp.text
        try:
            data = extract_json(raw)
            if model_cls is not None:
                if isinstance(data, list) and "items" in model_cls.model_fields:
                    data = {"items": data}
                value = model_cls.model_validate(data)
            else:
                value = data
            return StructuredResult(value, raw, attempt, prompt)
        except (ValueError, ValidationError) as exc:
            last_err = str(exc)[:600]
            log.info("structured output invalid for %s (attempt %d): %s", prompt_name, attempt, last_err[:200])
            messages = messages[:]
            messages.append({"role": "assistant", "content": raw[:2000]})
            messages.append(
                {
                    "role": "user",
                    "content": "Your previous reply was not valid. Error: "
                    + last_err
                    + "\nReply again with ONLY a valid JSON object that follows the requested format exactly.",
                }
            )
            temperature = min(0.5, temperature + 0.15)
    raise LLMError(f"{prompt_name}: no valid structured output after {retries + 1} attempts. Last error: {last_err}")
