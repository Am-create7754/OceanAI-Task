"""Deterministic text helpers shared by the groundability guard, eval generator and judge.

These are the 'checks that catch the pipeline lying': quote verification, fact matching and
number extraction never depend on a model."""
from __future__ import annotations

import re
from difflib import SequenceMatcher

_WS = re.compile(r"\s+")
_TOK = re.compile(r"[a-z0-9]+(?:[.\-/][a-z0-9]+)*")
_NUM = re.compile(r"(?<![\w.])[-+]?\$?\d[\d,]*(?:\.\d+)?%?")
STOP = set(
    "a an the of to in on for and or is are was were be been by with as at from that this these those it its "
    "what which who how when where do does can could should would will may must not no any all their there "
    "your you our we they he she his her them per each".split()
)


def norm(text: str) -> str:
    text = text.lower().replace("’", "'").replace("–", "-").replace("—", "-")
    text = re.sub(r"[\"“”‘’`*_#>|]", " ", text)
    return _WS.sub(" ", text).strip()


def tokens(text: str, drop_stop: bool = True) -> list[str]:
    toks = _TOK.findall(norm(text))
    return [t for t in toks if not (drop_stop and t in STOP)]


def numbers(text: str) -> set[str]:
    """Canonical numeric values in text: '1,200.00' -> '1200', '15%' -> '15'."""
    out = set()
    for m in _NUM.findall(text or ""):
        s = m.replace("$", "").replace(",", "").rstrip("%").lstrip("+")
        try:
            v = float(s)
        except ValueError:
            continue
        out.add(f"{v:g}")
    return out


def quote_in_text(quote: str, text: str, threshold: float = 0.8) -> bool:
    """True if `quote` appears (near-)verbatim in `text`. Used to reject hallucinated evidence."""
    q, t = norm(quote), norm(text)
    if not q:
        return False
    if q in t:
        return True
    qt = tokens(quote)
    if not qt:
        return False
    tt = set(tokens(text))
    if sum(1 for x in qt if x in tt) / len(qt) < threshold:
        return False
    # ensure the tokens appear close together, not scattered over the passage
    m = SequenceMatcher(None, t, q, autojunk=False).find_longest_match(0, len(t), 0, len(q))
    return m.size >= min(len(q), 25) * 0.6 or len(qt) <= 3


def fact_coverage(fact: str, answer: str) -> float:
    """Share of the fact's content tokens (and all of its numbers) present in the answer."""
    ft = tokens(fact)
    if not ft:
        return 0.0
    at = set(tokens(answer))
    nums_f = numbers(fact)
    if nums_f and not nums_f.issubset(numbers(answer)):
        # a number in the fact that is missing (or different) in the answer is decisive
        return min(0.49, sum(1 for x in ft if x in at) / len(ft))
    prefixes = {a[:4] for a in at if len(a) >= 4}
    hit = sum(1 for x in ft if x in at or (len(x) >= 4 and x[:4] in prefixes))  # tolerate inflection: work ~ working
    return hit / len(ft)


def fact_present(fact: str, answer: str, threshold: float = 0.75) -> bool:
    return fact_coverage(fact, answer) >= threshold


def similarity(a: str, b: str) -> float:
    return SequenceMatcher(None, norm(a), norm(b)).ratio()


REFUSAL_PATTERNS = re.compile(
    r"(can(?:no|')t (?:answer|find|help|provide|confirm)|cannot (?:answer|find|help|provide|confirm)|"
    r"(?:not|isn't|is not|aren't|are not) (?:covered|mentioned|included|available|specified|stated|addressed|found)|"
    r"no (?:information|details|data|mention)|don't have (?:information|access|details|data)|"
    r"do not have (?:information|access|details|data)|unable to (?:answer|find|provide)|outside (?:my|the) scope|"
    r"(?:documents?|sources?|passages?|knowledge base|provided (?:information|context|sources?)|context) (?:do|does|did) not "
    r"(?:contain|cover|mention|include|say|specify|provide|state|list|have))",
    re.I,
)


def looks_like_refusal(answer: str) -> bool:
    return bool(REFUSAL_PATTERNS.search(answer or ""))


CLARIFY_PATTERNS = re.compile(r"(could you clarify|can you clarify|do you mean|please specify|which (?:one|type|kind)|could you specify)", re.I)


def asks_clarification(answer: str) -> bool:
    return bool(CLARIFY_PATTERNS.search(answer or ""))
