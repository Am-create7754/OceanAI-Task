"""Provider-agnostic LLM interface plus usage accounting and budget enforcement."""
from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Optional, Protocol

log = logging.getLogger(__name__)


class LLMError(RuntimeError):
    """Raised when a provider cannot produce a response (network, model missing, ...)."""


class BudgetExceeded(LLMError):
    """Raised when a run exceeds its configured call or time budget."""


@dataclass
class LLMResponse:
    text: str
    model: str
    tokens_in: int = 0
    tokens_out: int = 0
    latency_s: float = 0.0


@dataclass
class UsageTracker:
    """Thread-safe counter of LLM usage for one factory run, with optional hard budgets."""

    max_calls: Optional[int] = None
    max_seconds: Optional[float] = None
    calls: int = 0
    tokens_in: int = 0
    tokens_out: int = 0
    llm_seconds: float = 0.0
    by_purpose: dict[str, dict[str, float]] = field(default_factory=dict)
    started: float = field(default_factory=time.time)
    on_record: Optional[Any] = field(default=None, repr=False)  # optional progress hook (e.g. persist usage)
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def check(self) -> None:
        if self.max_calls is not None and self.calls >= self.max_calls:
            raise BudgetExceeded(f"LLM call budget exhausted ({self.calls}/{self.max_calls})")
        if self.max_seconds is not None and time.time() - self.started > self.max_seconds:
            raise BudgetExceeded(f"Run time budget exhausted ({self.max_seconds/60:.0f} min)")

    def record(self, resp: LLMResponse, purpose: str) -> None:
        with self._lock:
            self.calls += 1
            self.tokens_in += resp.tokens_in
            self.tokens_out += resp.tokens_out
            self.llm_seconds += resp.latency_s
            p = self.by_purpose.setdefault(purpose, {"calls": 0, "tokens_in": 0, "tokens_out": 0, "seconds": 0.0})
            p["calls"] += 1
            p["tokens_in"] += resp.tokens_in
            p["tokens_out"] += resp.tokens_out
            p["seconds"] += resp.latency_s
        if self.on_record:
            try:
                self.on_record(self)
            except Exception:  # progress reporting must never break a run
                pass

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return {
                "calls": self.calls,
                "tokens_in": self.tokens_in,
                "tokens_out": self.tokens_out,
                "llm_seconds": round(self.llm_seconds, 1),
                "wall_seconds": round(time.time() - self.started, 1),
                "by_purpose": {k: {kk: round(vv, 1) for kk, vv in v.items()} for k, v in self.by_purpose.items()},
            }


class LLMProvider(Protocol):
    name: str
    model: str

    def complete(
        self,
        messages: list[dict[str, str]],
        *,
        json_mode: bool = False,
        temperature: float = 0.1,
        max_tokens: int = 800,
        seed: Optional[int] = None,
    ) -> LLMResponse: ...


class TrackedLLM:
    """Wraps a provider with usage tracking, budget checks and retry on transient errors."""

    def __init__(self, provider: LLMProvider, tracker: Optional[UsageTracker] = None, retries: int = 2):
        self.provider = provider
        self.tracker = tracker or UsageTracker()
        self.retries = retries

    @property
    def model(self) -> str:
        return self.provider.model

    @property
    def name(self) -> str:
        return f"{self.provider.name}:{self.provider.model}"

    def complete(
        self,
        messages: list[dict[str, str]],
        *,
        purpose: str = "general",
        json_mode: bool = False,
        temperature: float = 0.1,
        max_tokens: int = 800,
        seed: Optional[int] = None,
    ) -> LLMResponse:
        self.tracker.check()
        last: Optional[Exception] = None
        for attempt in range(self.retries + 1):
            try:
                resp = self.provider.complete(
                    messages, json_mode=json_mode, temperature=temperature, max_tokens=max_tokens, seed=seed
                )
                self.tracker.record(resp, purpose)
                log.debug("llm[%s] %s in=%s out=%s %.1fs", purpose, self.name, resp.tokens_in, resp.tokens_out, resp.latency_s)
                return resp
            except BudgetExceeded:
                raise
            except Exception as exc:  # transient network / server errors
                last = exc
                log.warning("LLM call failed (%s, attempt %d/%d): %s", purpose, attempt + 1, self.retries + 1, exc)
                time.sleep(1.5 * (attempt + 1))
        raise LLMError(f"{self.name} failed after {self.retries + 1} attempts: {last}")
