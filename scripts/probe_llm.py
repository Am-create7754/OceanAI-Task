"""Diagnostic: time one real factory prompt against the configured local model.

    python scripts/probe_llm.py [prompt_name] [model]
Prints prompt/eval token counts and speeds so slow stages can be diagnosed instead of guessed."""
from __future__ import annotations

import sys
import time
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from forgeai.config import get_settings  # noqa: E402
from forgeai.documents.corpus import ingest_folder  # noqa: E402
from forgeai.prompts import render  # noqa: E402

name = sys.argv[1] if len(sys.argv) > 1 else "intake_analyze"
model = sys.argv[2] if len(sys.argv) > 2 else get_settings().llm_model
corpus = ingest_folder(Path("demos/hr_policy/documents"))
prompt = render(name, brief=Path("demos/hr_policy/brief.md").read_text(), profile=corpus.profile(), max_questions=5)
t0 = time.time()
r = requests.post("http://localhost:11434/api/chat", timeout=900, json={
    "model": model, "stream": False, "format": "json", "keep_alive": "30m",
    "messages": [{"role": "user", "content": prompt}], "options": {"temperature": 0.1, "num_predict": 1400, "num_ctx": 8192}})
d = r.json()
print(f"wall {time.time() - t0:.1f}s | prompt tokens {d.get('prompt_eval_count')} in {d.get('prompt_eval_duration', 0) / 1e9:.1f}s "
      f"| output tokens {d.get('eval_count')} in {d.get('eval_duration', 0) / 1e9:.1f}s | load {d.get('load_duration', 0) / 1e9:.1f}s")
print(d["message"]["content"][:1500])
