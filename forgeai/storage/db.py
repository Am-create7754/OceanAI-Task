"""SQLite persistence for runs, stages, documents, requirements, groundability, agents, tools,
evaluation cases/results, optimization iterations, conversations and artifacts.

Plain sqlite3 + explicit SQL: small, transparent, and safe to read from the UI while a factory run
writes from another process (WAL mode)."""
from __future__ import annotations

import json
import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator, Optional

from forgeai.schemas import utcnow

SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    run_id TEXT PRIMARY KEY, created_at TEXT, updated_at TEXT, status TEXT, mode TEXT,
    brief TEXT, agent_name TEXT, agent_id TEXT, settings_json TEXT, overall_score REAL, initial_score REAL,
    pass_rate REAL, verdict TEXT, error TEXT, usage_json TEXT, run_dir TEXT, pid INTEGER
);
CREATE TABLE IF NOT EXISTS stages (
    run_id TEXT, stage TEXT, ord INTEGER, status TEXT, started_at TEXT, ended_at TEXT,
    summary TEXT, details_json TEXT, PRIMARY KEY (run_id, stage),
    FOREIGN KEY (run_id) REFERENCES runs(run_id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT, ts TEXT, level TEXT, stage TEXT, message TEXT
);
CREATE TABLE IF NOT EXISTS documents (
    run_id TEXT, doc_id TEXT, filename TEXT, doc_type TEXT, status TEXT, message TEXT, sha256 TEXT,
    pages INTEGER, chunks INTEGER, size_bytes INTEGER, PRIMARY KEY (run_id, doc_id)
);
CREATE TABLE IF NOT EXISTS requirements (run_id TEXT PRIMARY KEY, json TEXT, updated_at TEXT);
CREATE TABLE IF NOT EXISTS groundability (
    run_id TEXT, idx INTEGER, requirement TEXT, kind TEXT, status TEXT, max_similarity REAL,
    action TEXT, rationale TEXT, evidence_json TEXT, PRIMARY KEY (run_id, idx)
);
CREATE TABLE IF NOT EXISTS agents (
    agent_id TEXT PRIMARY KEY, run_id TEXT, name TEXT, version INTEGER, created_at TEXT,
    definition_path TEXT, score REAL, tools TEXT
);
CREATE TABLE IF NOT EXISTS agent_versions (
    agent_id TEXT, version INTEGER, iteration INTEGER, score REAL, definition_json TEXT, created_at TEXT,
    PRIMARY KEY (agent_id, version)
);
CREATE TABLE IF NOT EXISTS tool_decisions (
    run_id TEXT, name TEXT, selected INTEGER, rationale TEXT, evidence TEXT, PRIMARY KEY (run_id, name)
);
CREATE TABLE IF NOT EXISTS eval_cases (
    run_id TEXT, case_id TEXT, case_type TEXT, expected_behavior TEXT, question TEXT, json TEXT,
    PRIMARY KEY (run_id, case_id)
);
CREATE TABLE IF NOT EXISTS eval_results (
    run_id TEXT, iteration INTEGER, case_id TEXT, verdict TEXT, score REAL, failure_category TEXT, json TEXT,
    PRIMARY KEY (run_id, iteration, case_id)
);
CREATE TABLE IF NOT EXISTS iterations (
    run_id TEXT, iteration INTEGER, previous_score REAL, new_score REAL, delta REAL, accepted INTEGER,
    json TEXT, PRIMARY KEY (run_id, iteration)
);
CREATE TABLE IF NOT EXISTS conversations (
    id INTEGER PRIMARY KEY AUTOINCREMENT, agent_id TEXT, session_id TEXT, ts TEXT, role TEXT, content TEXT, json TEXT
);
CREATE TABLE IF NOT EXISTS artifacts (
    run_id TEXT, rel_path TEXT, kind TEXT, created_at TEXT, bytes INTEGER, PRIMARY KEY (run_id, rel_path)
);
"""


class Database:
    _locks: dict[str, threading.Lock] = {}

    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = Database._locks.setdefault(str(self.path), threading.Lock())
        with self.conn() as c:
            c.executescript(SCHEMA)

    @contextmanager
    def conn(self) -> Iterator[sqlite3.Connection]:
        con = sqlite3.connect(self.path, timeout=30)
        con.row_factory = sqlite3.Row
        try:
            con.execute("PRAGMA journal_mode=WAL")
            con.execute("PRAGMA foreign_keys=ON")
            yield con
            con.commit()
        finally:
            con.close()

    def execute(self, sql: str, params: tuple | list = ()) -> None:
        with self._lock, self.conn() as c:
            c.execute(sql, params)

    def query(self, sql: str, params: tuple | list = ()) -> list[dict[str, Any]]:
        with self.conn() as c:
            return [dict(r) for r in c.execute(sql, params).fetchall()]

    def one(self, sql: str, params: tuple | list = ()) -> Optional[dict[str, Any]]:
        rows = self.query(sql, params)
        return rows[0] if rows else None

    # ------------------------------------------------------------------ runs
    def create_run(self, run_id: str, brief: str, mode: str, settings: dict, run_dir: str) -> None:
        now = utcnow()
        self.execute(
            "INSERT OR REPLACE INTO runs (run_id, created_at, updated_at, status, mode, brief, settings_json, run_dir) VALUES (?,?,?,?,?,?,?,?)",
            (run_id, now, now, "created", mode, brief, json.dumps(settings, default=str), run_dir),
        )

    def update_run(self, run_id: str, **fields: Any) -> None:
        if not fields:
            return
        fields["updated_at"] = utcnow()
        cols = ", ".join(f"{k}=?" for k in fields)
        vals = [json.dumps(v, default=str) if isinstance(v, (dict, list)) else v for v in fields.values()]
        self.execute(f"UPDATE runs SET {cols} WHERE run_id=?", (*vals, run_id))

    def get_run(self, run_id: str) -> Optional[dict[str, Any]]:
        return self.one("SELECT * FROM runs WHERE run_id=?", (run_id,))

    def list_runs(self) -> list[dict[str, Any]]:
        return self.query("SELECT * FROM runs ORDER BY created_at DESC")

    # ------------------------------------------------------------------ stages / logs
    def init_stages(self, run_id: str, stages: list[str]) -> None:
        with self._lock, self.conn() as c:
            for i, s in enumerate(stages):
                c.execute(
                    "INSERT OR IGNORE INTO stages (run_id, stage, ord, status) VALUES (?,?,?,?)", (run_id, s, i, "pending")
                )

    def set_stage(self, run_id: str, stage: str, status: str, summary: Optional[str] = None, details: Any = None) -> None:
        now = utcnow()
        row = self.one("SELECT started_at, status FROM stages WHERE run_id=? AND stage=?", (run_id, stage))
        started = row["started_at"] if row and row["started_at"] else None
        if status == "running" and not (row and row["status"] == "running"):
            started = now  # progress updates within a running stage keep the original start time
        ended = now if status in ("completed", "failed", "skipped") else None
        self.execute(
            "UPDATE stages SET status=?, started_at=?, ended_at=?, summary=COALESCE(?, summary), details_json=COALESCE(?, details_json) WHERE run_id=? AND stage=?",
            (status, started, ended, summary, json.dumps(details, default=str) if details is not None else None, run_id, stage),
        )

    def stages(self, run_id: str) -> list[dict[str, Any]]:
        return self.query("SELECT * FROM stages WHERE run_id=? ORDER BY ord", (run_id,))

    def log(self, run_id: str, level: str, stage: str, message: str) -> None:
        self.execute("INSERT INTO logs (run_id, ts, level, stage, message) VALUES (?,?,?,?,?)", (run_id, utcnow(), level, stage, message))

    def logs(self, run_id: str, limit: int = 500) -> list[dict[str, Any]]:
        return self.query("SELECT * FROM logs WHERE run_id=? ORDER BY id DESC LIMIT ?", (run_id, limit))

    # ------------------------------------------------------------------ generic JSON-ish tables
    def save_documents(self, run_id: str, records: list[Any]) -> None:
        with self._lock, self.conn() as c:
            for r in records:
                c.execute(
                    "INSERT OR REPLACE INTO documents VALUES (?,?,?,?,?,?,?,?,?,?)",
                    (run_id, r.doc_id, r.filename, r.doc_type, r.status, r.message, r.sha256, r.pages, r.chunks, r.size_bytes),
                )

    def save_requirements(self, run_id: str, req_json: str) -> None:
        self.execute("INSERT OR REPLACE INTO requirements VALUES (?,?,?)", (run_id, req_json, utcnow()))

    def save_groundability(self, run_id: str, rows: list[Any]) -> None:
        with self._lock, self.conn() as c:
            c.execute("DELETE FROM groundability WHERE run_id=?", (run_id,))
            for i, r in enumerate(rows):
                c.execute(
                    "INSERT INTO groundability VALUES (?,?,?,?,?,?,?,?,?)",
                    (run_id, i, r.requirement, r.kind, r.status.value, r.max_similarity, r.action, r.rationale,
                     json.dumps([e.model_dump() for e in r.evidence])),
                )

    def save_agent(self, agent: Any, path: str, score: Optional[float], iteration: int) -> None:
        with self._lock, self.conn() as c:
            c.execute(
                "INSERT OR REPLACE INTO agents VALUES (?,?,?,?,?,?,?,?)",
                (agent.agent_id, agent.source_run_id, agent.name, agent.version, agent.created_at, path, score, ",".join(agent.tool_names)),
            )
            c.execute(
                "INSERT OR REPLACE INTO agent_versions VALUES (?,?,?,?,?,?)",
                (agent.agent_id, agent.version, iteration, score, agent.model_dump_json(), utcnow()),
            )

    def list_agents(self) -> list[dict[str, Any]]:
        return self.query("SELECT a.*, r.status AS run_status FROM agents a LEFT JOIN runs r ON a.run_id=r.run_id ORDER BY created_at DESC")

    def save_tool_decisions(self, run_id: str, decisions: list[Any]) -> None:
        with self._lock, self.conn() as c:
            for d in decisions:
                c.execute("INSERT OR REPLACE INTO tool_decisions VALUES (?,?,?,?,?)", (run_id, d.name, int(d.selected), d.rationale, d.evidence))

    def save_cases(self, run_id: str, cases: list[Any]) -> None:
        with self._lock, self.conn() as c:
            c.execute("DELETE FROM eval_cases WHERE run_id=?", (run_id,))
            for k in cases:
                c.execute(
                    "INSERT INTO eval_cases VALUES (?,?,?,?,?,?)",
                    (run_id, k.case_id, k.case_type, k.expected_behavior, k.question, k.model_dump_json()),
                )

    def save_results(self, run_id: str, iteration: int, results: list[Any]) -> None:
        with self._lock, self.conn() as c:
            for r in results:
                c.execute(
                    "INSERT OR REPLACE INTO eval_results VALUES (?,?,?,?,?,?,?)",
                    (run_id, iteration, r.case_id, r.verdict, r.score, r.failure_category, r.model_dump_json()),
                )

    def save_iteration(self, run_id: str, it: Any) -> None:
        self.execute(
            "INSERT OR REPLACE INTO iterations VALUES (?,?,?,?,?,?,?)",
            (run_id, it.iteration, it.previous_score, it.new_score, it.score_delta, int(it.accepted), it.model_dump_json()),
        )

    def add_message(self, agent_id: str, session_id: str, role: str, content: str, payload: Any = None) -> None:
        self.execute(
            "INSERT INTO conversations (agent_id, session_id, ts, role, content, json) VALUES (?,?,?,?,?,?)",
            (agent_id, session_id, utcnow(), role, content, json.dumps(payload, default=str) if payload is not None else None),
        )

    def register_artifact(self, run_id: str, rel_path: str, kind: str, size: int) -> None:
        self.execute("INSERT OR REPLACE INTO artifacts VALUES (?,?,?,?,?)", (run_id, rel_path, kind, utcnow(), size))

    def artifacts(self, run_id: str) -> list[dict[str, Any]]:
        return self.query("SELECT * FROM artifacts WHERE run_id=? ORDER BY rel_path", (run_id,))
