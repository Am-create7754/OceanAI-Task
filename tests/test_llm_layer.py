import json

import pytest

from forgeai.llm.base import LLMError, TrackedLLM
from forgeai.llm.providers import OllamaProvider
from forgeai.llm.structured import extract_json, generate_json
from tests.fakes import FakeProvider


class _FakeStream:
    def __init__(self, pieces, done_meta=None):
        self.status_code = 200
        self.pieces = pieces
        self.done_meta = done_meta
        self.closed = False
        self.consumed = 0

    def iter_lines(self):
        for p in self.pieces:
            self.consumed += 1
            yield json.dumps({"message": {"content": p}, "done": False}).encode()
        if self.done_meta:
            yield json.dumps({"message": {"content": ""}, "done": True, **self.done_meta}).encode()

    def close(self):
        self.closed = True


def test_ollama_stream_stops_when_json_complete(monkeypatch):
    # model closes the object, then would emit 500 whitespace tokens
    stream = _FakeStream(['{"a": ', '"x}y"', ', "b": [1, 2]', "}"] + ["\n"] * 500)
    monkeypatch.setattr("forgeai.llm.providers.requests.post", lambda *a, **k: stream)
    resp = OllamaProvider("m").complete([{"role": "user", "content": "hi"}], json_mode=True)
    assert json.loads(resp.text) == {"a": "x}y", "b": [1, 2]}  # brace inside a string does not end early
    assert stream.consumed == 4 and stream.closed


def test_ollama_stream_stops_on_whitespace_run(monkeypatch):
    stream = _FakeStream(["{"] + [" "] * 200)
    monkeypatch.setattr("forgeai.llm.providers.requests.post", lambda *a, **k: stream)
    OllamaProvider("m").complete([{"role": "user", "content": "hi"}], json_mode=True)
    assert stream.consumed < 50


def test_ollama_plain_text_reads_until_done(monkeypatch):
    stream = _FakeStream(["Hello ", "world"], {"prompt_eval_count": 12, "eval_count": 2})
    monkeypatch.setattr("forgeai.llm.providers.requests.post", lambda *a, **k: stream)
    r = OllamaProvider("m").complete([{"role": "user", "content": "hi"}])
    assert r.text == "Hello world" and r.tokens_in == 12


def test_rate_limit_waits_and_retries(monkeypatch):
    from forgeai.llm.base import LLMResponse, RateLimited

    sleeps = []
    monkeypatch.setattr("forgeai.llm.base.time.sleep", lambda s: sleeps.append(s))

    class Flaky:
        name, model, n = "api", "m", 0

        def complete(self, messages, **kw):
            self.n += 1
            if self.n <= 4:  # more 429s than normal retries: must still succeed
                raise RateLimited("slow down", retry_after=3)
            return LLMResponse(text="ok", model="m")

    assert TrackedLLM(Flaky(), retries=1).complete([{"role": "user", "content": "x"}]).text == "ok"
    assert sleeps == [3, 3, 3, 3]


def test_retry_after_header_parsing():
    from forgeai.llm.providers import _retry_after

    class R:
        def __init__(self, h):
            self.headers = h

    assert _retry_after(R({"retry-after": "7"})) == 7.0
    assert _retry_after(R({"x-ratelimit-reset-tokens": "1m2.5s"})) == 62.5
    assert _retry_after(R({})) == 10.0


def test_extract_json_variants():
    assert extract_json('Sure! ```json\n{"a": 1,}\n```') == {"a": 1}
    assert extract_json('prefix {"a": [1, 2]} suffix') == {"a": [1, 2]}
    with pytest.raises(ValueError):
        extract_json("no json here")


def test_generate_json_repair_then_fail():
    class Bad(FakeProvider):
        def _route(self, system, p):
            return "not json at all"

    with pytest.raises(LLMError):
        generate_json(TrackedLLM(Bad(), retries=0), "critic_patch", purpose="t", retries=1)
