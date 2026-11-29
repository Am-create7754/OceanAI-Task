"""Visual system for the ForgeAI console: one CSS block, a few HTML helpers, and Plotly defaults.

Colours: deep navy surfaces, one cyan accent for interaction, status colours reserved for state
(always paired with a text label), categorical series colours from a CVD-validated dark palette."""
from __future__ import annotations

import html
from typing import Optional

import plotly.graph_objects as go
import streamlit as st

SURFACE = "#0b1220"
PANEL = "#111a2e"
BORDER = "#1e2a44"
TEXT = "#e2e8f0"
MUTED = "#8b9ab4"
ACCENT = "#38bdf8"
# validated dark-mode categorical slots (blue, orange, aqua) - fixed order, never cycled
SERIES = ["#3987e5", "#d95926", "#199e70"]
STATUS = {"good": "#22c55e", "warn": "#f59e0b", "bad": "#ef4444", "idle": "#64748b", "run": "#38bdf8"}

CSS = f"""
<style>
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&family=JetBrains+Mono:wght@400;500&display=swap');
html, body, [class*="css"], .stMarkdown, .stText {{ font-family: 'Inter', system-ui, sans-serif; }}
code, pre, .mono {{ font-family: 'JetBrains Mono', ui-monospace, monospace !important; }}
.block-container {{ padding-top: 4.5rem; padding-bottom: 3rem; max-width: 1320px; }}
[data-testid="stSidebar"] {{ background: #0a1020; border-right: 1px solid {BORDER}; }}
[data-testid="stSidebar"] .stMarkdown p {{ color: {MUTED}; }}
h1, h2, h3 {{ letter-spacing: -0.01em; }}
h1 {{ font-weight: 700; font-size: 1.75rem !important; }}
.fg-eyebrow {{ color: {ACCENT}; font-size: .72rem; font-weight: 600; letter-spacing: .14em; text-transform: uppercase; margin-bottom: .2rem; margin-top: .25rem; line-height: 1.4; }}
.fg-sub {{ color: {MUTED}; margin-top: -.4rem; margin-bottom: 1.2rem; font-size: .95rem; }}
.fg-card {{ background: {PANEL}; border: 1px solid {BORDER}; border-radius: 10px; padding: 16px 18px; height: 100%; }}
.fg-kpi-label {{ color: {MUTED}; font-size: .78rem; font-weight: 500; text-transform: uppercase; letter-spacing: .06em; }}
.fg-kpi-value {{ color: {TEXT}; font-size: 1.85rem; font-weight: 650; line-height: 1.2; margin-top: 4px; font-variant-numeric: tabular-nums; }}
.fg-kpi-note {{ color: {MUTED}; font-size: .8rem; margin-top: 2px; }}
.fg-pill {{ display: inline-flex; align-items: center; gap: 6px; padding: 2px 10px; border-radius: 999px; font-size: .75rem; font-weight: 600;
           border: 1px solid; white-space: nowrap; }}
.fg-pill .dot {{ width: 7px; height: 7px; border-radius: 50%; display: inline-block; }}
.fg-stage {{ display: grid; grid-template-columns: 26px 1fr auto; gap: 10px; align-items: start; padding: 10px 0; border-bottom: 1px solid {BORDER}; }}
.fg-stage:last-child {{ border-bottom: none; }}
.fg-stage-ico {{ width: 22px; height: 22px; border-radius: 50%; display: flex; align-items: center; justify-content: center; font-size: .72rem; font-weight: 700; color: {SURFACE}; }}
.fg-stage-name {{ font-weight: 600; color: {TEXT}; }}
.fg-stage-sum {{ color: {MUTED}; font-size: .85rem; margin-top: 2px; }}
.fg-stage-time {{ color: {MUTED}; font-size: .75rem; font-family: 'JetBrains Mono', monospace; text-align: right; }}
.fg-pipe {{ display: flex; flex-wrap: wrap; gap: 6px; align-items: center; margin: 6px 0 4px; }}
.fg-pipe span.step {{ background: #0f1830; border: 1px solid {BORDER}; color: {TEXT}; padding: 5px 10px; border-radius: 6px; font-size: .8rem; }}
.fg-pipe span.arrow {{ color: {MUTED}; font-size: .8rem; }}
.fg-quote {{ border-left: 3px solid {ACCENT}; padding: 6px 12px; background: #0f1830; border-radius: 0 6px 6px 0; color: {TEXT}; font-size: .9rem; }}
.fg-cite {{ background: #0f1830; border: 1px solid {BORDER}; border-radius: 8px; padding: 8px 12px; margin-bottom: 6px; font-size: .85rem; }}
.fg-cite b {{ color: {ACCENT}; }}
.fg-empty {{ border: 1px dashed {BORDER}; border-radius: 10px; padding: 36px; text-align: center; color: {MUTED}; }}
div[data-testid="stMetric"] {{ background: {PANEL}; border: 1px solid {BORDER}; border-radius: 10px; padding: 12px 16px; }}
div[data-testid="stExpander"] {{ border: 1px solid {BORDER}; border-radius: 8px; }}
.stTabs [data-baseweb="tab-list"] {{ gap: 4px; }}
.stTabs [data-baseweb="tab"] {{ padding: 6px 14px; }}
</style>
"""


