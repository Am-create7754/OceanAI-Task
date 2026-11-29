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

/* ---- polish ---------------------------------------------------------------- */
.stApp {{ background: radial-gradient(1200px 500px at 15% -10%, rgba(56,189,248,.10), transparent 60%),
                     radial-gradient(900px 400px at 95% 0%, rgba(57,135,229,.08), transparent 60%), {SURFACE}; }}
header[data-testid="stHeader"] {{ background: transparent; }}
footer, [data-testid="stStatusWidget"] {{ visibility: hidden; }}
.fg-card {{ transition: border-color .15s ease, transform .15s ease; }}
.fg-card:hover {{ border-color: #2c3d63; }}
div.stButton > button, a[data-testid="stPageLink-NavLink"] {{ border-radius: 8px; }}
div.stButton > button[kind="primary"] {{ background: linear-gradient(90deg, #38bdf8, #3987e5); border: 0; color: #06101f; font-weight: 650; }}
div.stButton > button[kind="primary"]:hover {{ filter: brightness(1.08); }}
a[data-testid="stPageLink-NavLink"] {{ background: #0f1830; border: 1px solid {BORDER}; padding: 6px 12px; }}
a[data-testid="stPageLink-NavLink"]:hover {{ border-color: {ACCENT}; background: #12203d; }}

/* hero */
.fg-hero {{ background: linear-gradient(135deg, rgba(56,189,248,.10), rgba(57,135,229,.04) 45%, rgba(17,26,46,.6));
           border: 1px solid #22355c; border-radius: 16px; padding: 28px 30px 22px; margin-bottom: 14px; }}
.fg-hero h1 {{ font-size: 2.15rem !important; margin: 4px 0 6px; line-height: 1.15; }}
.fg-hero .lead {{ color: #c3cee0; font-size: 1.05rem; max-width: 860px; line-height: 1.55; }}
.fg-chips {{ display: flex; flex-wrap: wrap; gap: 8px; margin-top: 14px; }}
.fg-chip {{ background: rgba(15,24,48,.85); border: 1px solid {BORDER}; color: #c3cee0; border-radius: 999px; padding: 4px 12px; font-size: .8rem; }}
.fg-chip b {{ color: {ACCENT}; font-weight: 600; }}

/* step cards */
.fg-step {{ background: {PANEL}; border: 1px solid {BORDER}; border-radius: 12px; padding: 16px 18px; height: 215px; overflow: hidden; box-sizing: border-box; }}
.fg-step .num {{ width: 28px; height: 28px; border-radius: 50%; background: rgba(56,189,248,.15); color: {ACCENT};
                 display: inline-flex; align-items: center; justify-content: center; font-weight: 700; font-size: .85rem; margin-right: 8px; }}
.fg-step .t {{ font-weight: 650; color: {TEXT}; font-size: 1rem; }}
.fg-step .time {{ color: {MUTED}; font-size: .78rem; margin-left: 6px; }}
.fg-step p {{ color: #aab6cc; font-size: .88rem; margin: 10px 0 0; line-height: 1.5; }}

/* agent cards */
.fg-agent {{ background: {PANEL}; border: 1px solid {BORDER}; border-radius: 14px; padding: 18px 18px 16px; height: 300px; box-sizing: border-box;
             display: flex; flex-direction: column; overflow: hidden; margin-bottom: 10px; }}
.fg-agent .top {{ display: flex; justify-content: space-between; align-items: start; gap: 8px; }}
.fg-agent .name {{ font-size: 1.12rem; font-weight: 700; color: {TEXT}; }}
.fg-agent .kind {{ color: {MUTED}; font-size: .8rem; margin-top: 2px; }}
.fg-agent .score {{ font-size: 2rem; font-weight: 700; color: {TEXT}; line-height: 1; margin-top: 14px; font-variant-numeric: tabular-nums; }}
.fg-agent .delta {{ color: {MUTED}; font-size: .8rem; margin-left: 6px; }}
.fg-agent .brief {{ color: #aab6cc; font-size: .84rem; margin-top: 10px; line-height: 1.45; display: -webkit-box; -webkit-line-clamp: 3; -webkit-box-orient: vertical; overflow: hidden; }}
.fg-agent .tags {{ display: flex; flex-wrap: wrap; gap: 6px; margin-top: auto; padding-top: 10px; max-height: 64px; overflow: hidden; }}
.fg-tag {{ background: #0f1830; border: 1px solid {BORDER}; color: #c3cee0; border-radius: 6px; padding: 2px 8px; font-size: .74rem; }}
.fg-bar {{ height: 6px; background: #1a2540; border-radius: 4px; margin-top: 8px; overflow: hidden; }}
@media (max-width: 1100px) {{ .fg-agent, .fg-step {{ height: auto; min-height: 0; }} }}
.fg-bar > span {{ display: block; height: 100%; background: linear-gradient(90deg, #38bdf8, #3987e5); border-radius: 4px; }}

/* pipeline (numbered) */
.fg-flow {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(120px, 1fr)); gap: 8px; margin: 6px 0 2px; }}
.fg-flow .s {{ background: {PANEL}; border: 1px solid {BORDER}; border-radius: 10px; padding: 10px 10px 9px; }}
.fg-flow .n {{ color: {ACCENT}; font-size: .72rem; font-weight: 700; letter-spacing: .08em; }}
.fg-flow .l {{ color: {TEXT}; font-size: .86rem; font-weight: 600; margin-top: 2px; }}
.fg-flow .d {{ color: {MUTED}; font-size: .75rem; margin-top: 2px; line-height: 1.35; }}

/* focus panel: the one most important thing on a page (wrap with st.container(key="focus_<name>")) */
[class*="st-key-focus"] {{ background: linear-gradient(135deg, rgba(56,189,248,.10), rgba(17,26,46,.92) 55%);
    border: 1px solid rgba(56,189,248,.40); border-radius: 16px; padding: 20px 22px 16px;
    box-shadow: 0 0 0 4px rgba(56,189,248,.06), 0 12px 40px rgba(0,0,0,.35); }}
.fg-focus-title {{ font-size: 1.2rem; font-weight: 700; color: {TEXT}; margin: 0 0 2px; }}
.fg-focus-sub {{ color: #aab6cc; font-size: .88rem; margin: 0 0 12px; }}
.fg-big-num {{ font-size: 2.6rem; font-weight: 750; color: {TEXT}; line-height: 1.05; font-variant-numeric: tabular-nums; }}
.fg-big-label {{ color: {MUTED}; font-size: .8rem; text-transform: uppercase; letter-spacing: .08em; font-weight: 600; }}
.fg-big-note {{ color: #aab6cc; font-size: .86rem; margin-top: 4px; }}
.fg-progress {{ height: 8px; background: #1a2540; border-radius: 6px; overflow: hidden; margin: 10px 0 4px; }}
.fg-progress > span {{ display: block; height: 100%; background: linear-gradient(90deg, #38bdf8, #3987e5); border-radius: 6px; transition: width .4s ease; }}

/* glass sidebar: a slim, see-through panel that blends into the page instead of a solid block.
   It still pushes the page when open (Streamlit default) and gives the full width back when closed. */
section[data-testid="stSidebar"] {{
    background: linear-gradient(180deg, rgba(56,189,248,.045), rgba(11,18,32,.12) 40%, rgba(11,18,32,.04)) !important;
    backdrop-filter: blur(16px) saturate(140%); -webkit-backdrop-filter: blur(16px) saturate(140%);
    border-right: 1px solid rgba(148,180,230,.10) !important; }}
section[data-testid="stSidebar"][data-collapsed="false"] {{ min-width: 250px !important; max-width: 250px !important; width: 250px !important; }}
[data-testid="stSidebarContent"] {{ background: transparent !important; }}
[data-testid="stSidebarResizeHandle"] {{ display: none; }}
[data-testid="stSidebarHeader"] {{ padding-bottom: .4rem; }}
/* section labels: small, quiet */
[data-testid="stNavSectionHeader"] {{ color: rgba(139,154,180,.75) !important; font-size: .68rem !important; font-weight: 600 !important;
    text-transform: uppercase; letter-spacing: .12em; margin: 14px 0 4px 6px !important; }}
[data-testid="stNavSectionHeader"] * {{ font-size: .68rem !important; color: rgba(139,154,180,.75) !important; }}
/* nav links: transparent until hovered; the current page gets a slim cyan bar */
[data-testid="stSidebarNavLink"] {{ background: transparent !important; border-radius: 8px; border-left: 2px solid transparent;
    padding-top: 6px !important; padding-bottom: 6px !important; transition: background .15s ease, border-color .15s ease; }}
[data-testid="stSidebarNavLink"] span {{ color: rgba(203,213,230,.78) !important; font-size: .9rem; }}
[data-testid="stSidebarNavLink"]:hover {{ background: rgba(56,189,248,.06) !important; }}
[data-testid="stSidebarNavLink"]:hover span {{ color: {TEXT} !important; }}
[data-testid="stSidebarNavLink"][aria-current="page"] {{ background: rgba(56,189,248,.09) !important; border-left-color: {ACCENT}; }}
[data-testid="stSidebarNavLink"][aria-current="page"] span {{ color: {TEXT} !important; font-weight: 600; }}
[data-testid="stSidebarNavSeparator"] {{ border-color: rgba(148,180,230,.08) !important; }}
[data-testid="stSidebarUserContent"] {{ padding-top: .5rem; }}

/* sidebar brand */
.fg-brand {{ display: flex; align-items: center; gap: 10px; padding: 2px 0 10px; }}
.fg-brand .logo {{ width: 34px; height: 34px; border-radius: 9px; background: linear-gradient(135deg, #38bdf8, #3987e5);
                  display: flex; align-items: center; justify-content: center; color: #06101f; font-weight: 800; font-size: 1rem; }}
.fg-brand .nm {{ color: {TEXT}; font-weight: 700; font-size: 1.02rem; line-height: 1.1; }}
.fg-brand .tg {{ color: {MUTED}; font-size: .74rem; }}
.fg-side-note {{ color: rgba(139,154,180,.8); font-size: .74rem; line-height: 1.45; border-top: 1px solid rgba(148,180,230,.08); padding-top: 10px; margin-top: 6px; }}
.fg-side-note a {{ color: {ACCENT}; text-decoration: none; }}
.fg-showing {{ background: rgba(56,189,248,.07); border: 1px solid #22355c; border-radius: 8px; padding: 7px 12px; color: #c3cee0; font-size: .85rem; margin: -4px 0 14px; }}
.fg-showing b {{ color: {TEXT}; }}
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


def focus_head(title: str, sub: str = "") -> None:
    """Title + one-line explanation at the top of a focus panel."""
    st.markdown(f'<div class="fg-focus-title">{html.escape(title)}</div>' + (f'<div class="fg-focus-sub">{sub}</div>' if sub else ""),
                unsafe_allow_html=True)


def big_stat(label: str, value: str, note: str = "") -> str:
    return (f'<div class="fg-big-label">{html.escape(label)}</div><div class="fg-big-num">{html.escape(value)}</div>'
            + (f'<div class="fg-big-note">{note}</div>' if note else ""))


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
