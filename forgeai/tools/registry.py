"""The tool registry the factory selects from. Each tool declares a schema, a permission profile and a
sandboxed implementation. There is deliberately no generic code-execution tool."""
from __future__ import annotations

import ast
import csv
import io
import logging
import math
import operator
import re
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Optional

import requests

from forgeai.schemas import ToolCall

log = logging.getLogger(__name__)


class ToolError(RuntimeError):
    pass


@dataclass
class ToolSpec:
    name: str
    description: str
    when_to_use: str
    input_schema: dict[str, Any]
    output_schema: dict[str, Any]
    default_permissions: dict[str, Any]
    run: Callable[[dict[str, Any], "ToolContext"], Any]
    needs_network: bool = False


@dataclass
class ToolContext:
    csv_files: list[Path] = field(default_factory=list)
    permissions: dict[str, dict[str, Any]] = field(default_factory=dict)
    http_timeout: int = 10


# ----------------------------------------------------------------------------- calculator
_OPS: dict[type, Callable] = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
    ast.USub: operator.neg,
    ast.UAdd: operator.pos,
}
_FUNCS = {"round": round, "abs": abs, "min": min, "max": max, "sqrt": math.sqrt, "ceil": math.ceil, "floor": math.floor}


def safe_eval(expr: str) -> float:
    expr = expr.replace("^", "**").replace("×", "*").replace("$", "")
    expr = re.sub(r"(?<=\d),(?=\d{3}\b)", "", expr)  # thousands separators
    expr = re.sub(r"(?<=[\d)])\s*[xX]\s*(?=[\d(])", "*", expr)
    expr = re.sub(r"(\d+(?:\.\d+)?)\s*%", r"(\1/100)", expr)
    if len(expr) > 200:
        raise ToolError("expression too long")
    tree = ast.parse(expr, mode="eval")

    def ev(node: ast.AST) -> Any:
        if isinstance(node, ast.Expression):
            return ev(node.body)
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
            return node.value
        if isinstance(node, ast.BinOp) and type(node.op) in _OPS:
            left, right = ev(node.left), ev(node.right)
            if isinstance(node.op, ast.Pow) and abs(right) > 12:
                raise ToolError("exponent too large")
            return _OPS[type(node.op)](left, right)
        if isinstance(node, ast.UnaryOp) and type(node.op) in _OPS:
            return _OPS[type(node.op)](ev(node.operand))
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in _FUNCS and not node.keywords:
            return _FUNCS[node.func.id](*[ev(a) for a in node.args])
        raise ToolError(f"unsupported expression element: {type(node).__name__}")

    return ev(tree)