def apply() -> None:
    st.markdown(CSS, unsafe_allow_html=True)


def header(eyebrow: str, title: str, sub: str = "") -> None:
    st.markdown(f'<div class="fg-eyebrow">{html.escape(eyebrow)}</div>', unsafe_allow_html=True)
    st.markdown(f"# {title}")
    if sub:
        st.markdown(f'<div class="fg-sub">{html.escape(sub)}</div>', unsafe_allow_html=True)


def kpi(label: str, value: str, note: str = "") -> str:
    return (f'<div class="fg-card"><div class="fg-kpi-label">{html.escape(label)}</div>'
            f'<div class="fg-kpi-value">{html.escape(value)}</div>'
            + (f'<div class="fg-kpi-note">{html.escape(note)}</div>' if note else "") + "</div>")


def kpi_row(items: list[tuple[str, str, str]]) -> None:
    cols = st.columns(len(items))
    for c, (label, value, note) in zip(cols, items):
        c.markdown(kpi(label, value, note), unsafe_allow_html=True)


_STATUS_MAP = {
    "completed": ("good", "Completed"), "pass": ("good", "Pass"), "supported": ("good", "Supported"), "answered": ("good", "Answered"),
    "running": ("run", "Running"), "queued": ("run", "Queued"), "created": ("idle", "Created"),
    "pending": ("idle", "Pending"), "skipped": ("idle", "Skipped"), "awaiting_input": ("warn", "Awaiting input"),
    "partial": ("warn", "Partial"), "partially_supported": ("warn", "Partial"), "requires_clarification": ("warn", "Clarify"),
    "failed": ("bad", "Failed"), "fail": ("bad", "Fail"), "unsupported": ("bad", "Unsupported"), "refused": ("idle", "Refused"),
    "error": ("bad", "Error"),
}


def pill(status: str, label: Optional[str] = None) -> str:
    key = (status or "").split(":")[0]
    tone, default = _STATUS_MAP.get(key, ("idle", key.replace("_", " ").title() or "-"))
    c = STATUS[tone]
    return (f'<span class="fg-pill" style="color:{c};border-color:{c}55;background:{c}14">'
            f'<span class="dot" style="background:{c}"></span>{html.escape(label or default)}</span>')


def empty(msg: str) -> None:
    st.markdown(f'<div class="fg-empty">{html.escape(msg)}</div>', unsafe_allow_html=True)


def pct(v: Optional[float]) -> str:
    return "-" if v is None else f"{v * 100:.1f}%"


def style_fig(fig: go.Figure, height: int = 320, legend: bool = True) -> go.Figure:
    fig.update_layout(
        height=height, margin=dict(l=8, r=8, t=36, b=8), paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
        font=dict(family="Inter, sans-serif", color=TEXT, size=12), title_font=dict(size=14, color=TEXT),
        showlegend=legend, legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1, font=dict(color=MUTED)),
        hoverlabel=dict(bgcolor=PANEL, bordercolor=BORDER, font=dict(color=TEXT)), bargap=0.35, bargroupgap=0.08,
    )
    fig.update_xaxes(gridcolor="#1a2540", zerolinecolor=BORDER, linecolor=BORDER, tickfont=dict(color=MUTED))
    fig.update_yaxes(gridcolor="#1a2540", zerolinecolor=BORDER, linecolor=BORDER, tickfont=dict(color=MUTED))
    return fig
