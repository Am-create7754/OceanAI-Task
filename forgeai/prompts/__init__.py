"""Prompt templates live as separate .md files in this folder and use $variable placeholders.

Keeping prompts out of code makes them reviewable, versionable and committable as artifacts.
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from string import Template
from typing import Any

PROMPT_DIR = Path(__file__).resolve().parent


@lru_cache(maxsize=None)
def load(name: str) -> str:
    path = PROMPT_DIR / f"{name}.md"
    if not path.exists():
        raise FileNotFoundError(f"prompt template '{name}' not found at {path}")
    return path.read_text(encoding="utf-8")


def render(_template: str, /, **variables: Any) -> str:
    return Template(load(_template)).safe_substitute({k: ("" if v is None else str(v)) for k, v in variables.items()})


def list_prompts() -> list[str]:
    return sorted(p.stem for p in PROMPT_DIR.glob("*.md"))