def _calculator(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    expr = str(args.get("expression", "")).strip()
    if not expr:
        raise ToolError("missing 'expression'")
    value = safe_eval(expr)
    if isinstance(value, float):
        value = round(value, 6)
    return {"expression": expr, "result": value}


# ----------------------------------------------------------------------------- CSV lookup
def _load_csv(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    text = path.read_text(encoding="utf-8-sig", errors="replace")
    try:
        dialect = csv.Sniffer().sniff(text[:4096], delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel
    reader = csv.DictReader(io.StringIO(text), dialect=dialect)
    header = [h.strip() for h in reader.fieldnames or []]
    rows = [{(k or "").strip(): (v or "").strip() for k, v in r.items()} for r in reader]
    return header, rows


def _num(v: str) -> Optional[float]:
    try:
        return float(re.sub(r"[^\d.\-]", "", v)) if re.search(r"\d", v or "") else None
    except ValueError:
        return None


def _csv_lookup(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    """Search rows across permitted CSV files.

    args: query (free text / identifier), column + value (exact-ish filter), max_rows,
          numeric filter via column + op (<,<=,>,>=,=) + value.
    """
    perms = ctx.permissions.get("csv_lookup", {})
    max_rows = min(int(args.get("max_rows") or 5), int(perms.get("max_rows", 10)))
    query = str(args.get("query") or "").strip()
    column = str(args.get("column") or "").strip()
    value = str(args.get("value") or "").strip()
    op = str(args.get("op") or "").strip()
    if not ctx.csv_files:
        raise ToolError("no CSV data source is attached to this agent")
    results = []
    columns: dict[str, list[str]] = {}
    for path in ctx.csv_files:
        header, rows = _load_csv(path)
        columns[path.name] = header
        col = next((h for h in header if h.lower() == column.lower()), None) if column else None
        if col is None and column:
            col = next((h for h in header if column.lower() in h.lower()), None)
        qtoks = [t for t in re.findall(r"[a-z0-9]+(?:[-_/][a-z0-9]+)*", query.lower()) if len(t) > 1]
        for i, row in enumerate(rows, start=1):
            score = 0.0
            if col and value:
                cell = row.get(col, "")
                if op in ("<", "<=", ">", ">=") and _num(cell) is not None and _num(value) is not None:
                    a, b = _num(cell), _num(value)
                    ok = {"<": a < b, "<=": a <= b, ">": a > b, ">=": a >= b}[op]
                    if not ok:
                        continue
                    score += 1
                elif cell.lower() == value.lower():
                    score += 3
                elif value.lower() in cell.lower():
                    score += 2
                else:
                    continue
            if qtoks:
                blob = " ".join(row.values()).lower()
                hits = sum(1 for t in qtoks if t in blob)
                exact_id = any(t == v.lower() for t in qtoks for v in row.values())
                if hits == 0 and not (col and value):
                    continue
                score += hits / len(qtoks) + (2 if exact_id else 0)
            if not qtoks and not (col and value):
                continue
            results.append((score, path.name, i, row))
    results.sort(key=lambda r: -r[0])
    top = results[:max_rows]
    return {
        "matches": len(results),
        "returned": len(top),
        "rows": [{"source": src, "row": idx, **row} for _, src, idx, row in top],
        "columns": columns,
    }


# ----------------------------------------------------------------------------- date
def _current_date(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    now = datetime.now().astimezone()
    return {"date": now.date().isoformat(), "weekday": now.strftime("%A"), "time": now.strftime("%H:%M"), "timezone": str(now.tzinfo)}


# ----------------------------------------------------------------------------- weather (keyless public API)
def _weather(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    location = str(args.get("location", "")).strip()
    if not location:
        raise ToolError("missing 'location'")
    g = requests.get(
        "https://geocoding-api.open-meteo.com/v1/search", params={"name": location, "count": 1}, timeout=ctx.http_timeout
    )
    g.raise_for_status()
    hits = g.json().get("results") or []
    if not hits:
        raise ToolError(f"location '{location}' not found")
    lat, lon = hits[0]["latitude"], hits[0]["longitude"]
    w = requests.get(
        "https://api.open-meteo.com/v1/forecast",
        params={
            "latitude": lat,
            "longitude": lon,
            "current": "temperature_2m,wind_speed_10m,weather_code",
            "daily": "temperature_2m_max,temperature_2m_min,precipitation_sum,wind_speed_10m_max",
            "forecast_days": 3,
            "timezone": "auto",
        },
        timeout=ctx.http_timeout,
    )
    w.raise_for_status()
    data = w.json()
    return {"location": f"{hits[0].get('name')}, {hits[0].get('country', '')}", "current": data.get("current"), "daily": data.get("daily")}


REGISTRY: dict[str, ToolSpec] = {
    "calculator": ToolSpec(
        name="calculator",
        description="Evaluates arithmetic expressions safely (+ - * / ** %, round, min, max, sqrt). No code execution.",
        when_to_use="The agent must compute totals, quantities, percentages, prorations, durations or other arithmetic on numbers from the documents.",
        input_schema={"expression": "string, e.g. '12 * 45.50' or 'round(30 * 1.5 / 12, 2)'"},
        output_schema={"expression": "string", "result": "number"},
        default_permissions={"max_expression_length": 200},
        run=_calculator,
    ),
    "csv_lookup": ToolSpec(
        name="csv_lookup",
        description="Exact and keyword search over the agent's attached CSV tables (catalogues, price lists, registers). Read-only.",
        when_to_use="The knowledge base contains CSV/tabular data and users need to find, filter or compare specific records (IDs, part numbers, prices, quantities).",
        input_schema={
            "query": "free text or identifier to match in any column",
            "column": "optional column name to filter on",
            "value": "optional value for the column filter",
            "op": "optional numeric comparison for the column filter: < <= > >= =",
            "max_rows": "optional, default 5",
        },
        output_schema={"matches": "int", "rows": "list of row dicts with source + row number", "columns": "dict"},
        default_permissions={"read_only": True, "max_rows": 10, "allowed_files": []},
        run=_csv_lookup,
    ),
    "current_date": ToolSpec(
        name="current_date",
        description="Returns today's date, weekday and local time.",
        when_to_use="Answers depend on today's date: deadlines, notice periods counted from today, ages of records, 'how many days until'.",
        input_schema={},
        output_schema={"date": "YYYY-MM-DD", "weekday": "string", "time": "HH:MM"},
        default_permissions={},
        run=_current_date,
    ),
    "weather": ToolSpec(
        name="weather",
        description="Current conditions and 3-day forecast for a named place via the keyless Open-Meteo public API.",
        when_to_use="The agent's job explicitly involves live weather or forecast conditions (e.g. voyage planning, outdoor operations, travel conditions).",
        input_schema={"location": "place name, e.g. 'Rotterdam'"},
        output_schema={"location": "string", "current": "dict", "daily": "dict"},
        default_permissions={"network": "open-meteo.com only", "timeout_s": 10},
        run=_weather,
        needs_network=True,
    ),
}


def execute_tool(name: str, args: dict[str, Any], ctx: ToolContext, allowed: list[str]) -> ToolCall:
    """Run a tool if (and only if) the agent definition permits it. Errors are captured, not raised."""
    t0 = time.time()
    if name not in allowed:
        return ToolCall(tool=name, args=args, ok=False, error=f"tool '{name}' is not permitted for this agent")
    spec = REGISTRY.get(name)
    if spec is None:
        return ToolCall(tool=name, args=args, ok=False, error=f"unknown tool '{name}'")
    try:
        out = spec.run(args or {}, ctx)
        return ToolCall(tool=name, args=args, ok=True, output=out, latency_s=round(time.time() - t0, 3))
    except Exception as exc:
        log.info("tool %s failed: %s", name, exc)
        return ToolCall(tool=name, args=args, ok=False, error=f"{type(exc).__name__}: {exc}", latency_s=round(time.time() - t0, 3))


def registry_catalogue() -> str:
    return "\n".join(f"- {t.name}: {t.description} USE WHEN: {t.when_to_use}" for t in REGISTRY.values())
