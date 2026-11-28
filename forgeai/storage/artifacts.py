"""Structured on-disk artifact store: runs/<run_id>/<stage>/<file>. Every write is registered in SQLite."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Optional

from pydantic import BaseModel

from forgeai.storage.db import Database


def _plain(data: Any) -> Any:
    """Recursively convert pydantic models nested in dicts/lists (e.g. {"initial": Scorecard}) to JSON data."""
    if isinstance(data, BaseModel):
        return data.model_dump(mode="json")
    if isinstance(data, dict):
        return {k: _plain(v) for k, v in data.items()}
    if isinstance(data, (list, tuple)):
        return [_plain(v) for v in data]
    return data


class ArtifactStore:
    def __init__(self, run_dir: Path, run_id: str, db: Optional[Database] = None):
        self.root = Path(run_dir)
        self.run_id = run_id
        self.db = db
        self.root.mkdir(parents=True, exist_ok=True)

    def path(self, rel: str) -> Path:
        p = self.root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        return p

    def _register(self, rel: str, kind: str) -> None:
        if self.db is not None:
            self.db.register_artifact(self.run_id, rel.replace("\\", "/"), kind, self.path(rel).stat().st_size)

    def write_text(self, rel: str, text: str, kind: str = "text") -> Path:
        p = self.path(rel)
        p.write_text(text, encoding="utf-8")
        self._register(rel, kind)
        return p

    def write_json(self, rel: str, data: Any, kind: str = "json") -> Path:
        payload = _plain(data)
        p = self.path(rel)
        p.write_text(json.dumps(payload, indent=2, ensure_ascii=False, default=str), encoding="utf-8")
        self._register(rel, kind)
        return p

    def read_json(self, rel: str) -> Any:
        p = self.root / rel
        return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None

    def exists(self, rel: str) -> bool:
        return (self.root / rel).exists()
