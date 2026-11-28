"""Central configuration. All settings come from environment variables (optionally a .env file).

Nothing here is specific to any demo scenario.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field, replace
from pathlib import Path

try:  # optional dependency at import time
    from dotenv import load_dotenv

    # The project's .env wins over machine-wide variables (e.g. an old OPENAI_API_KEY set in Windows).
    load_dotenv(Path(__file__).resolve().parent.parent / ".env", override=True)
except Exception:  # pragma: no cover - dotenv missing is not fatal
    pass

ROOT_DIR = Path(__file__).resolve().parent.parent


def _env(name: str, default: str) -> str:
    value = os.getenv(name)
    return value if value not in (None, "") else default


def _env_int(name: str, default: int) -> int:
    try:
        return int(_env(name, str(default)))
    except ValueError:
        return default


def _env_float(name: str, default: float) -> float:
    try:
        return float(_env(name, str(default)))
    except ValueError:
        return default


@dataclass(frozen=True)
class Settings:
    # --- models -----------------------------------------------------------
    llm_provider: str = field(default_factory=lambda: _env("FORGE_LLM_PROVIDER", "ollama"))
    llm_model: str = field(default_factory=lambda: _env("FORGE_LLM_MODEL", "qwen2.5:3b"))
    # The judge defaults to a *different model family* than the agent to limit self-preference bias.
    judge_provider: str = field(default_factory=lambda: _env("FORGE_JUDGE_PROVIDER", _env("FORGE_LLM_PROVIDER", "ollama")))
    judge_model: str = field(default_factory=lambda: _env("FORGE_JUDGE_MODEL", "llama3.2:3b"))
    embed_provider: str = field(default_factory=lambda: _env("FORGE_EMBED_PROVIDER", "ollama"))
    embed_model: str = field(default_factory=lambda: _env("FORGE_EMBED_MODEL", "nomic-embed-text"))
    ollama_host: str = field(default_factory=lambda: _env("OLLAMA_HOST", "http://localhost:11434"))
    openai_base_url: str = field(default_factory=lambda: _env("OPENAI_BASE_URL", "https://api.openai.com/v1"))
    openai_api_key: str = field(default_factory=lambda: _env("OPENAI_API_KEY", ""))
    llm_timeout_s: int = field(default_factory=lambda: _env_int("FORGE_LLM_TIMEOUT", 600))
    llm_num_ctx: int = field(default_factory=lambda: _env_int("FORGE_NUM_CTX", 8192))
    temperature: float = field(default_factory=lambda: _env_float("FORGE_TEMPERATURE", 0.1))
    seed: int = field(default_factory=lambda: _env_int("FORGE_SEED", 7))

    # --- storage ----------------------------------------------------------
    runs_dir: Path = field(default_factory=lambda: Path(_env("FORGE_RUNS_DIR", str(ROOT_DIR / "runs"))))
    data_dir: Path = field(default_factory=lambda: Path(_env("FORGE_DATA_DIR", str(ROOT_DIR / "data"))))
    vector_backend: str = field(default_factory=lambda: _env("FORGE_VECTOR_BACKEND", "chroma"))

    # --- factory budgets ----------------------------------------------------
    max_questions: int = 5
    max_iterations: int = field(default_factory=lambda: min(3, _env_int("FORGE_MAX_ITERATIONS", 3)))
    eval_target_cases: int = field(default_factory=lambda: _env_int("FORGE_EVAL_CASES", 24))
    max_llm_calls: int = field(default_factory=lambda: _env_int("FORGE_MAX_LLM_CALLS", 1500))
    max_run_minutes: int = field(default_factory=lambda: _env_int("FORGE_MAX_RUN_MINUTES", 480))
    confirm_final: bool = field(default_factory=lambda: _env("FORGE_CONFIRM_RUN", "1") not in ("0", "false", "no"))
    min_iteration_gain: float =field(default_factory=lambda: _env_float("FORGE_MIN_GAIN", 0.005))
    max_upload_mb: int = 25

    @property
    def parallel(self) -> int:
        """Concurrent LLM calls. API providers handle parallel requests; a local CPU model does not benefit."""
        default = 1 if self.llm_provider == "ollama" else 6
        return max(1, _env_int("FORGE_PARALLEL", default))

    @property
    def db_path(self) -> Path:
        return self.data_dir / "forgeai.db"

    @property
    def index_dir(self) -> Path:
        return self.data_dir / "indexes"

    def with_overrides(self, **kwargs) -> "Settings":
        clean = {k: v for k, v in kwargs.items() if v not in (None, "")}
        return replace(self, **clean)


def get_settings() -> Settings:
    s = Settings()
    s.runs_dir.mkdir(parents=True, exist_ok=True)
    s.data_dir.mkdir(parents=True, exist_ok=True)
    return s
