from __future__ import annotations

import base64
import bisect
import functools
import gc
import html
import io
import json
import math
import os
import random
import re
import shutil
import subprocess
import tempfile
import time
import uuid
import zipfile
from datetime import timedelta
from pathlib import Path

import streamlit as st
import streamlit.components.v1 as components

APP_NAME = "ClipStream Studio"
def _env_int(name: str, default: int, lo: int, hi: int) -> int:
    try:
        return max(lo, min(hi, int(float(os.getenv(name, "") or default))))
    except Exception:
        return default


# Upload ceiling the app enforces. Streamlit itself has its own server limit (server.maxUploadSize, 200 MB by default):
# the sidebar "Storage" panel shows both and can write the config file that raises it.
MAX_UPLOAD_MB = _env_int("CLIPSTREAM_MAX_UPLOAD_MB", 2048, 50, 20480)
MAX_SOURCE_VIDEOS = 3
MIN_CLIP_SECONDS = 3.0
MAX_CLIP_SECONDS = 900.0
LEGACY_WORK_DIR = Path(tempfile.gettempdir()) / "clipstream_studio"


def _resolve_data_root() -> Path:
    """Prefer a folder that survives restarts. Override with env CLIPSTREAM_DATA_DIR."""
    candidates: list[Path] = []
    env_dir = os.getenv("CLIPSTREAM_DATA_DIR", "").strip()
    if env_dir:
        candidates.append(Path(env_dir).expanduser())
    try:
        candidates.append(Path.home() / ".clipstream_studio")
    except Exception:
        pass
    candidates.append(LEGACY_WORK_DIR)
    for cand in candidates:
        try:
            cand.mkdir(parents=True, exist_ok=True)
            probe = cand / ".write_test"
            probe.write_text("ok", encoding="utf-8")
            probe.unlink()
            return cand
        except Exception:
            continue
    return Path(tempfile.gettempdir())


WORK_DIR = _resolve_data_root()
WORK_DIR.mkdir(parents=True, exist_ok=True)
WORKSPACES_ROOT = WORK_DIR / "workspaces"
WORKSPACES_ROOT.mkdir(parents=True, exist_ok=True)
VIDEO_EXTS = {".mp4", ".mov", ".mkv", ".webm", ".m4v"}

st.set_page_config(page_title=APP_NAME, page_icon="🎬", layout="wide")

# ----------------------------- UI & THEME -------------------------------
st.markdown("""
<style>
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800&display=swap');
:root{color-scheme:dark;--bg:#080b12;--card:#111726;--card2:#151c2e;--line:#27324a;--acc:#7c83ff;--acc2:#22d3a6;--txt:#f3f5fb;--mut:#9aa7bf}
html,body,.stApp,[class*="css"]{font-family:'Inter',system-ui,sans-serif}
.stApp{background:radial-gradient(1100px 500px at 8% -10%,#1c1a3d 0%,transparent 60%),radial-gradient(900px 480px at 100% 0%,#0f2a30 0%,transparent 55%),var(--bg);color:var(--txt)}
[data-testid="stHeader"]{background:rgba(8,11,18,.75);backdrop-filter:blur(8px)}
.block-container{max-width:1500px;padding-top:1.1rem;padding-bottom:4rem}
h2,h3,h4{letter-spacing:-.02em;font-weight:750}
[data-testid="stMetric"]{background:linear-gradient(160deg,var(--card2),var(--card));border:1px solid var(--line);padding:13px 15px;border-radius:14px}
[data-testid="stMetricValue"]{font-weight:750}
[data-testid="stVerticalBlockBorderWrapper"]{background:var(--card);border:1px solid var(--line);border-radius:16px}
[data-testid="stExpander"]{background:var(--card);border:1px solid var(--line);border-radius:14px}
.stButton>button,.stDownloadButton>button{border-radius:11px;font-weight:650;min-height:2.5rem;border:1px solid var(--line);transition:transform .08s ease,box-shadow .15s ease,border-color .15s}
.stButton>button:hover,.stDownloadButton>button:hover{border-color:var(--acc);transform:translateY(-1px);box-shadow:0 6px 18px rgba(124,131,255,.18)}
.stButton>button[kind="primary"]{background:linear-gradient(120deg,#6d6bff,#8b5cf6);border:none;color:#fff;box-shadow:0 6px 20px rgba(109,107,255,.30)}
[data-testid="stSidebar"]{background:linear-gradient(180deg,#0e1424,#0a0f1b);border-right:1px solid var(--line)}
[data-testid="stTabs"] button[role="tab"]{font-weight:600}
[data-testid="stFileUploaderDropzone"]{background:var(--card2);border:1.5px dashed #3b4770;border-radius:14px}
textarea,input{border-radius:10px!important}
.hero{padding:26px 28px;border:1px solid #38426a;border-radius:22px;background:linear-gradient(120deg,rgba(124,131,255,.20),rgba(34,211,166,.10) 60%,rgba(236,72,153,.12));margin-bottom:1.1rem;box-shadow:0 12px 40px rgba(0,0,0,.35)}
.hero h1{margin:0;letter-spacing:-1.4px;font-size:2.2rem;font-weight:800}
.hero .kick{color:#b4b9ff;font-weight:750;font-size:.74rem;letter-spacing:.14em}
.muted{color:var(--mut);font-size:.92rem}
.pill{display:inline-block;border:1px solid #4a557a;background:rgba(255,255,255,.03);color:#d3d8ff;border-radius:30px;padding:4px 11px;font-size:.76rem;margin:6px 6px 0 0}
.stepper{display:flex;gap:10px;flex-wrap:wrap;margin:0 0 1.1rem 0}
.step{flex:1 1 150px;display:flex;align-items:center;gap:10px;padding:10px 13px;border-radius:13px;border:1px solid var(--line);background:var(--card)}
.step .n{width:26px;height:26px;border-radius:50%;display:flex;align-items:center;justify-content:center;font-weight:800;font-size:.8rem;background:#222c47;color:#aab4d6}
.step.done{border-color:#1f6f5c;background:linear-gradient(160deg,#0f2a26,#111726)}
.step.done .n{background:var(--acc2);color:#04231b}
.step .t{font-weight:650;font-size:.86rem}.step .s{color:var(--mut);font-size:.74rem}
.ws-code-box{background:var(--card2);border:1px dashed #6366f1;border-radius:10px;padding:8px 10px;font-family:monospace;font-size:.82rem;color:#c7d2fe;word-break:break-all}
/* ===== v3 polish: nav pills, landing cards, mobile ===== */
.st-key-nav_page_radio div[role="radiogroup"]{display:flex;flex-wrap:wrap;gap:8px;margin:2px 0 14px 0}
.st-key-nav_page_radio label[data-baseweb="radio"]{background:var(--card);border:1px solid var(--line);border-radius:999px;padding:9px 16px;margin:0;cursor:pointer;min-height:44px;display:flex;align-items:center;transition:all .15s ease}
.st-key-nav_page_radio label[data-baseweb="radio"] > div:first-child{display:none}
.st-key-nav_page_radio label[data-baseweb="radio"]:hover{border-color:var(--acc);transform:translateY(-1px)}
.st-key-nav_page_radio label[data-baseweb="radio"]:has(input:checked){background:linear-gradient(120deg,#6d6bff,#8b5cf6);border-color:transparent;box-shadow:0 6px 18px rgba(109,107,255,.35)}
.st-key-nav_page_radio label[data-baseweb="radio"]:has(input:checked) p{color:#fff;font-weight:700}
.st-key-nav_page_radio label[data-baseweb="radio"] p{font-size:.95rem;font-weight:600;margin:0}
.block-container{padding-top:2.5rem;padding-bottom:3rem}
@media (max-width:640px){.block-container{padding-left:.8rem;padding-right:.8rem}.stButton button,.stDownloadButton button{width:100%;min-height:44px}}
.qs-grid{display:grid;grid-template-columns:repeat(3,1fr);gap:12px;margin:0 0 1rem 0}
.qs-card{background:linear-gradient(160deg,var(--card2),var(--card));border:1px solid var(--line);border-radius:16px;padding:16px 18px}
.qs-n{width:30px;height:30px;border-radius:50%;background:linear-gradient(120deg,#6d6bff,#22d3a6);color:#04131a;font-weight:800;display:flex;align-items:center;justify-content:center;margin-bottom:8px}
.qs-t{font-weight:750;font-size:1rem;margin-bottom:4px}.qs-s{color:var(--mut);font-size:.86rem;line-height:1.4}
.cs-footer{margin:2.2rem 0 .5rem 0;padding:18px;border-top:1px solid var(--line);text-align:center;color:var(--mut);font-size:.85rem}
.cs-footer span{font-size:.78rem;opacity:.8}
.hero .trust{display:flex;flex-wrap:wrap;gap:8px 16px;margin-top:12px;color:#c9d0f5;font-size:.85rem}
.stButton>button,.stDownloadButton>button{min-height:2.75rem}
[data-testid="stTabs"] [role="tablist"]{overflow-x:auto;scrollbar-width:none}
@media (max-width:768px){
  .block-container{padding:.7rem .7rem 5rem .7rem}
  .hero{padding:18px 16px;border-radius:18px}
  .hero h1{font-size:1.55rem;letter-spacing:-.8px}
  .hero .kick{font-size:.62rem}
  .qs-grid{grid-template-columns:1fr}
  .step{flex:1 1 44%}
  .st-key-nav_page_radio div[role="radiogroup"]{flex-wrap:nowrap;overflow-x:auto;padding-bottom:6px;-webkit-overflow-scrolling:touch;scrollbar-width:none}
  .st-key-nav_page_radio label[data-baseweb="radio"]{flex:0 0 auto;padding:9px 14px}
  [data-testid="stMetric"]{padding:10px 12px}
  h2,h3{font-size:1.25rem}
}
@media (hover:none){.stButton>button:hover,.stDownloadButton>button:hover{transform:none;box-shadow:none}}
/* ===== v4 dashboard: footage map, candidate cards, badges ===== */
.fm-wrap{background:linear-gradient(160deg,var(--card2),var(--card));border:1px solid var(--line);border-radius:14px;padding:12px 14px;margin:4px 0 10px 0}
.fm-row{margin:6px 0 10px 0}.fm-head{display:flex;justify-content:space-between;gap:10px;flex-wrap:wrap;font-size:.84rem;margin-bottom:5px}
.fm-head span{color:var(--mut)}
.fm-track{position:relative;height:16px;border-radius:8px;background:#1b2440;overflow:hidden;border:1px solid #2b3658}
.fm-track i{position:absolute;top:0;bottom:0;display:block}
.fm-used{background:#f43f5e}.fm-seen{background:#f59e0b;opacity:.8}.fm-plan{background:#22d3a6}.fm-free{background:#1b2440;border:1px solid #2b3658}
.fm-legend{display:flex;flex-wrap:wrap;gap:6px 16px;font-size:.76rem;color:var(--mut);margin-top:4px}
.fm-legend span{display:inline-flex;align-items:center;gap:6px}
.fm-legend i{display:inline-block;width:12px;height:12px;border-radius:3px}
.cs-badge{display:inline-block;border:1px solid #3a4670;background:rgba(255,255,255,.04);color:#d3d8ff;border-radius:999px;padding:3px 10px;font-size:.74rem;margin:2px 6px 6px 0}
.cs-badge.ok{border-color:#1f6f5c;background:rgba(34,211,166,.10);color:#7ff0d0}
.cs-badge.warn{border-color:#8a6a1f;background:rgba(245,158,11,.10);color:#ffd27a}
.mrow{display:flex;gap:10px;align-items:flex-start;padding:7px 0;border-top:1px solid rgba(255,255,255,.05)}
.mrow:first-child{border-top:none}
.mrow .mn{flex:0 0 24px;height:24px;border-radius:50%;background:#222c47;color:#c7ceff;font-weight:800;font-size:.76rem;display:flex;align-items:center;justify-content:center}
.mrow code{background:#1b2440;color:#aab4ff;border-radius:6px;padding:1px 6px;font-size:.78rem}
.mrow .said{color:var(--mut);font-size:.82rem;margin-top:2px;line-height:1.35}
@media (max-width:768px){.fm-head{font-size:.78rem}.mrow .said{font-size:.78rem}.cs-badge{font-size:.7rem}}
</style>
""", unsafe_allow_html=True)

HOOK_STOPWORDS = {
    "about", "after", "again", "also", "been", "before", "being", "between",
    "both", "could", "did", "does", "doing", "down", "during", "each", "even",
    "from", "have", "here", "into", "just", "like", "make", "more", "most",
    "much", "must", "need", "only", "other", "over", "really", "right", "same",
    "should", "some", "such", "than", "that", "their", "them", "then", "there",
    "these", "they", "this", "those", "through", "under", "very", "want", "well",
    "what", "when", "where", "which", "while", "with", "would", "your",
}

HOOK_FILLER_STARTERS = {
    "and", "but", "so", "or", "um", "uh", "like", "well", "okay", "yeah", "alright",
}

SMART_FIT = "Smart Fill (9:16 follows the action)"
SMART_CROP = "Smart Crop (AI tracks faces & action)"
MANUAL_CROP = "Manual Crop (pan / zoom / position)"
FULL_SCREEN = "Full Screen (see everything, nothing cut)"
AUTO_ZOOM = "Auto Zoom (zooms in and out by itself)"
FIT_MODES = [
    AUTO_ZOOM,
    SMART_CROP,
    FULL_SCREEN,
    SMART_FIT,
    "Fit All (Full Frame + Ambient Blur)",
    "Fit All (Pure Full Frame)",
    "Fill & Crop (9:16 Zoom)",
    "Letterbox Fit",
    MANUAL_CROP,
]

LOGO_WATERMARK_MODES = [
    "Standard Corner (Subtle)",
    "Standard Corner (First 8s)",
    "Solid Corner",
]

LOGO_POSITIONS = [
    "Bottom-Right (small, like the CNPL shorts)",
    "Bottom-Left (large, faint watermark)",
    "Top-Right (small)",
]

CAPTION_LOOKS = [
    "Black Box · White Text (top, short-form style)",
    "Creator Karaoke (bottom, highlight colour)",
]

CAPTION_STYLES = [
    "Hook / Viral",
    "Engaging / Story",
    "Short & Punchy",
    "Campaign / CTA",
]

MOMENT_ORDERS = [
    "Chronological (story order)",
    "Strongest first (hook)",
    "Shuffle (random mix)",
]

SUBTITLE_ACCENT_PALETTE = {
    "Creator Yellow": "&H0000D7FF",
    "Electric Cyan": "&H00FFFF00",
    "Lime Pop": "&H0000FF45",
    "White": "&H00FFFFFF",
}

STATE_FIELDS = [
    "project_name", "brief", "brief_analysis", "campaign_feedback",
    "go_ahead_clips", "target_platform_choice", "desired_clip_seconds",
    "auto_clip_seconds", "used_clip_windows", "offered_clip_windows",
    "mix_used_windows", "mix_offered_windows", "mix_signatures", "mix_all_videos",
    "allow_overlap_windows", "smart_cuts", "ledger_ignored_clips",
    "moments_per_clip", "moment_order", "hook_mode_choice",
    "hook_banner_scope", "custom_hook_fallback", "force_custom_hook",
    "burn_subtitles_chk_v2", "subtitle_language", "onscreen_caption_size",
    "subtitle_accent_colour", "vertical_fit_mode", "logo_watermark_mode",
    "mute_original_audio", "orig_audio_volume", "vo_audio_volume",
    "voiceover_source_mode", "voiceover_script_text",
    "voiceover_audio_path", "voiceover_audio_name", "source_videos",
    "active_video_idx", "source_video", "video_name", "video_info",
    "broken_parts", "transcript", "full_srt_path", "full_srt_name",
    "full_srt_cues", "auto_candidates", "clips", "logo_path",
    "logo_name", "logo_position", "logo_size_pct", "logo_opacity", "caption_look", "brand_name", "brand_colour", "caption_instructions",
]

# ----------------------------- LOOK STUDIO (hook / caption / logo styles) -----------
ACCENT_HEX = {"Creator Yellow": "#FFD700", "Electric Cyan": "#00FFFF", "Lime Pop": "#45FF00", "White": "#FFFFFF"}
HOOK_POSITIONS = ["Top", "Upper third", "Center"]
CAPTION_POSITIONS = ["Auto (by look)", "Bottom", "Middle", "Top (under hook)"]

# The hook banner and the captions each have their OWN settings (bold, colours, box, position...),
# so changing one never changes the other.
STYLE_DEFAULTS = {
    "hook_font_size": 30, "hook_bold": True, "hook_text_hex": "#000000", "hook_box_hex": "#FFD700",
    "hook_box_opacity": 95, "hook_position": "Top", "hook_fade": False, "hook_uppercase": False,
    "caption_bold": True, "caption_text_hex": "#FFFFFF", "caption_box_hex": "#000000",
    "caption_box_opacity": 85, "caption_position": "Auto (by look)", "caption_uppercase": False,
    "caption_hl_hex": "#FFD700", "caption_outline": 3.2,
}

# canonical setting -> Look Studio widget key
LS_KEYS = {
    "logo_size_pct": "ls_logo_size", "logo_opacity": "ls_logo_opacity", "logo_position": "ls_logo_pos",
    "caption_look": "ls_caption_look", "onscreen_caption_size": "ls_cap_size",
    "hook_font_size": "ls_hook_size", "hook_bold": "ls_hook_bold", "hook_text_hex": "ls_hook_text",
    "hook_box_hex": "ls_hook_box", "hook_box_opacity": "ls_hook_box_op", "hook_position": "ls_hook_pos",
    "hook_fade": "ls_hook_fade", "hook_uppercase": "ls_hook_upper",
    "caption_bold": "ls_cap_bold", "caption_text_hex": "ls_cap_text", "caption_box_hex": "ls_cap_box",
    "caption_box_opacity": "ls_cap_box_op", "caption_position": "ls_cap_pos",
    "caption_uppercase": "ls_cap_upper", "caption_hl_hex": "ls_cap_hl", "caption_outline": "ls_cap_outline",
}
LS_HEX_KEYS = ("ls_hook_text", "ls_hook_box", "ls_cap_text", "ls_cap_box", "ls_cap_hl")

BASE_LOOK = {
    "vertical_fit_mode": AUTO_ZOOM, "logo_position": LOGO_POSITIONS[0], "logo_size_pct": 12.0,
    "logo_opacity": 90, "logo_watermark_mode": "Standard Corner (Subtle)",
    "caption_look": CAPTION_LOOKS[0], "onscreen_caption_size": 32,
    **STYLE_DEFAULTS,
}
LOOK_CAPTURE_KEYS = list(BASE_LOOK.keys())


def _look(**over) -> dict:
    d = dict(BASE_LOOK)
    d.update(over)
    return d


LOOK_PRESETS = {
    "CNPL short-form · yellow hook, black-box captions": _look(),
    "Creator karaoke · white-on-black hook, bottom karaoke": _look(
        caption_look=CAPTION_LOOKS[1], onscreen_caption_size=34,
        hook_text_hex="#FFFFFF", hook_box_hex="#000000", hook_box_opacity=75, hook_fade=True,
        caption_position="Bottom", caption_uppercase=True,
    ),
    "Clean minimal · light hook, soft captions": _look(
        logo_position=LOGO_POSITIONS[2], logo_size_pct=9.0, logo_opacity=70,
        caption_look=CAPTION_LOOKS[1], onscreen_caption_size=30,
        hook_font_size=26, hook_bold=False, hook_text_hex="#FFFFFF", hook_box_hex="#000000",
        hook_box_opacity=35, hook_position="Upper third", hook_fade=True,
        caption_bold=False, caption_box_opacity=60, caption_position="Bottom",
        caption_hl_hex="#FFFFFF", caption_outline=2.4,
    ),
    "Neon pop · purple hook, lime karaoke": _look(
        caption_look=CAPTION_LOOKS[1], onscreen_caption_size=36,
        hook_text_hex="#FFFFFF", hook_box_hex="#7C3AED", hook_box_opacity=90, hook_uppercase=True,
        caption_position="Bottom", caption_uppercase=True, caption_hl_hex="#45FF00", caption_outline=4.0,
    ),
}


def _hex_clean(value, default: str = "#FFFFFF") -> str:
    h = str(value or "").strip().lstrip("#")
    if re.fullmatch(r"[0-9a-fA-F]{3}", h):
        h = "".join(c * 2 for c in h)
    if not re.fullmatch(r"[0-9a-fA-F]{6}", h):
        h = default.lstrip("#")
    return "#" + h.upper()


def hex_to_ass(value, opacity_pct: float = 100) -> str:
    """#RRGGBB (+ opacity %) -> ASS &HAABBGGRR (ASS alpha 00 = solid, FF = invisible)."""
    h = _hex_clean(value)[1:]
    r, g, b = h[0:2], h[2:4], h[4:6]
    alpha = int(round(255 * (1.0 - max(0.0, min(100.0, float(opacity_pct))) / 100.0)))
    return f"&H{alpha:02X}{b}{g}{r}"


def hex_to_ff(value) -> str:
    """#RRGGBB -> 0xRRGGBB for FFmpeg drawtext."""
    return "0x" + _hex_clean(value)[1:]


def style_val(key: str):
    v = st.session_state.get(key)
    return STYLE_DEFAULTS[key] if v is None else v


def hook_metrics(out_w: int, out_h: int, n_lines: int = 2) -> tuple[int, int, int, int]:
    """(font px, line step, top y, bottom y) of the hook banner for the current hook settings."""
    short_side = max(2, min(int(out_w), int(out_h)))
    scale = short_side / 720.0
    # grows with the frame (720p to 4K) and never drops below a phone-readable 5% of the width
    px = max(int(short_side * 0.05), int(round(int(style_val("hook_font_size")) * scale)))
    step = int(px * 1.32)
    block = step * max(1, int(n_lines))
    pos = str(style_val("hook_position"))
    if pos.startswith("Center"):
        top = max(28, int((out_h - block) / 2))
    elif pos.startswith("Upper"):
        top = int(out_h * 0.20)
    else:
        top = int(out_h * (0.11 if out_h > out_w else 0.06))   # clear of the app bar on phones
    return px, step, top, top + block


def _sync_accent_from_preset():
    hx = ACCENT_HEX.get(st.session_state.get("subtitle_accent_colour"), "#FFD700")
    st.session_state["caption_hl_hex"] = hx
    st.session_state["ls_cap_hl"] = hx


def all_looks() -> dict:
    """Built-in looks plus the user's own saved looks (shown with a star)."""
    out = dict(LOOK_PRESETS)
    custom = st.session_state.get("custom_looks")
    if isinstance(custom, dict):
        for name, cfg in custom.items():
            if isinstance(cfg, dict):
                out[f"★ {name}"] = cfg
    return out


def apply_look_preset(name: str) -> None:
    """Apply a whole look (logo + hook + caption) in one click."""
    ss = st.session_state
    looks = all_looks()
    preset = looks.get(name) or next(iter(LOOK_PRESETS.values()))
    merged = dict(BASE_LOOK)
    merged.update({k: v for k, v in preset.items() if k in BASE_LOOK})
    for k, v in merged.items():
        ss[k] = v
        if k in LS_KEYS:
            ss[LS_KEYS[k]] = v
    ss["look_preview_path"] = ""


def apply_shortform_preset() -> None:
    apply_look_preset(next(iter(LOOK_PRESETS)))


def _cb_apply_look(sel_key: str) -> None:
    apply_look_preset(st.session_state.get(sel_key) or next(iter(LOOK_PRESETS)))


def _cb_reset_look() -> None:
    apply_look_preset(next(iter(LOOK_PRESETS)))


def _cb_delete_look(sel_key: str) -> None:
    name = str(st.session_state.get(sel_key) or "")
    if name.startswith("★ "):
        custom = dict(st.session_state.get("custom_looks") or {})
        custom.pop(name[2:], None)
        st.session_state["custom_looks"] = custom
        st.session_state[sel_key] = next(iter(LOOK_PRESETS))


# Optional overlays: every one of these can be switched off, before extraction and per clip after it.
OPT_DEFAULTS = {"opt_hook_on": True, "opt_subs_on": False, "opt_copy_on": True}
OPT_KEYS = list(OPT_DEFAULTS.keys())
STATE_FIELDS += OPT_KEYS
STATE_FIELDS += list(STYLE_DEFAULTS.keys()) + ["custom_looks"]


# ----------------------------- CORE HELPERS -----------------------------
def run_cmd(args: list[str], timeout: int | None = 300) -> subprocess.CompletedProcess[str]:
    if args and args[0] == "ffmpeg" and len(args) > 1:
        # cap encoder threads: small hosts run out of memory when FFmpeg uses every core;
        # -nostdin stops FFmpeg from ever waiting on the terminal (a hung render on a server)
        flags = [f for f in ("-nostdin", "-hide_banner") if f not in args]
        low_mem = []
        if "-filter_threads" not in args:
            low_mem += ["-filter_threads", "2", "-filter_complex_threads", "2"]   # bound memory used by big filter graphs
        tail = ["-threads", "2"]
        if "-max_muxing_queue_size" not in args and args[-1] != "-":
            tail += ["-max_muxing_queue_size", "1024"]
        args = [args[0], *flags, *low_mem, *args[1:-1], *tail, args[-1]]
    try:
        return subprocess.run(
            args,
            capture_output=True,
            text=True,
            check=False,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired as exc:
        partial_err = ""
        if exc.stderr:
            partial_err = exc.stderr.decode("utf-8", errors="replace") if isinstance(exc.stderr, bytes) else str(exc.stderr)
        raise RuntimeError(f"Command timed out after {timeout}s ({' '.join(args[:2])}). {partial_err[-800:]}") from exc


def ffmpeg_ready() -> bool:
    return bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))


def free_disk_mb(path: Path = WORK_DIR) -> float:
    try:
        usage = shutil.disk_usage(path)
        return round(usage.free / (1024 * 1024), 1)
    except Exception:
        return -1.0


def fmt_time(seconds: float) -> str:
    return str(timedelta(seconds=max(0, int(round(float(seconds or 0))))))


def fmt_srt_time(seconds: float) -> str:
    total_ms = max(0, int(round(float(seconds or 0) * 1000.0)))
    hours = total_ms // 3_600_000
    rem = total_ms % 3_600_000
    minutes = rem // 60_000
    rem = rem % 60_000
    secs = rem // 1000
    millis = rem % 1000
    return f"{hours:02d}:{minutes:02d}:{secs:02d},{millis:03d}"


def _clamp_secs(value, default: float = 30.0) -> float:
    try:
        v = float(value)
    except (TypeError, ValueError):
        v = default
    return float(max(MIN_CLIP_SECONDS, min(MAX_CLIP_SECONDS, v)))


def _floor1(x: float) -> float:
    return math.floor(float(x) * 10.0 + 1e-6) / 10.0


def _ceil1(x: float) -> float:
    return math.ceil(float(x) * 10.0 - 1e-6) / 10.0


def default_aspect_for_platform(platform: str) -> str:
    p = (platform or "").lower()
    if any(k in p for k in ["shorts", "reels", "tiktok", "vertical", "ig", "instagram", "youtube", "facebook"]):
        return "9:16 Vertical"
    return "16:9 Landscape"


def safe_name(value: str) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9_-]+", "_", value or "").strip("_")
    return (cleaned or "clip")[:55]


def normalize_workspace_code(raw_code: str) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9_-]+", "_", (raw_code or "").strip()).strip("_")
    return cleaned[:80]


def escape_ffmpeg_path(p: Path) -> str:
    resolved = p.resolve().as_posix()
    resolved = resolved.replace("\\", "/").replace(":", "\\:").replace("'", "\\'")
    return resolved


def find_system_font(bold: bool = True) -> str | None:
    bold_candidates = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
        "/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf",
        "C:/Windows/Fonts/arialbd.ttf",
    ]
    regular_candidates = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
        "/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf",
        "C:/Windows/Fonts/arial.ttf",
        "C:/Windows/Fonts/segoeui.ttf",
    ]
    for candidate in (bold_candidates + regular_candidates) if bold else (regular_candidates + bold_candidates):
        p = Path(candidate)
        if p.exists():
            return escape_ffmpeg_path(p)
    return None


def build_zip_bytes(items: list[tuple[str, str]], manifest_text: str | None = None) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_STORED) as zf:
        used_names: set[str] = set()
        for arcname, fpath in items:
            src = Path(fpath)
            if not src.exists() or not src.is_file():
                continue
            clean_arc = safe_name(Path(arcname).stem) + (Path(arcname).suffix or src.suffix or ".mp4")
            while clean_arc in used_names:
                clean_arc = f"{Path(clean_arc).stem}_dup{Path(clean_arc).suffix}"
            used_names.add(clean_arc)
            zf.write(src, arcname=clean_arc)
        if manifest_text:
            zf.writestr("captions_and_notes.txt", manifest_text.encode("utf-8"))
    return buf.getvalue()


# ----------------------------- MULTI-VIDEO SYNC HELPERS ---------------
def _make_video_slot(
    name: str,
    path: str,
    info: dict,
    slot_id: str | None = None,
) -> dict:
    return {
        "id": slot_id or f"vid_{uuid.uuid4().hex[:8]}",
        "name": name,
        "path": path,
        "info": info,
        "broken_parts": [],
        "transcript": None,
        "full_srt_path": None,
        "full_srt_name": None,
        "full_srt_cues": [],
        "used_clip_windows": [],
        "offered_clip_windows": [],
        "auto_candidates": [],
    }


def sync_active_video_to_legacy_keys() -> None:
    slots: list[dict] = list(st.session_state.get("source_videos") or [])
    if not slots:
        st.session_state["active_video_idx"] = 0
        st.session_state["source_video"] = None
        st.session_state["video_name"] = None
        st.session_state["video_info"] = None
        st.session_state["broken_parts"] = []
        st.session_state["transcript"] = None
        st.session_state["full_srt_path"] = None
        st.session_state["full_srt_name"] = None
        st.session_state["full_srt_cues"] = []
        st.session_state["used_clip_windows"] = []
        st.session_state["offered_clip_windows"] = []
        st.session_state["auto_candidates"] = []
        return

    idx = max(0, min(len(slots) - 1, int(st.session_state.get("active_video_idx", 0) or 0)))
    st.session_state["active_video_idx"] = idx
    cur = slots[idx]
    st.session_state["source_video"] = cur.get("path")
    st.session_state["video_name"] = cur.get("name")
    st.session_state["video_info"] = cur.get("info")
    st.session_state["broken_parts"] = list(cur.get("broken_parts") or [])
    st.session_state["transcript"] = cur.get("transcript")
    st.session_state["full_srt_path"] = cur.get("full_srt_path")
    st.session_state["full_srt_name"] = cur.get("full_srt_name")
    st.session_state["full_srt_cues"] = list(cur.get("full_srt_cues") or [])
    st.session_state["used_clip_windows"] = list(cur.get("used_clip_windows") or [])
    st.session_state["offered_clip_windows"] = list(cur.get("offered_clip_windows") or [])
    st.session_state["auto_candidates"] = list(cur.get("auto_candidates") or [])


def sync_legacy_keys_to_active_video() -> None:
    slots: list[dict] = list(st.session_state.get("source_videos") or [])
    if not slots:
        return
    idx = max(0, min(len(slots) - 1, int(st.session_state.get("active_video_idx", 0) or 0)))
    cur = dict(slots[idx])
    if st.session_state.get("source_video"):
        cur["path"] = st.session_state.get("source_video")
    if st.session_state.get("video_name"):
        cur["name"] = st.session_state.get("video_name")
    if st.session_state.get("video_info") is not None:
        cur["info"] = st.session_state.get("video_info")
    cur["broken_parts"] = list(st.session_state.get("broken_parts") or [])
    cur["transcript"] = st.session_state.get("transcript")
    cur["full_srt_path"] = st.session_state.get("full_srt_path")
    cur["full_srt_name"] = st.session_state.get("full_srt_name")
    cur["full_srt_cues"] = list(st.session_state.get("full_srt_cues") or [])
    cur["used_clip_windows"] = list(st.session_state.get("used_clip_windows") or [])
    cur["offered_clip_windows"] = list(st.session_state.get("offered_clip_windows") or [])
    cur["auto_candidates"] = list(st.session_state.get("auto_candidates") or [])
    slots[idx] = cur
    st.session_state["source_videos"] = slots


def set_active_video_index(new_idx: int) -> None:
    sync_legacy_keys_to_active_video()
    slots: list[dict] = list(st.session_state.get("source_videos") or [])
    if not slots:
        return
    st.session_state["active_video_idx"] = max(0, min(len(slots) - 1, int(new_idx)))
    sync_active_video_to_legacy_keys()


def remove_video_slot(rem_idx: int) -> None:
    slots: list[dict] = list(st.session_state.get("source_videos") or [])
    if 0 <= rem_idx < len(slots):
        removed = slots.pop(rem_idx)
        p = removed.get("path")
        if p and Path(p).exists():
            Path(p).unlink(missing_ok=True)
        for bp in removed.get("broken_parts") or []:
            if bp.get("path") and Path(bp["path"]).exists():
                Path(bp["path"]).unlink(missing_ok=True)
    st.session_state["source_videos"] = slots
    st.session_state["_sources_cleared"] = not slots
    st.session_state["active_video_idx"] = max(0, min(len(slots) - 1, int(st.session_state.get("active_video_idx", 0) or 0)))
    sync_active_video_to_legacy_keys()


# ----------------------------- WORKSPACE & SNAPSHOT SAVE/LOAD ---------
def workspace_dir(ws_key: str) -> Path:
    d = WORKSPACES_ROOT / normalize_workspace_code(ws_key or "default_session")
    d.mkdir(parents=True, exist_ok=True)
    return d


def _atomic_write_json(target: Path, payload: dict) -> Path:
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = target.with_suffix(f".{uuid.uuid4().hex[:8]}.tmp")
    tmp_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    try:
        json.loads(tmp_path.read_text(encoding="utf-8"))      # never replace a good save with a broken one
        if target.exists() and target.name == "workspace_state.json":
            shutil.copy2(target, target.with_name("workspace_state.bak.json"))
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise
    os.replace(tmp_path, target)
    return target


def _collect_state_payload(checkpoint_label: str = "autosave") -> dict:
    sync_legacy_keys_to_active_video()
    key = st.session_state.get("workspace_key") or "default_session"
    fit_val = st.session_state.get("vertical_fit_mode", "Fit All (Full Frame + Ambient Blur)")
    if fit_val not in FIT_MODES:
        fit_val = "Fit All (Full Frame + Ambient Blur)"
    wm_val = st.session_state.get("logo_watermark_mode", "Standard Corner (Subtle)")
    if wm_val not in LOGO_WATERMARK_MODES:
        wm_val = "Standard Corner (Subtle)"

    payload = {
        "saved_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "checkpoint_label": checkpoint_label,
        "workspace_key": key,
        "project_name": st.session_state.get("project_name", "My campaign"),
        "brief": st.session_state.get("brief", ""),
        "brief_analysis": st.session_state.get("brief_analysis"),
        "campaign_feedback": st.session_state.get("campaign_feedback"),
        "go_ahead_clips": bool(st.session_state.get("go_ahead_clips", False)),
        "target_platform_choice": st.session_state.get("target_platform_choice", "YouTube + IG + Facebook"),
        "auto_clip_count": int(st.session_state.get("auto_clip_count") or 2),
        "desired_clip_seconds": _clamp_secs(st.session_state.get("desired_clip_seconds"), 30.0),
        "auto_clip_seconds": _clamp_secs(st.session_state.get("auto_clip_seconds"), 30.0),
        "used_clip_windows": st.session_state.get("used_clip_windows", []),
        "offered_clip_windows": st.session_state.get("offered_clip_windows", []),
        "mix_used_windows": st.session_state.get("mix_used_windows", {}),
        "mix_offered_windows": st.session_state.get("mix_offered_windows", {}),
        "mix_signatures": list(st.session_state.get("mix_signatures") or [])[-300:],
        "allow_overlap_windows": bool(st.session_state.get("allow_overlap_windows", False)),
        "smart_cuts": bool(st.session_state.get("smart_cuts", True)),
        "ledger_ignored_clips": list(st.session_state.get("ledger_ignored_clips") or []),
        "mix_all_videos": bool(st.session_state.get("mix_all_videos", True)),
        "moments_per_clip": int(st.session_state.get("moments_per_clip") or 0),
        "moment_order": st.session_state.get("moment_order", MOMENT_ORDERS[0]),
        "hook_mode_choice": st.session_state.get("hook_mode_choice", "Standard Clip Length (Exact Minutes)"),
        "hook_banner_scope": st.session_state.get("hook_banner_scope", "8-Second Top Banner (0–8s)"),
        "custom_hook_fallback": st.session_state.get("custom_hook_fallback", ""),
        "force_custom_hook": bool(st.session_state.get("force_custom_hook", False)),
        "burn_subtitles_chk_v2": bool(st.session_state.get("burn_subtitles_chk_v2", False)),
        "subtitle_language": st.session_state.get("subtitle_language", "English (Default)"),
        "onscreen_caption_size": int(st.session_state.get("onscreen_caption_size") or 32),
        "subtitle_accent_colour": st.session_state.get("subtitle_accent_colour", "Creator Yellow"),
        "vertical_fit_mode": fit_val,
        "logo_watermark_mode": wm_val,
        "logo_position": st.session_state.get("logo_position", LOGO_POSITIONS[0]),
        "logo_size_pct": float(st.session_state.get("logo_size_pct", 12.0)),
        "logo_opacity": int(st.session_state.get("logo_opacity", 90)),
        "caption_look": st.session_state.get("caption_look", CAPTION_LOOKS[0]),
        "mute_original_audio": bool(st.session_state.get("mute_original_audio", False)),
        "orig_audio_volume": float(st.session_state.get("orig_audio_volume", 1.0)),
        "vo_audio_volume": float(st.session_state.get("vo_audio_volume", 1.15)),
        "voiceover_source_mode": st.session_state.get("voiceover_source_mode", "Uploaded Voice Track"),
        "voiceover_script_text": st.session_state.get("voiceover_script_text", ""),
        "voiceover_audio_path": st.session_state.get("voiceover_audio_path"),
        "voiceover_audio_name": st.session_state.get("voiceover_audio_name"),
        "source_videos": list(st.session_state.get("source_videos") or []),
        "active_video_idx": int(st.session_state.get("active_video_idx", 0) or 0),
        "source_video": st.session_state.get("source_video"),
        "video_name": st.session_state.get("video_name"),
        "video_info": st.session_state.get("video_info"),
        "broken_parts": st.session_state.get("broken_parts", []),
        "transcript": st.session_state.get("transcript"),
        "full_srt_path": st.session_state.get("full_srt_path"),
        "full_srt_name": st.session_state.get("full_srt_name"),
        "full_srt_cues": st.session_state.get("full_srt_cues", []),
        "auto_candidates": st.session_state.get("auto_candidates", []),
        "clips": list(st.session_state.get("clips") or []),
        "logo_path": st.session_state.get("logo_path"),
        "logo_name": st.session_state.get("logo_name"),
        "brand_name": st.session_state.get("brand_name", ""),
        "brand_colour": st.session_state.get("brand_colour", "#FFFFFF"),
        "caption_instructions": st.session_state.get("caption_instructions", ""),
    }
    # Look Studio: hook + caption styles and the user's own saved looks.
    for k, dv in STYLE_DEFAULTS.items():
        payload[k] = st.session_state.get(k, dv)
    custom = st.session_state.get("custom_looks")
    payload["custom_looks"] = custom if isinstance(custom, dict) else {}
    for k in MUSIC_STATE_KEYS:
        payload[k] = st.session_state.get(k, MUSIC_DEFAULTS[k])
    for k in PRESET_STATE_KEYS:
        payload[k] = st.session_state.get(k, PRESET_DEFAULTS[k])
    for k in SRC_HOOK_KEYS:
        payload[k] = st.session_state.get(k, SRC_HOOK_DEFAULTS[k])
    for k in OPT_KEYS:
        payload[k] = bool(st.session_state.get(k, OPT_DEFAULTS[k]))
    for k in CR_KEYS:
        _v = st.session_state.get(k, CR_DEFAULTS[k])
        payload[k] = list(_v) if isinstance(_v, list) else _v
    payload["hook_by_source"] = dict(st.session_state.get("hook_by_source") or {})
    payload["text_owner_id"] = st.session_state.get("text_owner_id")
    for k, dv in REFRAME_DEFAULTS.items():
        payload[k] = st.session_state.get(k, dv)
    for k, dv in STUDIO_STATE_KEYS.items():
        payload[k] = json.loads(json.dumps(st.session_state.get(k, dv), default=str))
    for k, dv in CM_DEFAULTS.items():
        if k != "cm_msgs":
            payload[k] = json.loads(json.dumps(st.session_state.get(k, dv), default=str))
    return payload


def _keep_saved_sources(state_file: Path, payload: dict) -> None:
    """A fresh/empty session must never wipe the source videos recorded in the last good save.
    Only an explicit Remove / Wipe / New job (which sets _sources_cleared) may empty the list."""
    try:
        ss = st.session_state
        if ss.pop("_sources_cleared", False):
            return
        if payload.get("source_videos") or not state_file.exists():
            return
        old = json.loads(state_file.read_text(encoding="utf-8"))
        keep = [sl for sl in (old.get("source_videos") or [])
                if isinstance(sl, dict) and sl.get("path") and Path(sl["path"]).exists()]
        if keep:
            payload["source_videos"] = keep
            payload["active_video_idx"] = int(old.get("active_video_idx") or 0)
            for k in ("source_video", "video_name", "video_info"):
                if old.get(k) is not None and not payload.get(k):
                    payload[k] = old[k]
    except Exception:
        pass


def save_workspace_state(ws_key: str | None = None, checkpoint_label: str = "autosave") -> Path:
    key = normalize_workspace_code(ws_key or st.session_state.get("workspace_key") or "default_session")
    st.session_state["workspace_key"] = key
    wdir = workspace_dir(key)
    state_file = wdir / "workspace_state.json"
    payload = _collect_state_payload(checkpoint_label=checkpoint_label)
    payload["workspace_key"] = key
    _keep_saved_sources(state_file, payload)
    _atomic_write_json(state_file, payload)
    st.session_state["last_saved_at"] = f"{payload['saved_at']} ({checkpoint_label})"
    try:
        if st.query_params.get("ws") != key:
            st.query_params["ws"] = key
    except Exception:
        pass
    return state_file


def save_named_checkpoint(label: str) -> Path:
    key = normalize_workspace_code(st.session_state.get("workspace_key") or "default_session")
    ckpt_dir = workspace_dir(key) / "checkpoints"
    ckpt_dir.mkdir(parents=True, exist_ok=True)
    clean_lbl = safe_name(label or "checkpoint")
    stamp = time.strftime("%Y%m%d_%H%M%S")
    ckpt_file = ckpt_dir / f"{stamp}_{clean_lbl}.json"
    payload = _collect_state_payload(checkpoint_label=label or "Checkpoint")
    _atomic_write_json(ckpt_file, payload)
    save_workspace_state(key, checkpoint_label=label or "Checkpoint")
    return ckpt_file


def list_checkpoints(ws_key: str | None = None) -> list[dict]:
    key = normalize_workspace_code(ws_key or st.session_state.get("workspace_key") or "default_session")
    ckpt_dir = workspace_dir(key) / "checkpoints"
    if not ckpt_dir.exists():
        return []
    out: list[dict] = []
    for p in sorted(ckpt_dir.glob("*.json"), key=lambda f: f.stat().st_mtime, reverse=True):
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
            out.append({
                "path": p,
                "label": d.get("checkpoint_label") or p.stem,
                "saved_at": d.get("saved_at") or "",
                "clips_count": len(d.get("clips") or []),
            })
        except Exception:
            continue
    return out


def _relocate_file(path_str: str, ws_key: str | None = None) -> str | None:
    """Return a path that really exists for a saved file. If the saved path is gone (moved folder, new
    workspace code), look for the same file name in every workspace folder instead of dropping it."""
    try:
        p = Path(path_str)
        if p.exists():
            return str(p)
        name = p.name
        dirs: list[Path] = []
        if ws_key:
            for root in _workspace_roots():
                dirs.append(root / normalize_workspace_code(ws_key))
        try:
            dirs.append(workspace_dir(st.session_state.get("workspace_key") or "default_session"))
        except Exception:
            pass
        for root in _workspace_roots():
            try:
                dirs += [d for d in root.iterdir() if d.is_dir()]
            except Exception:
                pass
        for d in dirs:
            cand = d / name
            if cand.exists():
                return str(cand)
    except Exception:
        pass
    return None


def apply_state_payload(data: dict) -> bool:
    if not isinstance(data, dict):
        return False
    for field in STATE_FIELDS:
        if field in data and data[field] is not None:
            st.session_state[field] = data[field]
    # hooks belong to the saved job; older saves have neither key
    st.session_state["hook_by_source"] = dict(data.get("hook_by_source") or {})
    st.session_state["text_owner_id"] = data.get("text_owner_id")
    # campaign rules belong to the job that saved them: a job saved without rules loads with none
    for _k, _v in CR_DEFAULTS.items():
        if data.get(_k) is None:
            st.session_state[_k] = list(_v) if isinstance(_v, list) else _v
    for _k in [k for k in list(st.session_state.keys()) if str(k).startswith("cr_w_") or str(k).startswith("cr_chk_")]:
        st.session_state.pop(_k, None)

    if st.session_state.get("vertical_fit_mode") not in FIT_MODES:
        st.session_state["vertical_fit_mode"] = SMART_CROP
    if st.session_state.get("logo_watermark_mode") not in LOGO_WATERMARK_MODES:
        st.session_state["logo_watermark_mode"] = "Standard Corner (Subtle)"
    if st.session_state.get("logo_position") not in LOGO_POSITIONS:
        st.session_state["logo_position"] = LOGO_POSITIONS[0]
    for _rk, _rv in REFRAME_DEFAULTS.items():
        if st.session_state.get(_rk) is None:
            st.session_state[_rk] = _rv
    if st.session_state.get("reframe_smoothness") not in REFRAME_SMOOTHNESS:
        st.session_state["reframe_smoothness"] = "Balanced"
    if not isinstance(st.session_state.get("timeline_state"), dict):
        st.session_state["timeline_state"] = {}
    st.session_state["export_results"] = [r for r in (st.session_state.get("export_results") or [])
                                          if isinstance(r, dict) and r.get("path") and Path(r["path"]).exists()]
    for _ck, _cv in CM_DEFAULTS.items():
        if st.session_state.get(_ck) is None:
            st.session_state[_ck] = json.loads(json.dumps(_cv))
    st.session_state["cm_msgs"] = []
    st.session_state["cm_results"] = [r for r in (st.session_state.get("cm_results") or [])
                                      if isinstance(r, dict) and r.get("path") and Path(r["path"]).exists()]
    st.session_state.pop("_reframe_cache", None)
    st.session_state.pop("_qc_cache", None)
    if st.session_state.get("caption_look") not in CAPTION_LOOKS:
        st.session_state["caption_look"] = CAPTION_LOOKS[0]
    if st.session_state.get("moment_order") not in MOMENT_ORDERS:
        st.session_state["moment_order"] = MOMENT_ORDERS[0]

    # Look Studio widgets re-read the loaded values; missing style keys fall back to defaults.
    for _k in [k for k in list(st.session_state.keys()) if str(k).startswith("ls_")]:
        try:
            del st.session_state[_k]
        except Exception:
            pass
    st.session_state.pop("_ls_sync", None)
    for _k, _dv in STYLE_DEFAULTS.items():
        if st.session_state.get(_k) is None:
            st.session_state[_k] = _dv
    if st.session_state.get("hook_position") not in HOOK_POSITIONS:
        st.session_state["hook_position"] = HOOK_POSITIONS[0]
    if st.session_state.get("caption_position") not in CAPTION_POSITIONS:
        st.session_state["caption_position"] = CAPTION_POSITIONS[0]
    if not isinstance(st.session_state.get("custom_looks"), dict):
        st.session_state["custom_looks"] = {}

    if "opt_subs_on" not in data:
        st.session_state["opt_subs_on"] = bool(data.get("burn_subtitles_chk_v2") or data.get("full_srt_cues"))
    for _ok, _ov in OPT_DEFAULTS.items():
        if st.session_state.get(_ok) is None:
            st.session_state[_ok] = _ov

    cnt = max(1, min(6, int(data.get("auto_clip_count") or 2)))
    st.session_state["auto_clip_count"] = cnt

    legacy_secs = None
    if data.get("desired_clip_minutes"):
        try:
            legacy_secs = float(data["desired_clip_minutes"]) * 60.0
        except (TypeError, ValueError):
            legacy_secs = None
    st.session_state["desired_clip_seconds"] = _clamp_secs(data.get("desired_clip_seconds") or legacy_secs, 30.0)
    st.session_state["auto_clip_seconds"] = _clamp_secs(
        data.get("auto_clip_seconds") or legacy_secs or st.session_state["desired_clip_seconds"], 30.0
    )
    if not isinstance(st.session_state.get("mix_used_windows"), dict):
        st.session_state["mix_used_windows"] = {}
    if not isinstance(st.session_state.get("mix_offered_windows"), dict):
        st.session_state["mix_offered_windows"] = {}
    if not isinstance(st.session_state.get("mix_signatures"), list):
        st.session_state["mix_signatures"] = []

    valid_slots: list[dict] = []
    missing_names: list[str] = []
    for sl in data.get("source_videos") or []:
        if not (isinstance(sl, dict) and sl.get("path")):
            continue
        real = _relocate_file(sl["path"], data.get("workspace_key"))
        if real is None:
            missing_names.append(str(sl.get("name") or Path(sl["path"]).name))
            continue
        valid_parts = []
        for bp in (sl.get("broken_parts") or []):
            if isinstance(bp, dict) and bp.get("path"):
                bp_real = _relocate_file(bp["path"], data.get("workspace_key"))
                if bp_real:
                    valid_parts.append({**bp, "path": bp_real})
        sl_copy = dict(sl)
        sl_copy["path"] = real
        sl_copy["broken_parts"] = valid_parts
        valid_slots.append(sl_copy)
    st.session_state["missing_source_names"] = missing_names

    if not valid_slots and data.get("source_video") and Path(data["source_video"]).exists():
        valid_slots.append({
            "id": f"vid_{uuid.uuid4().hex[:8]}",
            "name": data.get("video_name") or Path(data["source_video"]).name,
            "path": data["source_video"],
            "info": data.get("video_info") or {},
            "broken_parts": [
                bp for bp in (data.get("broken_parts") or [])
                if isinstance(bp, dict) and bp.get("path") and Path(bp["path"]).exists()
            ],
            "transcript": data.get("transcript"),
            "full_srt_path": data.get("full_srt_path") if data.get("full_srt_path") and Path(data["full_srt_path"]).exists() else None,
            "full_srt_name": data.get("full_srt_name"),
            "full_srt_cues": data.get("full_srt_cues") or [],
            "used_clip_windows": data.get("used_clip_windows") or [],
            "offered_clip_windows": data.get("offered_clip_windows") or [],
            "auto_candidates": data.get("auto_candidates") or [],
        })

    st.session_state["source_videos"] = valid_slots[:MAX_SOURCE_VIDEOS]
    st.session_state["active_video_idx"] = max(
        0,
        min(max(0, len(st.session_state["source_videos"]) - 1), int(data.get("active_video_idx") or 0)),
    )
    sync_active_video_to_legacy_keys()

    for path_key in ("voiceover_audio_path", "logo_path", "full_srt_path", "music_path"):
        pv = st.session_state.get(path_key)
        st.session_state[path_key] = pv if (pv and Path(pv).exists()) else None

    valid_clips = []
    for cl in data.get("clips") or []:
        p = cl.get("path")
        if p and Path(p).exists():
            valid_clips.append(cl)
    st.session_state["clips"] = valid_clips
    if not isinstance(st.session_state.get("ledger_ignored_clips"), list):
        st.session_state["ledger_ignored_clips"] = []
    st.session_state["allow_overlap_windows"] = bool(st.session_state.get("allow_overlap_windows", False))
    st.session_state["smart_cuts"] = bool(st.session_state.get("smart_cuts", True))
    try:
        ledger_rebuild_from_clips()   # footage used by the restored clips stays used, even if the saved list is older
    except Exception:
        pass
    st.session_state["last_saved_at"] = f"{data.get('saved_at', 'Restored')} ({data.get('checkpoint_label', 'snapshot')})"
    return True


def load_state_from_file(json_file: Path) -> bool:
    data = None
    for cand in (json_file, json_file.with_name("workspace_state.bak.json") if json_file.name == "workspace_state.json" else None):
        if cand and Path(cand).exists():
            try:
                data = json.loads(Path(cand).read_text(encoding="utf-8"))
                break
            except Exception:
                data = None      # damaged file: fall back to the previous good copy
    if data is None:
        return False
    return apply_state_payload(data)


def _workspace_roots() -> list[Path]:
    roots = [WORKSPACES_ROOT]
    legacy = LEGACY_WORK_DIR / "workspaces"
    try:
        if legacy.exists() and legacy.resolve() != WORKSPACES_ROOT.resolve():
            roots.append(legacy)
    except Exception:
        pass
    return roots


_WS_SUMMARY_CACHE: dict[str, tuple[float, dict]] = {}


def list_saved_workspaces() -> list[dict]:
    """Every workspace stored on this machine/server, newest first."""
    items: list[dict] = []
    seen: set[str] = set()
    current_key = st.session_state.get("workspace_key")
    for root in _workspace_roots():
        try:
            dirs = [d for d in root.iterdir() if d.is_dir()]
        except Exception:
            continue
        for d in dirs:
            if d.name in seen:
                continue
            state_file = d / "workspace_state.json"
            summary: dict = {}
            mtime = 0.0
            try:
                mtime = (state_file if state_file.exists() else d).stat().st_mtime
            except Exception:
                pass
            cache_hit = _WS_SUMMARY_CACHE.get(str(state_file))
            if state_file.exists():
                if cache_hit and cache_hit[0] == mtime:
                    summary = cache_hit[1]
                else:
                    try:
                        data = json.loads(state_file.read_text(encoding="utf-8"))
                        summary = {
                            "project_name": data.get("project_name") or "Untitled",
                            "saved_at": data.get("saved_at") or "",
                            "label": data.get("checkpoint_label") or "",
                            "brief": (data.get("brief") or "")[:160],
                            "video_paths": [
                                sl.get("path") for sl in (data.get("source_videos") or [])
                                if isinstance(sl, dict) and sl.get("path")
                            ],
                            "clips": [
                                {"name": c.get("name") or "Clip", "path": c.get("path"), "aspect": c.get("aspect", ""), "srt_path": c.get("srt_path")}
                                for c in (data.get("clips") or []) if isinstance(c, dict) and c.get("path")
                            ],
                        }
                        _WS_SUMMARY_CACHE[str(state_file)] = (mtime, summary)
                    except Exception:
                        summary = {}
            clips = [c for c in summary.get("clips", []) if c.get("path") and Path(c["path"]).exists()]
            videos = [p for p in summary.get("video_paths", []) if p and Path(p).exists()]
            if not summary:
                try:
                    media = [f for f in d.iterdir() if f.is_file() and f.suffix.lower() in VIDEO_EXTS]
                except Exception:
                    media = []
                if not media:
                    continue
                summary = {"project_name": "Recoverable files", "saved_at": "", "label": "no state file", "brief": ""}
                videos = [str(f) for f in media]
            if not clips and not videos and not summary.get("brief") and d.name != current_key:
                continue
            seen.add(d.name)
            items.append({
                "key": d.name,
                "dir": d,
                "project_name": summary.get("project_name", "Untitled"),
                "saved_at": summary.get("saved_at", ""),
                "label": summary.get("label", ""),
                "brief": summary.get("brief", ""),
                "n_videos": len(videos),
                "clips": clips,
                "n_clips": len(clips),
                "mtime": mtime,
                "current": d.name == current_key,
            })
    items.sort(key=lambda x: -x["mtime"])
    return items


def load_workspace_by_code(code_input: str) -> tuple[bool, str]:
    clean_code = normalize_workspace_code(code_input)
    if not clean_code:
        return False, "Enter a valid workspace code first."

    found_dir: Path | None = None
    names_to_try = [clean_code] + ([] if clean_code.startswith("session_") else [f"session_{clean_code}"])
    for name in names_to_try:
        for root in _workspace_roots():
            if (root / name).is_dir():
                found_dir = root / name
                break
        if found_dir:
            break
    if found_dir is None:
        partial: list[Path] = []
        for root in _workspace_roots():
            try:
                partial += [p for p in root.iterdir() if p.is_dir() and clean_code.lower() in p.name.lower()]
            except Exception:
                pass
        if partial:
            found_dir = sorted(partial, key=lambda p: p.stat().st_mtime, reverse=True)[0]
    if found_dir is None:
        return False, (
            f"No saved workspace found for `{clean_code}`. Open the **Saved Work** page to see everything stored here, "
            "or import your exported project `.JSON` under Brand Kit & Settings."
        )

    clean_code = found_dir.name
    state_file = found_dir / "workspace_state.json"
    if state_file.exists() and load_state_from_file(state_file):
        st.session_state["workspace_key"] = clean_code
        return True, f"Loaded workspace `{clean_code}`."

    ckpt_dir = found_dir / "checkpoints"
    if ckpt_dir.exists():
        for ck in sorted(ckpt_dir.glob("*.json"), key=lambda f: f.stat().st_mtime, reverse=True):
            if load_state_from_file(ck):
                st.session_state["workspace_key"] = clean_code
                return True, f"Loaded latest checkpoint in workspace `{clean_code}`."

    st.session_state["workspace_key"] = clean_code
    discovered_videos: list[dict] = []
    discovered_clips: list[dict] = []
    for f in sorted(found_dir.rglob("*")):
        if not f.is_file() or f.name == "workspace_state.json":
            continue
        ext = f.suffix.lower()
        if ext in {".png", ".jpg", ".jpeg", ".webp"} and "logo" in f.name.lower() and not st.session_state.get("logo_path"):
            st.session_state["logo_path"] = str(f)
            st.session_state["logo_name"] = f.name
        elif ext in VIDEO_EXTS and ffmpeg_ready():
            try:
                inf = probe_video(str(f))
                if any(tag in f.name.lower() for tag in ("stitch", "manual", "clip")):
                    discovered_clips.append({
                        "name": f.stem, "path": str(f), "srt_path": None, "start": 0.0,
                        "end": float(inf.get("duration") or 10.0),
                        "aspect": "9:16 Vertical" if inf.get("height", 0) > inf.get("width", 0) else "16:9 Landscape",
                        "resolution": f"{inf.get('width', 0)}x{inf.get('height', 0)}",
                        "meta": {"title": f.stem, "mode": "Recovered Clip"},
                        "caption_style": "Hook / Viral",
                        "youtube": "", "instagram": "", "facebook": "", "caption": "", "description": "",
                    })
                elif len(discovered_videos) < MAX_SOURCE_VIDEOS:
                    discovered_videos.append(_make_video_slot(name=f.name, path=str(f), info=inf))
            except Exception:
                pass

    if discovered_videos or discovered_clips or st.session_state.get("logo_path"):
        st.session_state["source_videos"] = discovered_videos
        st.session_state["active_video_idx"] = 0
        sync_active_video_to_legacy_keys()
        st.session_state["clips"] = discovered_clips
        save_workspace_state(clean_code, checkpoint_label="recovered_from_code")
        return True, f"Opened `{clean_code}` and recovered {len(discovered_videos)} video(s), {len(discovered_clips)} clip(s)."

    st.session_state["last_saved_at"] = f"Opened {clean_code}"
    return True, f"Opened workspace `{clean_code}` (it has no saved state yet)."


def open_saved_workspace(key: str) -> tuple[bool, str]:
    """Save whatever is open right now, then switch to another saved workspace."""
    try:
        if st.session_state.get("source_videos") or st.session_state.get("clips"):
            save_workspace_state(checkpoint_label="before_switch")
    except Exception:
        pass
    ok, msg = load_workspace_by_code(key)
    if ok:
        try:
            st.query_params["ws"] = st.session_state.get("workspace_key", key)
        except Exception:
            pass
    return ok, msg


def clear_rendered_clips_only() -> None:
    for cl in st.session_state.get("clips") or []:
        for k_f in ("path", "srt_path", "ass_path", "external_srt_path", "clean_path", "pro_orig_path"):
            fp = cl.get(k_f)
            if fp:
                Path(fp).unlink(missing_ok=True)
    st.session_state["clips"] = []
    save_workspace_state(checkpoint_label="clips_cleared")


def clear_workspace_data(ws_key: str, reset_session: bool = True) -> None:
    wdir = workspace_dir(ws_key)
    shutil.rmtree(wdir, ignore_errors=True)
    wdir.mkdir(parents=True, exist_ok=True)
    gc.collect()
    if reset_session:
        st.session_state["_sources_cleared"] = True
        st.session_state["brief"] = ""
        st.session_state["brief_analysis"] = None
        st.session_state["campaign_feedback"] = None
        st.session_state["go_ahead_clips"] = False
        st.session_state["source_videos"] = []
        st.session_state["active_video_idx"] = 0
        st.session_state["used_clip_windows"] = []
        st.session_state["offered_clip_windows"] = []
        st.session_state["mix_used_windows"] = {}
        st.session_state["mix_offered_windows"] = {}
        st.session_state["mix_signatures"] = []
        st.session_state["ledger_ignored_clips"] = []
        st.session_state["source_video"] = None
        st.session_state["video_name"] = None
        st.session_state["video_info"] = None
        st.session_state["broken_parts"] = []
        st.session_state["transcript"] = None
        st.session_state["full_srt_path"] = None
        st.session_state["full_srt_name"] = None
        st.session_state["full_srt_cues"] = []
        st.session_state["auto_candidates"] = []
        st.session_state["clips"] = []
        st.session_state["logo_path"] = None
        st.session_state["logo_name"] = None
        st.session_state["voiceover_audio_path"] = None
        st.session_state["voiceover_audio_name"] = None
        st.session_state["project_name"] = "My campaign"
        st.session_state["brand_name"] = ""
        st.session_state["caption_instructions"] = ""
        st.session_state["last_saved_at"] = f"Cleared ({time.strftime('%H:%M:%S')})"


def attach_uploader_percentage_bar(max_mb: int = 2048):
    components.html(
        f"""
        <div id="cs_pct_box" style="font-family:system-ui,-apple-system,sans-serif;background:#151b29;border:1px solid #2b354b;border-radius:12px;padding:11px 13px;color:#f4f5fa;">
          <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:6px;font-size:13px;">
            <span id="cs_pct_lbl">Waiting for video file selection (up to {MAX_SOURCE_VIDEOS} videos)...</span>
            <strong id="cs_pct_val" style="color:#a5b4fc;">0%</strong>
          </div>
          <div style="width:100%;height:9px;background:#090c13;border-radius:999px;overflow:hidden;border:1px solid #293449;">
            <div id="cs_pct_fill" style="width:0%;height:100%;background:linear-gradient(90deg,#6366f1,#22c55e);transition:width 0.1s ease;"></div>
          </div>
          <div id="cs_pct_meta" style="margin-top:5px;font-size:12px;color:#94a3b8;">Max size per file: {max_mb} MB · Up to {MAX_SOURCE_VIDEOS} videos</div>
        </div>
        <script>
          (function() {{
            const parentDoc = window.parent ? window.parent.document : document;
            let boundInput = null;
            let activeJob = 0;

            function scanFile(file) {{
              if (!file) return;
              const jobId = ++activeJob;
              const lbl = document.getElementById("cs_pct_lbl");
              const val = document.getElementById("cs_pct_val");
              const fill = document.getElementById("cs_pct_fill");
              const meta = document.getElementById("cs_pct_meta");

              const total = Math.max(1, file.size || 1);
              const totalMb = (total / (1024 * 1024)).toFixed(1);
              const scanLimit = Math.min(total, 64 * 1024 * 1024);
              const step = 16 * 1024 * 1024;
              let offset = 0;

              lbl.textContent = "Inspecting " + file.name + "...";
              meta.textContent = "0.0 / " + totalMb + " MB";

              function readNext() {{
                if (jobId !== activeJob) return;
                if (offset >= scanLimit) {{
                  fill.style.width = "100%";
                  val.textContent = "100%";
                  meta.textContent = totalMb + " MB ready — click Load Video(s)";
                  lbl.textContent = "Selected: " + file.name;
                  return;
                }}
                const slice = file.slice(offset, offset + step);
                const reader = new FileReader();
                reader.onload = function(ev) {{
                  if (jobId !== activeJob) return;
                  const got = (ev.target && ev.target.result && ev.target.result.byteLength) || slice.size;
                  offset = Math.min(scanLimit, offset + got);
                  const pct = Math.min(100, Math.round((offset / scanLimit) * 100));
                  fill.style.width = pct + "%";
                  val.textContent = pct + "%";
                  meta.textContent = ((offset / scanLimit) * parseFloat(totalMb)).toFixed(1) + " / " + totalMb + " MB";
                  requestAnimationFrame(readNext);
                }};
                reader.readAsArrayBuffer(slice);
              }}
              readNext();
            }}

            function bindUploader() {{
              const inputs = parentDoc.querySelectorAll('[data-testid="stFileUploader"] input[type="file"]');
              if (!inputs || inputs.length === 0) return;
              const target = inputs[0];
              if (target !== boundInput) {{
                boundInput = target;
                target.addEventListener("change", function() {{
                  if (target.files && target.files[0]) {{
                    scanFile(target.files[0]);
                  }}
                }});
              }}
              if (target.files && target.files[0] && document.getElementById("cs_pct_val").textContent === "0%") {{
                scanFile(target.files[0]);
              }}
            }}

            bindUploader();
            const observer = new MutationObserver(bindUploader);
            observer.observe(parentDoc.body, {{ childList: true, subtree: true }});
            setInterval(bindUploader, 1000);
          }})();
        </script>
        """,
        height=96,
    )


def save_upload(uploaded, suffix: str | None = None, show_progress: bool = False) -> Path:
    ws_dir = workspace_dir(st.session_state.get("workspace_key", "default"))
    ext = suffix or Path(uploaded.name).suffix.lower() or ".bin"
    path = ws_dir / f"{next(tempfile._get_candidate_names())}_{int(time.time())}{ext}"
    raw_size = int(getattr(uploaded, "size", 0) or 0)
    avail_mb = free_disk_mb(ws_dir)
    if raw_size > 0 and avail_mb >= 0 and (raw_size / (1024 * 1024)) > (avail_mb - 150):
        raise RuntimeError(f"Not enough disk space ({avail_mb} MB free) to safely save {raw_size / (1024*1024):.1f} MB.")

    written = 0
    chunk_size = 16 * 1024 * 1024
    last_pct = -5
    denom = max(1, raw_size)

    bar = st.progress(0, text="Loading file to disk: 0%") if show_progress else None
    if raw_size > MAX_UPLOAD_MB * 1048576:
        raise RuntimeError(f"File is {raw_size / 1048576:.0f} MB; the limit is {MAX_UPLOAD_MB} MB (set CLIPSTREAM_MAX_UPLOAD_MB to change it).")
    uploaded.seek(0)
    try:
        with path.open("wb") as handle:
            while True:
                chunk = uploaded.read(chunk_size)
                if not chunk:
                    break
                handle.write(chunk)
                written += len(chunk)
                if written > MAX_UPLOAD_MB * 1048576:
                    raise RuntimeError(f"Upload is over the {MAX_UPLOAD_MB} MB limit.")
                pct = min(100, int((written / denom) * 100)) if raw_size > 0 else 50
                if bar is not None and (pct >= last_pct + 5 or pct == 100):
                    last_pct = pct
                    bar.progress(
                        pct,
                        text=f"Loading file to disk: {pct}% ({written / (1024*1024):.1f} MB)",
                    )
    except Exception:
        path.unlink(missing_ok=True)       # never leave a half-written file eating the disk
        raise
    if bar is not None:
        bar.progress(100, text="File loaded to disk: 100%")
    gc.collect()
    return path


def probe_video(path: str) -> dict:
    p = run_cmd([
        "ffprobe", "-v", "error",
        "-show_entries", "format=duration,size:stream=codec_type,codec_name,width,height,r_frame_rate",
        "-of", "json", path,
    ], timeout=60)
    if p.returncode:
        raise RuntimeError(p.stderr[-1800:] or "ffprobe could not inspect this file.")
    data = json.loads(p.stdout or "{}")
    streams = data.get("streams", [])
    v = next((x for x in streams if x.get("codec_type") == "video"), {})
    a = next((x for x in streams if x.get("codec_type") == "audio"), None)
    raw_size = data.get("format", {}).get("size")
    file_size = int(raw_size) if raw_size is not None else (Path(path).stat().st_size if Path(path).exists() else 0)
    return {
        "duration": float(data.get("format", {}).get("duration", 0) or 0),
        "size": file_size,
        "width": int(v.get("width", 0) or 0),
        "height": int(v.get("height", 0) or 0),
        "video_codec": v.get("codec_name", "unknown"),
        "audio_codec": a.get("codec_name", "none") if a else "none",
        "has_audio": bool(a),
        "fps": v.get("r_frame_rate", "unknown"),
    }


def break_video_into_parts(source: str, duration: float, num_parts: int) -> list[dict]:
    src_path = Path(source)
    if not src_path.exists():
        raise RuntimeError("Source video file is missing.")

    ws_dir = workspace_dir(st.session_state.get("workspace_key", "default"))
    n = 5 if int(num_parts) >= 5 else 3
    dur = max(1.0, float(duration or 1.0))
    seg_len = dur / n
    stem = safe_name(src_path.stem)
    ext = src_path.suffix if src_path.suffix.lower() in {".mp4", ".mov", ".mkv", ".webm", ".m4v"} else ".mp4"

    parts_out: list[dict] = []
    prog = st.progress(0, text=f"Breaking video into {n} parts: 0/{n}")

    for i in range(n):
        start_s = round(i * seg_len, 2)
        chunk_dur = round(min(seg_len, max(0.5, dur - start_s)), 2)
        if i > 0 and start_s >= dur - 0.25:
            continue

        out_p = ws_dir / f"{stem}_part{i+1}of{n}_{next(tempfile._get_candidate_names())}{ext}"
        cmd = [
            "ffmpeg", "-y", "-ss", str(start_s), "-i", str(src_path),
            "-t", str(chunk_dur), "-c", "copy", "-avoid_negative_ts", "make_zero",
            str(out_p),
        ]
        res = run_cmd(cmd, timeout=300)

        needs_fallback = (
            res.returncode != 0
            or not out_p.exists()
            or out_p.stat().st_size == 0
        )
        if not needs_fallback:
            try:
                chk = probe_video(str(out_p))
                if chk["duration"] <= 0.1 or chk["width"] <= 0:
                    needs_fallback = True
            except Exception:
                needs_fallback = True

        if needs_fallback:
            out_p.unlink(missing_ok=True)
            res = run_cmd([
                "ffmpeg", "-y", "-ss", str(start_s), "-i", str(src_path),
                "-t", str(chunk_dur), "-c:v", "libx264", "-preset", "ultrafast", "-crf", "24",
                "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "128k",
                "-movflags", "+faststart", str(out_p),
            ], timeout=600)
            if res.returncode or not out_p.exists():
                raise RuntimeError(res.stderr[-1500:] or f"Failed creating Part {i+1}.")

        p_info = probe_video(str(out_p))
        parts_out.append({
            "part_num": i + 1,
            "total_parts": n,
            "label": f"Part {i+1} of {n}",
            "path": str(out_p),
            "start_in_source": start_s,
            "end_in_source": round(start_s + chunk_dur, 2),
            "info": p_info,
        })
        prog.progress(int(((i + 1) / n) * 100), text=f"Breaking video into {n} parts: {i+1}/{n}")

    gc.collect()
    return parts_out


def get_openai_client():
    key = None
    try:
        key = st.secrets.get("OPENAI_API_KEY")
    except Exception:
        pass
    key = key or os.getenv("OPENAI_API_KEY")
    if not key:
        return None
    try:
        from openai import OpenAI
        return OpenAI(api_key=key)
    except Exception as exc:
        raise RuntimeError(f"OpenAI client could not be initialized: {exc}")


def synthesize_voiceover_file(script_text: str) -> Path | None:
    clean_txt = re.sub(r"\s+", " ", (script_text or "").strip())
    if not clean_txt:
        return None
    ws_dir = workspace_dir(st.session_state.get("workspace_key", "default"))
    out_wav = ws_dir / f"vo_{next(tempfile._get_candidate_names())}.wav"

    client = get_openai_client()
    if client is not None:
        try:
            speech_resp = client.audio.speech.create(
                model="gpt-4o-mini-tts",
                voice="alloy",
                input=clean_txt[:2000],
            )
            raw_bytes = speech_resp.read() if hasattr(speech_resp, "read") else bytes(speech_resp)
            if raw_bytes:
                tmp_mp3 = ws_dir / f"vo_raw_{next(tempfile._get_candidate_names())}.mp3"
                tmp_mp3.write_bytes(raw_bytes)
                conv = run_cmd([
                    "ffmpeg", "-y", "-i", str(tmp_mp3),
                    "-ac", "2", "-ar", "44100", "-c:a", "pcm_s16le", str(out_wav),
                ], timeout=120)
                tmp_mp3.unlink(missing_ok=True)
                if conv.returncode == 0 and out_wav.exists() and out_wav.stat().st_size > 0:
                    return out_wav
        except Exception:
            pass

    if shutil.which("espeak"):
        p = run_cmd(["espeak", "-v", "en", "-w", str(out_wav), clean_txt[:1500]], timeout=60)
        if p.returncode == 0 and out_wav.exists() and out_wav.stat().st_size > 0:
            return out_wav

    return None


def extract_document_text(uploaded) -> str:
    name, raw = uploaded.name.lower(), uploaded.getvalue()
    if name.endswith(".pdf"):
        import fitz
        with fitz.open(stream=raw, filetype="pdf") as doc:
            return "\n\n".join(page.get_text() for page in doc).strip()
    if name.endswith(".docx"):
        from docx import Document
        doc = Document(io.BytesIO(raw))
        return "\n".join(p.text for p in doc.paragraphs if p.text.strip())
    if name.endswith((".txt", ".md", ".csv")):
        return raw.decode("utf-8", errors="replace")
    if name.endswith((".png", ".jpg", ".jpeg", ".webp")):
        from PIL import Image
        import pytesseract
        with Image.open(io.BytesIO(raw)) as im:
            return pytesseract.image_to_string(im).strip()
    raise ValueError("Unsupported file type. Use PDF, DOCX, TXT, MD, CSV or an image.")


def parse_json_response(content: str) -> dict:
    text = content.strip()
    text = re.sub(r"^```(?:json)?\s*", "", text)
    text = re.sub(r"\s*```$", "", text)
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end < start:
        raise ValueError("AI response did not contain valid JSON.")
    return json.loads(text[start:end + 1])


def render_fast_voice_reader(text: str, label: str = "🔊 Fast Readout (Zero Data)", uid: str = "tts"):
    clean = (text or "").strip()
    if not clean:
        st.caption("Nothing to read yet.")
        return
    payload = json.dumps(clean[:3500], ensure_ascii=False)
    payload = payload.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
    safe_label = html.escape(label)
    safe_uid = re.sub(r"[^a-zA-Z0-9_]", "", uid) or "tts"
    components.html(
        f"""
        <div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center;font-family:system-ui,-apple-system,sans-serif;">
            <button id="speak_{safe_uid}" style="background:#4f46e5;color:#fff;border:none;border-radius:8px;padding:7px 13px;font-weight:600;cursor:pointer;font-size:13px;">
                {safe_label}
            </button>
            <button id="stop_{safe_uid}" style="background:#1e293b;color:#f8fafc;border:1px solid #334155;border-radius:8px;padding:7px 11px;font-weight:600;cursor:pointer;font-size:13px;">
                ⏹ Stop
            </button>
            <span id="status_{safe_uid}" style="font-size:12px;color:#94a3b8;"></span>
        </div>
        <script>
        const txt_{safe_uid} = {payload};
        const stEl_{safe_uid} = document.getElementById('status_{safe_uid}');
        document.getElementById('speak_{safe_uid}').onclick = () => {{
            if (!('speechSynthesis' in window)) {{
                stEl_{safe_uid}.textContent = 'Speech synthesis unavailable in browser.';
                return;
            }}
            window.speechSynthesis.cancel();
            const u = new SpeechSynthesisUtterance(txt_{safe_uid});
            u.lang = 'en-US';
            u.rate = 1.08;
            u.onstart = () => stEl_{safe_uid}.textContent = 'Reading English voiceover...';
            u.onend = () => stEl_{safe_uid}.textContent = 'Done.';
            window.speechSynthesis.speak(u);
        }};
        document.getElementById('stop_{safe_uid}').onclick = () => {{
            if ('speechSynthesis' in window) window.speechSynthesis.cancel();
            stEl_{safe_uid}.textContent = 'Stopped.';
        }};
        </script>
        """,
        height=44,
    )


# ----------------------------- HOOK HELPERS -----------------------------
def transcript_slice(transcript: dict | None, start: float, end: float) -> str:
    if not isinstance(transcript, dict):
        return ""
    segs = transcript.get("segments") or []
    parts = []
    for sg in segs:
        if not isinstance(sg, dict):
            continue
        s_a = float(sg.get("start", 0.0) or 0.0)
        s_b = float(sg.get("end", 0.0) or 0.0)
        if s_b > start and s_a < end:
            txt = re.sub(r"\s+", " ", str(sg.get("text", "")).strip())
            if txt:
                parts.append(txt)
    joined = " ".join(parts).strip()
    if joined:
        return joined
    full_txt = str(transcript.get("text") or "").strip()
    return full_txt[:350] if segs == [] else ""


def _extract_key_terms(text: str, limit: int = 6) -> list[str]:
    counts: dict[str, int] = {}
    for tok in re.findall(r"[A-Za-z][A-Za-z0-9'-]{2,}", str(text or "").lower()):
        clean = tok.strip("'-")
        if len(clean) < 3 or clean in HOOK_STOPWORDS:
            continue
        counts[clean] = counts.get(clean, 0) + 1
    ranked = sorted(counts.items(), key=lambda kv: (-kv[1], -len(kv[0]), kv[0]))
    return [w for w, _ in ranked[:limit]]


def _extract_best_spoken_hook(spoken_text: str) -> str:
    clean = re.sub(r"\s+", " ", str(spoken_text or "")).strip()
    if not clean:
        return ""

    clauses = [c.strip(" ,;:-") for c in re.split(r"[.!?\n]+|,\s+", clean) if len(c.strip()) >= 8]
    best_phrase = ""
    best_score = -999.0

    for clause in clauses:
        words = clause.split()
        if len(words) < 3:
            continue

        candidate_words = words[:6]
        while len(candidate_words) > 3 and candidate_words[0].lower() in HOOK_FILLER_STARTERS:
            candidate_words.pop(0)

        phrase = " ".join(candidate_words).strip()
        if not phrase:
            continue

        content_words = [
            w for w in candidate_words
            if len(re.sub(r"[^A-Za-z]", "", w)) >= 3 and w.lower() not in HOOK_STOPWORDS
        ]
        score = float(len(content_words)) * 2.0
        if 3 <= len(candidate_words) <= 6:
            score += 2.5
        if any(ch.isdigit() for ch in phrase):
            score += 1.5
        if len(phrase) <= 42:
            score += 1.0
        else:
            score -= 2.0

        if score > best_score:
            best_score = score
            best_phrase = phrase[:44]

    if best_phrase:
        return best_phrase

    words = clean.split()
    return (" ".join(words[:5]) + ("..." if len(words) > 5 else ""))[:44]


def _extract_brief_hook(brief: str, analysis: dict | None = None, clip_index: int = 0) -> str:
    candidates: list[str] = []
    an = analysis if isinstance(analysis, dict) else {}

    for field in ("must_include", "required_scenes_or_moments", "deliverables", "caption_requirements"):
        for item in (an.get(field) or []):
            s = re.sub(r"\s+", " ", str(item or "")).strip(" -•*\t")
            if 6 <= len(s) <= 44:
                candidates.append(s)

    summary = str(an.get("plain_english_summary") or "").strip()
    if summary:
        terms = _extract_key_terms(summary, limit=3)
        if terms:
            candidates.append(" ".join(w.capitalize() for w in terms)[:44])

    for line in str(brief or "").splitlines():
        ln = re.sub(r"\s+", " ", line).strip(" -•*\t")
        if 6 <= len(ln) <= 44 and not ln.startswith("#"):
            candidates.append(ln)

    terms = _extract_key_terms(brief or "", limit=4)
    if terms:
        candidates.append(f"Key focus: {' · '.join(w.capitalize() for w in terms[:2])}"[:44])

    if not candidates:
        return f"Highlight Moment #{clip_index + 1}"
    return candidates[clip_index % len(candidates)][:44]


def _is_weak_hook(hook_text: str) -> bool:
    clean = re.sub(r"\s+", " ", str(hook_text or "")).strip()
    if not clean or len(clean) < 8:
        return True
    if clean.lower().startswith(("highlight moment #", "key focus:")):
        return True
    meaningful = [
        w for w in re.findall(r"[A-Za-z0-9]+", clean.lower())
        if len(w) >= 3 and w not in HOOK_STOPWORDS and w not in HOOK_FILLER_STARTERS
    ]
    return len(meaningful) < 2


def pick_good_hook(
    spoken_text: str,
    brief: str = "",
    analysis: dict | None = None,
    clip_index: int = 0,
    custom_hook: str = "",
    force_custom: bool = False,
) -> str:
    clean_custom = normalize_english_subtitle_text(custom_hook)[:64]
    if force_custom and clean_custom:
        return clean_custom

    spoken_hook = _extract_best_spoken_hook(spoken_text)
    brief_hook = _extract_brief_hook(brief, analysis=analysis, clip_index=clip_index)

    if spoken_hook and brief_hook:
        chosen = brief_hook if (clip_index % 3 == 2 and len(brief_hook) <= 40) else spoken_hook
    elif spoken_hook:
        chosen = spoken_hook
    else:
        chosen = brief_hook

    if clean_custom and _is_weak_hook(chosen):
        return clean_custom
    return chosen


# ----------------------------- PEAK-MOMENT ENGINE (MULTI-VIDEO MIX) ----
# Every loaded video is scanned (audio loudness, on-screen motion, speech,
# brief keywords). Each clip is built from moments taken from DIFFERENT videos,
# the total always tallies with the seconds you typed, and no two clips share
# the same recipe. If no signal exists at all, spots are guessed at random.
def _norm_windows(windows) -> list[list[float]]:
    out: list[list[float]] = []
    for w in windows or []:
        if isinstance(w, (list, tuple)) and len(w) >= 2:
            try:
                a, b = float(w[0]), float(w[1])
            except (TypeError, ValueError):
                continue
            if b > a:
                out.append([a, b])
    return out


def _dedupe_windows(windows) -> list[list[float]]:
    seen: set[tuple[float, float]] = set()
    out: list[list[float]] = []
    for a, b in _norm_windows(windows):
        key = (round(a, 1), round(b, 1))
        if key in seen:
            continue
        seen.add(key)
        out.append([key[0], key[1]])
    return out


def _union_length(intervals: list[tuple[float, float]]) -> float:
    total = 0.0
    cur_s: float | None = None
    cur_e: float | None = None
    for a, b in sorted(intervals):
        if b <= a:
            continue
        if cur_e is None or a > cur_e:
            if cur_e is not None and cur_s is not None:
                total += cur_e - cur_s
            cur_s, cur_e = a, b
        else:
            cur_e = max(cur_e, b)
    if cur_e is not None and cur_s is not None:
        total += cur_e - cur_s
    return total


def window_overlap_fraction(start: float, end: float, windows: list[list[float]]) -> float:
    span = max(0.001, float(end) - float(start))
    clipped = [(max(a, start), min(b, end)) for a, b in windows if b > start and a < end]
    return min(1.0, _union_length(clipped) / span)


def used_coverage_fraction(duration: float, windows) -> float:
    dur = max(1.0, float(duration or 1.0))
    ivs = [(max(0.0, a), min(dur, b)) for a, b in _norm_windows(windows)]
    return min(1.0, _union_length(ivs) / dur)


def compute_energy_profile(video_path: str, duration: float = 0.0, has_audio: bool = True) -> list[float] | None:
    """Per-second loudness (0..1) of the source audio. Cached beside the video file."""
    if not has_audio or not video_path:
        return None
    vp = Path(video_path)
    if not vp.exists():
        return None
    cache = vp.with_name(vp.name + ".energy.json")
    try:
        if cache.exists() and cache.stat().st_mtime >= vp.stat().st_mtime:
            cached = json.loads(cache.read_text(encoding="utf-8"))
            if isinstance(cached, list) and cached:
                return [float(x) for x in cached]
    except Exception:
        pass
    try:
        import numpy as np
    except Exception:
        return None

    sr = 8000
    sec_bytes = sr * 2
    cmd = ["ffmpeg", "-v", "error", "-i", str(vp), "-vn", "-ac", "1", "-ar", str(sr), "-f", "s16le", "-"]
    levels: list[float] = []
    leftover = b""
    t0 = time.time()
    try:
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    except Exception:
        return None
    try:
        while True:
            chunk = proc.stdout.read(sec_bytes * 30) if proc.stdout else b""
            if not chunk:
                break
            data = leftover + chunk
            n_full = len(data) // sec_bytes
            if n_full:
                arr = np.frombuffer(data[: n_full * sec_bytes], dtype=np.int16).astype(np.float32).reshape(n_full, sr)
                rms = np.sqrt(np.mean(arr * arr, axis=1)) / 32768.0
                levels.extend((20.0 * np.log10(rms + 1e-5)).tolist())
            leftover = data[n_full * sec_bytes:]
            if time.time() - t0 > 900:
                proc.kill()
                return None
        if len(leftover) >= sec_bytes // 4:
            arr = np.frombuffer(leftover[: (len(leftover) // 2) * 2], dtype=np.int16).astype(np.float32)
            if arr.size:
                rms = float(np.sqrt(np.mean(arr * arr))) / 32768.0
                levels.append(float(20.0 * np.log10(rms + 1e-5)))
    except Exception:
        return None
    finally:
        try:
            if proc.stdout:
                proc.stdout.close()
        except Exception:
            pass
        try:
            proc.wait(timeout=5)
        except Exception:
            proc.kill()

    if len(levels) < 2:
        return None
    lv = np.array(levels, dtype=np.float32)
    lo, hi = float(np.percentile(lv, 10)), float(np.percentile(lv, 95))
    if hi - lo < 3.0:
        profile = [0.5] * len(levels)
    else:
        profile = np.clip((lv - lo) / (hi - lo), 0.0, 1.0).round(3).tolist()
    try:
        cache.write_text(json.dumps(profile), encoding="utf-8")
    except Exception:
        pass
    return [float(x) for x in profile]


def compute_motion_profile(video_path: str, duration: float = 0.0) -> list[float] | None:
    """Per-second visual activity (0..1) from frame-to-frame change. Works on silent videos.
    Cached beside the video file. Gives up after ~4 minutes (very long videos)."""
    if not video_path:
        return None
    vp = Path(video_path)
    if not vp.exists():
        return None
    cache = vp.with_name(vp.name + ".motion.json")
    try:
        if cache.exists() and cache.stat().st_mtime >= vp.stat().st_mtime:
            cached = json.loads(cache.read_text(encoding="utf-8"))
            if isinstance(cached, list):
                return [float(x) for x in cached] if cached else None
    except Exception:
        pass
    try:
        import numpy as np
    except Exception:
        return None

    fps, w, h = 4, 48, 28
    frame_bytes = w * h
    cmd = [
        "ffmpeg", "-nostdin", "-v", "error", "-threads", "2", "-i", str(vp), "-an", "-sn",
        "-vf", f"fps={fps},scale={w}:{h},format=gray", "-f", "rawvideo", "-",
    ]
    diffs: list[float] = []
    prev = None
    buf = b""
    t0 = time.time()
    try:
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    except Exception:
        return None
    try:
        while True:
            chunk = proc.stdout.read(frame_bytes * fps * 10) if proc.stdout else b""
            if not chunk:
                break
            buf += chunk
            n_full = len(buf) // frame_bytes
            if n_full:
                block = np.frombuffer(buf[: n_full * frame_bytes], dtype=np.uint8).reshape(n_full, frame_bytes).astype(np.float32)
                stacked = block if prev is None else np.vstack([prev[None, :], block])
                step_diffs = np.abs(np.diff(stacked, axis=0)).mean(axis=1) if len(stacked) > 1 else np.zeros(0, dtype=np.float32)
                if prev is None:
                    diffs.append(0.0)
                diffs.extend(step_diffs.tolist())
                prev = block[-1].copy()
                del block, stacked
            buf = buf[n_full * frame_bytes:]
            if time.time() - t0 > 240:
                proc.kill()
                return None
    except Exception:
        return None
    finally:
        try:
            if proc.stdout:
                proc.stdout.close()
        except Exception:
            pass
        try:
            proc.wait(timeout=5)
        except Exception:
            proc.kill()

    if len(diffs) < fps:
        return None
    n_sec = len(diffs) // fps
    per_sec = [float(np.mean(diffs[i * fps:(i + 1) * fps])) for i in range(n_sec)]
    arr = np.array(per_sec, dtype=np.float32)
    lo, hi = float(np.percentile(arr, 10)), float(np.percentile(arr, 95))
    if hi - lo < 0.4:
        profile: list[float] = []
    else:
        profile = np.clip((arr - lo) / (hi - lo), 0.0, 1.0).round(3).tolist()
    try:
        cache.write_text(json.dumps(profile), encoding="utf-8")
    except Exception:
        pass
    return [float(x) for x in profile] or None


def _transcript_density(transcript: dict | None, n_secs: int, key_terms: list[str]):
    words = [0.0] * n_secs
    hits = [0.0] * n_secs
    starts: list[float] = []
    key_set = {k.lower() for k in key_terms}
    segs = (transcript or {}).get("segments") if isinstance(transcript, dict) else None
    for sg in segs or []:
        if not isinstance(sg, dict):
            continue
        try:
            s = float(sg.get("start", 0.0) or 0.0)
            e = float(sg.get("end", 0.0) or 0.0)
        except (TypeError, ValueError):
            continue
        toks = re.findall(r"[a-z0-9']+", str(sg.get("text", "")).lower())
        wc = len(toks)
        if wc == 0:
            continue
        kh = sum(1 for t in toks if t in key_set)
        if e <= s:
            e = s + max(1.0, wc / 2.5)
        starts.append(s)
        span = max(0.001, e - s)
        for i in range(max(0, int(s)), min(n_secs - 1, int(e)) + 1):
            ov = max(0.0, min(e, i + 1) - max(s, i))
            if ov > 0:
                words[i] += wc * (ov / span)
                hits[i] += kh * (ov / span)
    return words, hits, starts


def _prefix_sums(arr: list[float]) -> list[float]:
    out = [0.0]
    for v in arr:
        out.append(out[-1] + v)
    return out


def _snap_to_segment_start(start: float, seg_starts: list[float], max_s: float, tol: float = 1.5) -> float:
    if not seg_starts:
        return start
    nearest = min(seg_starts, key=lambda x: abs(x - start))
    if abs(nearest - start) <= tol:
        return max(0.0, min(max_s, nearest))
    return start


def _gap_for(n_parts: int) -> float:
    return 2.0 if n_parts <= 4 else 0.75


def _choose_part_count(total_target: float, requested: int = 0, n_src: int = 1) -> int:
    """How many moments one clip holds. requested=0 means Auto (at least one per loaded video)."""
    try:
        req = int(requested or 0)
    except (TypeError, ValueError):
        req = 0
    wanted = req if req > 0 else max(int(n_src or 1), 3 if total_target <= 30.0 else 4)
    wanted = max(1, min(12, wanted))
    while wanted > 1 and total_target / wanted < 1.0:
        wanted -= 1
    return wanted


def _source_scorer(src: dict, key_terms: list[str]):
    """Returns (score_fn(start,end) -> float, speech_segment_starts)."""
    dur = max(0.5, float(src.get("duration") or 0.5))
    n_secs = int(math.ceil(dur)) + 1
    words, hits, seg_starts = _transcript_density(src.get("transcript"), n_secs, key_terms)
    has_speech = sum(words) > 0

    def fit(arr):
        if not arr or len(arr) < 2:
            return None
        a = [float(x) for x in arr]
        if len(a) < n_secs:
            a += [a[-1]] * (n_secs - len(a))
        return a[:n_secs]

    energy = fit(src.get("energy"))
    motion = fit(src.get("motion"))
    e_pre = _prefix_sums(energy) if energy else []
    m_pre = _prefix_sums(motion) if motion else []
    w_pre = _prefix_sums(words)
    h_pre = _prefix_sums(hits)

    def score(s: float, e: float) -> float:
        i0 = max(0, int(s))
        i1 = max(i0 + 1, min(n_secs, int(math.ceil(e))))
        span = max(1, i1 - i0)
        sc = 0.0
        if energy:
            sc += 0.45 * ((e_pre[i1] - e_pre[i0]) / span) + 0.15 * max(energy[i0:i1])
        if motion:
            sc += 0.40 * ((m_pre[i1] - m_pre[i0]) / span) + 0.15 * max(motion[i0:i1])
        if has_speech:
            sc += 0.30 * min(1.0, ((w_pre[i1] - w_pre[i0]) / span) / 3.0)
            sc += 0.45 * min(1.0, ((h_pre[i1] - h_pre[i0]) / span) / 0.6)
        return sc

    return score, seg_starts


def _interleave(groups: list[list[dict]]) -> list[dict]:
    groups = [list(g) for g in groups if g]
    out: list[dict] = []
    while any(groups):
        for g in groups:
            if g:
                out.append(g.pop(0))
    return out


def _order_moments(chosen: list[dict], order_mode: str, rng: random.Random) -> list[dict]:
    if len(chosen) < 2:
        return chosen
    mode = str(order_mode or "")
    if mode.startswith("Shuffle"):
        out = list(chosen)
        rng.shuffle(out)
        return out
    pool = list(chosen)
    best = None
    if mode.startswith("Strongest"):
        best = max(pool, key=lambda m: m.get("score", 0.0))
        pool.remove(best)
    by_src: dict[str, list[dict]] = {}
    for m in sorted(pool, key=lambda x: x["start"]):
        by_src.setdefault(m["source"], []).append(m)
    groups = list(by_src.values())
    rng.shuffle(groups)
    out = _interleave(groups)
    return ([best] + out) if best else out


def _moments_signature(moments: list[dict]) -> str:
    parts = [
        f"{Path(str(m.get('source'))).name}@{round(float(m['start']))}-{round(float(m['end']))}"
        for m in sorted(moments, key=lambda x: (str(x.get("source")), float(x["start"])))
    ]
    return "|".join(parts)


def _usable_total(sources: list[dict]) -> float:
    return sum(max(0.0, float(s["duration"]) - float(s.get("min_start") or 0.0)) for s in sources)


# ======================= UNIQUE FOOTAGE ENGINE =======================
# One brain for choosing, de-duplicating and verifying moments. Pure logic (no Streamlit calls) so it is
# easy to test. Rules it enforces:
#   * a clip never uses the same or overlapping time range twice (even by a fraction of a second)
#   * a clip never reuses footage that another clip already used, unless "allow reuse" is switched on
#   * near-identical moments are caught by time overlap, repeated dialogue (transcript similarity) and,
#     for speech-free footage, a matching loudness pattern
#   * cuts start and end on whole sentences; question + answer and short reactions stay together
#   * if there is not enough fresh footage the clip comes out shorter (and says so) instead of repeating
EPS_S = 0.05                 # overlap smaller than this is treated as "touching", not "overlapping"
CLAIM_PAD_S = 0.30           # guard band kept around every claimed moment
TEXT_DUP_AT = 0.50           # text similarity at or above this = same dialogue
MIN_TEXT_TOKENS = 10         # shorter texts cannot be judged by words
PROFILE_DUP_AT = 0.985       # loudness-pattern correlation at or above this = same audio
_FILLER_TOKENS = frozenset({"um", "uh", "umm", "uhh", "erm", "hmm", "uhm"})
_REACT_TOKENS = frozenset({"wow", "haha", "hahaha", "lol", "omg", "whoa", "seriously", "amazing", "crazy",
                           "insane", "incredible", "unbelievable", "oops", "yikes"})
_CONT_STARTS = frozenset({"and", "but", "or", "because", "which", "then", "also", "plus", "cause", "though"})
_SIG_STOP = frozenset({
    "that", "this", "with", "have", "from", "they", "them", "then", "than", "were", "been", "what", "when",
    "your", "just", "like", "will", "would", "could", "should", "there", "their", "about", "into", "some",
    "very", "really", "also", "because", "going", "gonna", "know", "think", "thing", "things", "yeah", "okay",
})
_SENT_END_RE = re.compile(r"[.?!…][\"'”’)\]]*\s*$")


def _merge_ivs(ivs, gap: float = 0.0) -> list[tuple[float, float]]:
    """Sorted, merged (start, end) tuples. Accepts any iterable of 2-item lists/tuples."""
    pts: list[tuple[float, float]] = []
    for iv in ivs or []:
        try:
            a, b = float(iv[0]), float(iv[1])
        except (TypeError, ValueError, IndexError):
            continue
        if b > a:
            pts.append((a, b))
    pts.sort()
    out: list[tuple[float, float]] = []
    for a, b in pts:
        if out and a <= out[-1][1] + gap:
            if b > out[-1][1]:
                out[-1] = (out[-1][0], b)
        else:
            out.append((a, b))
    return out


def _covered(a: float, b: float, merged: list[tuple[float, float]]) -> float:
    """Seconds of [a, b] that fall inside the merged intervals."""
    tot = 0.0
    for x, y in merged:
        if y <= a:
            continue
        if x >= b:
            break
        tot += min(b, y) - max(a, x)
    return tot


@functools.lru_cache(maxsize=8192)
def _text_sig(text: str):
    toks = tuple(re.findall(r"[a-z0-9']+", str(text or "").lower()))
    shingles = frozenset(zip(toks, toks[1:], toks[2:]))
    content = frozenset(t for t in toks if len(t) > 3 and t not in _SIG_STOP)
    return toks, shingles, content


def text_similarity(a: str, b: str) -> float:
    """0..1. At or above TEXT_DUP_AT two pieces of speech are the same dialogue (even if re-timed or re-worded a bit)."""
    ta, sa, ca = _text_sig(a)
    tb, sb, cb = _text_sig(b)
    if min(len(ta), len(tb)) < MIN_TEXT_TOKENS:
        return 0.0
    shared = len(sa & sb)
    contain = (shared / max(1, min(len(sa), len(sb)))) if (shared >= 4) else 0.0
    jac = 0.0
    if min(len(ca), len(cb)) >= 12:          # same topic is fine; only near-identical word sets count as a re-worded repeat
        jac = len(ca & cb) / max(1, len(ca | cb))
    return max(contain, jac * (TEXT_DUP_AT / 0.85))


def _pearson(x: list[float], y: list[float]) -> float | None:
    n = min(len(x), len(y))
    if n < 6:
        return None
    mx, my = sum(x[:n]) / n, sum(y[:n]) / n
    vx = sum((v - mx) ** 2 for v in x[:n]) / n
    vy = sum((v - my) ** 2 for v in y[:n]) / n
    if vx < 0.0016 or vy < 0.0016:        # std below 0.04: flat audio says nothing
        return None
    cov = sum((x[i] - mx) * (y[i] - my) for i in range(n)) / n
    return cov / math.sqrt(vx * vy)


class FootageEngine:
    """Picks, de-duplicates and verifies moments across every loaded video."""

    def __init__(self, sources: list[dict], key_terms=(), must_terms=(), rng: random.Random | None = None,
                 used: dict | None = None, offered: dict | None = None, used_texts=(),
                 allow_reuse: bool = False, smart_cuts: bool = True):
        self.src = list(sources)
        self.n = len(self.src)
        self.rng = rng or random.Random()
        self.key_terms = [str(t).lower() for t in key_terms if t]
        self.must = [str(t).lower() for t in must_terms if t and len(str(t)) > 2]
        self.allow_reuse = bool(allow_reuse)
        self.smart = bool(smart_cuts)
        self.idx = {s["path"]: i for i, s in enumerate(self.src)}
        self.scorers = [_source_scorer(s, self.key_terms) for s in self.src]
        self.units = [self._build_units(s) if self.smart else [] for s in self.src]
        self._words = [self._build_words(s) for s in self.src]
        self._segs = [self._build_segs(s) for s in self.src]
        self.set_ledger(used, offered, used_texts)
        self._claims: dict = {}
        self._scarcity = 0.0
        self._pools: dict = {}
        self._wtext: dict = {}

    # ------------------------------------------------------------------ ledger
    def set_ledger(self, used, offered=None, used_texts=()) -> None:
        self.used = [_merge_ivs((used or {}).get(s["path"], [])) for s in self.src]
        self.offered = [_merge_ivs((offered or {}).get(s["path"], [])) for s in self.src]
        self.used_texts = [t for t in (used_texts or []) if t]
        self.batch = [[] for _ in self.src]
        self.batch_texts: list[str] = []
        self._claims = {}

    def fresh_seconds(self) -> float:
        """Footage that no rendered clip has used yet."""
        tot = 0.0
        for k, s in enumerate(self.src):
            lo = float(s.get("min_start") or 0.0)
            span = max(0.0, float(s["duration"]) - lo)
            tot += max(0.0, span - _covered(lo, float(s["duration"]), self.used[k]))
        return tot

    def usable_seconds(self) -> float:
        return sum(max(0.0, float(s["duration"]) - float(s.get("min_start") or 0.0)) for s in self.src)

    def _claim(self, tag, k: int, s: float, e: float, text: str = "") -> None:
        self._claims[tag] = (k, s, e, text)
        self._rebuild_batch()

    def _unclaim(self, tag) -> None:
        if self._claims.pop(tag, None) is not None:
            self._rebuild_batch()

    def _rebuild_batch(self) -> None:
        per: list[list] = [[] for _ in self.src]
        texts = []
        for k, s, e, t in self._claims.values():
            per[k].append((max(0.0, s - CLAIM_PAD_S), e + CLAIM_PAD_S))
            if t:
                texts.append(t)
        self.batch = [_merge_ivs(p) for p in per]
        self.batch_texts = texts

    # ------------------------------------------------------------------ transcript structure
    @staticmethod
    def _build_words(src: dict):
        tr = src.get("transcript")
        words = (tr or {}).get("words") if isinstance(tr, dict) else None
        out = []
        for w in words or []:
            if not isinstance(w, dict):
                continue
            try:
                a, b = float(w.get("start")), float(w.get("end"))
            except (TypeError, ValueError):
                continue
            tok = str(w.get("word") or "").strip()
            if tok and b >= a:
                out.append((a, b, tok))
        out.sort()
        return out, [x[0] for x in out]

    @staticmethod
    def _build_segs(src: dict):
        tr = src.get("transcript")
        out = []
        for g in ((tr or {}).get("segments") or []) if isinstance(tr, dict) else []:
            if not isinstance(g, dict):
                continue
            txt = re.sub(r"\s+", " ", str(g.get("text") or "")).strip()
            if not txt:
                continue
            try:
                a = float(g.get("start") or 0.0)
                b = float(g.get("end") or a)
            except (TypeError, ValueError):
                continue
            out.append((a, max(b, a + 0.2), txt))
        out.sort()
        return out, [x[0] for x in out]

    def _build_units(self, src: dict) -> list[dict]:
        """Spoken sentences (start, end, text). Edges are refined with word timing when the transcript has it."""
        segs, _ = self._build_segs(src)
        if not segs:
            return []
        dur = float(src["duration"])
        raw: list[list] = []
        cur = None
        prev_end = None
        for a, b, txt in segs:
            if cur is not None and prev_end is not None and a - prev_end > 2.5:
                raw.append(cur)          # a long pause is a natural break
                cur = None
            if cur is None:
                cur = [a, b, [txt]]
            else:
                cur[1] = b
                cur[2].append(txt)
            prev_end = b
            if _SENT_END_RE.search(txt) or (cur[1] - cur[0]) >= 12.0:
                raw.append(cur)
                cur = None
        if cur is not None:
            raw.append(cur)
        words, wstarts = self._build_words(src)
        units: list[dict] = []
        for a, b, parts in raw:
            if words:
                i0 = bisect.bisect_left(wstarts, a - 0.35)
                i1 = bisect.bisect_right(wstarts, b - 0.05)
                sel = words[i0:i1]
                if sel:
                    a2, b2 = sel[0][0], max(w[1] for w in sel[-3:])
                    if b2 > a2 and abs(a2 - a) <= 1.0 and abs(b2 - b) <= 1.0:
                        a, b = a2, b2
            a, b = max(0.0, a), min(dur, b)
            if b - a < 0.2:
                continue
            txt = " ".join(parts).strip()
            units.append({"a": a, "b": b, "t": txt, "wc": len(txt.split())})
        units.sort(key=lambda u: u["a"])
        # a later unit can never begin before the previous one ended
        for i in range(1, len(units)):
            if units[i]["a"] < units[i - 1]["b"]:
                units[i]["a"] = units[i - 1]["b"]
        return [u for u in units if u["b"] - u["a"] >= 0.2]

    def wtext(self, k: int, s: float, e: float) -> str:
        """The words actually spoken between s and e."""
        key = (k, round(s, 2), round(e, 2))
        hit = self._wtext.get(key)
        if hit is not None:
            return hit
        words, wstarts = self._words[k]
        if words:
            i0 = bisect.bisect_left(wstarts, s - 0.02)
            i1 = bisect.bisect_left(wstarts, e - 0.08)
            txt = " ".join(w[2] for w in words[i0:i1])
        else:
            segs, sstarts = self._segs[k]
            parts = []
            if segs:
                i0 = bisect.bisect_left(sstarts, s - 40.0)
                for a, b, t in segs[i0:]:
                    if a >= e:
                        break
                    mid = (a + b) / 2.0
                    if s <= mid <= e or (min(b, e) - max(a, s)) >= 0.5 * (b - a):
                        parts.append(t)
            txt = " ".join(parts)
        txt = re.sub(r"\s+", " ", txt).strip()
        self._wtext[key] = txt
        return txt

    # ------------------------------------------------------------------ candidate windows
    def _lead(self, U, i, lo_s):
        prev_b = U[i - 1]["b"] if i else 0.0
        pad = min(0.18, max(0.0, (U[i]["a"] - prev_b) / 2.0))
        return max(lo_s, U[i]["a"] - pad)

    def _tail(self, U, j, dur):
        next_a = U[j + 1]["a"] if j + 1 < len(U) else dur
        pad = min(0.30, max(0.0, (next_a - U[j]["b"]) / 2.0))
        return min(dur, U[j]["b"] + pad)

    def _unit_windows(self, k: int, d: float, lo_f: float, hi_f: float, max_gap: float):
        src = self.src[k]
        U = self.units[k]
        dur = float(src["duration"])
        lo_s = float(src.get("min_start") or 0.0)
        d_lo, d_hi = max(2.0, d * lo_f), d * hi_f + 0.4
        out = []
        n = len(U)
        for i in range(n):
            if U[i]["a"] < lo_s - 0.01:
                continue
            if (i > 0 and U[i - 1]["t"].rstrip().endswith("?") and U[i]["a"] - U[i - 1]["b"] <= 2.0
                    and U[i - 1]["a"] >= lo_s):
                continue                      # an answer starts with its question, not without it
            s = self._lead(U, i, lo_s)
            j = i
            while j < n:
                if j > i and U[j]["a"] - U[j - 1]["b"] > max_gap:
                    break
                e = self._tail(U, j, dur)
                span = e - s
                if span > d_hi:
                    break
                if span >= d_lo:
                    if (U[j]["t"].rstrip().endswith("?") and j + 1 < n
                            and U[j + 1]["a"] - U[j]["b"] <= 2.5):
                        j += 1                # keep the answer with its question
                        continue
                    out.append((i, j, round(s, 2), round(e, 2)))
                    if j + 1 < n and U[j + 1]["wc"] <= 4 and U[j + 1]["a"] - U[j]["b"] <= 1.2:
                        e2 = self._tail(U, j + 1, dur)      # a short reaction belongs to what came before
                        if e2 - s <= d_hi:
                            out.append((i, j + 1, round(s, 2), round(e2, 2)))
                j += 1
        return out

    def _score_unit_window(self, k: int, i: int, j: int, s: float, e: float):
        U = self.units[k]
        base = self.scorers[k][0](s, e)
        seg = U[i:j + 1]
        dur = max(0.5, e - s)
        text = " ".join(u["t"] for u in seg)
        low = text.lower()
        toks = re.findall(r"[a-z']+", low)
        wc = len(toks)
        wps = wc / dur
        speech = sum(u["b"] - u["a"] for u in seg)
        sil = max(0.0, 1.0 - speech / dur)
        fill = (sum(1 for t in toks if t in _FILLER_TOKENS) + low.count("you know")) / max(1, wc)
        react = sum(1 for t in toks if t in _REACT_TOKENS)
        must_hits = sum(1 for t in self.must if t in low)
        sc = (base + 0.25 + 0.20 * min(1.0, wps / 2.2) - 0.7 * max(0.0, sil - 0.12) - 0.8 * max(0.0, fill - 0.10)
              + 0.08 * min(3, text.count("?")) + 0.06 * min(3, text.count("!")) + 0.10 * min(2, react)
              + 0.30 * min(2, must_hits))
        if toks and toks[0] in _CONT_STARTS:
            sc -= 0.15
        if not _SENT_END_RE.search(seg[-1]["t"].strip()):
            sc -= 0.10
        return sc, text

    @staticmethod
    def _valley(energy, t: float, radius: float, lo: float, hi: float) -> float:
        if not energy:
            return t
        best, best_v = t, None
        for i in range(max(0, int(t - radius)), int(t + radius) + 2):
            c = i + 0.5
            if i >= len(energy) or c < lo or c > hi:
                continue
            v = energy[i] + 0.02 * abs(c - t)
            if best_v is None or v < best_v:
                best, best_v = c, v
        return best

    def _grid_windows(self, k: int, d: float):
        src = self.src[k]
        dur = float(src["duration"])
        lo_s = max(0.0, min(float(src.get("min_start") or 0.0), max(0.0, dur - 0.8)))
        d = max(0.5, min(float(d), dur - lo_s))
        max_s = max(lo_s, dur - d)
        score = self.scorers[k][0]
        if max_s <= lo_s + 0.05:
            return [(round(lo_s, 2), round(min(dur, lo_s + d), 2), score(lo_s, dur))]
        step = max(0.5, d / 3.0, dur / 700.0)
        t = lo_s + self.rng.uniform(0.0, step)
        starts = [lo_s, max_s]
        while t <= max_s + 1e-6:
            starts.append(min(max_s, t))
            t += step
        energy = src.get("energy") if self.smart else None
        out, seen = [], set()
        for st0 in sorted(set(round(x, 1) for x in starts)):
            s2 = self._valley(energy, st0, 1.2, lo_s, max_s) if energy else st0
            e2 = min(dur, s2 + d)
            if e2 - s2 < min(d, 0.8) - 1e-6:
                continue
            key = round(s2, 1)
            if key in seen:
                continue
            seen.add(key)
            out.append((round(s2, 2), round(e2, 2), score(s2, e2)))
        return out

    def pool(self, k: int, d: float, level: int):
        """Scored candidate windows (start, end, score) of about d seconds in source k."""
        lvl = 0 if level <= 0 else 1
        key = (k, round(d * 2) / 2.0, lvl)
        hit = self._pools.get(key)
        if hit is not None:
            return hit
        lo_f, hi_f, gap = (0.80, 1.25, 1.6) if lvl == 0 else (0.55, 1.70, 3.0)
        U = self.units[k]
        dur = float(self.src[k]["duration"])
        speechy = bool(U) and sum(u["b"] - u["a"] for u in U) >= 0.20 * dur
        out = []
        if U and speechy:
            for i, j, s, e in self._unit_windows(k, d, lo_f, hi_f, gap):
                sc, text = self._score_unit_window(k, i, j, s, e)
                self._wtext[(k, round(s, 2), round(e, 2))] = re.sub(r"\s+", " ", text).strip()
                out.append((s, e, sc + self.rng.uniform(0.0, 0.15)))
        if (not out) or lvl >= 1 or not speechy:
            for s, e, sc in self._grid_windows(k, d):
                out.append((s, e, sc + self.rng.uniform(0.0, 0.15) - (0.10 if U and speechy else 0.0)))
        self._pools[key] = out
        return out

    # ------------------------------------------------------------------ rules
    def _sep(self, k: int, level: int) -> float:
        dur = float(self.src[k]["duration"])
        return max(1.5, min(15.0, dur * 0.02)) if level <= 0 else 0.3

    def _same_clip_clash(self, k: int, s: float, e: float, own, level: int) -> bool:
        sep = self._sep(k, level)
        for k2, s2, e2 in own:
            if k2 == k and s < e2 + sep and e > s2 - sep:
                return True
        return False

    def _text_clash(self, k: int, s: float, e: float, own, level: int) -> bool:
        txt = self.wtext(k, s, e)
        if len(_text_sig(txt)[0]) >= MIN_TEXT_TOKENS:
            for k2, s2, e2 in own:
                if text_similarity(txt, self.wtext(k2, s2, e2)) >= TEXT_DUP_AT:
                    return True
            if level < 2:
                for other in self.used_texts:
                    if text_similarity(txt, other) >= TEXT_DUP_AT:
                        return True
                for other in self.batch_texts:
                    if text_similarity(txt, other) >= TEXT_DUP_AT:
                        return True
            return False
        # no usable words: compare loudness patterns inside the same clip
        en = self.src[k].get("energy")
        if en:
            for k2, s2, e2 in own:
                en2 = self.src[k2].get("energy")
                if en2 and (e - s) >= 6 and (e2 - s2) >= 6:
                    n = int(min(e - s, e2 - s2))
                    r = _pearson(en[int(s):int(s) + n], en2[int(s2):int(s2) + n])
                    if r is not None and r >= PROFILE_DUP_AT:
                        return True
        return False

    def _fresh(self, k: int, s: float, e: float, level: int, own):
        """(ok, penalty). level 0 = brand-new footage, 1 = may reuse footage that was only previewed,
        2 = (only with allow_reuse) may reuse footage other clips used. Inside one clip repeats are never allowed."""
        if self._same_clip_clash(k, s, e, own, level):
            return False, 0.0
        cov = _covered(s, e, self.used[k]) + _covered(s, e, self.batch[k])
        if level < 2 and cov > EPS_S:
            return False, 0.0
        if level == 0 and _covered(s, e, self.offered[k]) > EPS_S:
            return False, 0.0
        if self._text_clash(k, s, e, own, level):
            return False, 0.0
        pen = 0.0
        if level >= 2:
            pen = 2.0 * min(1.0, cov / max(0.5, e - s))
        return True, pen

    def _coherence(self, k: int, s: float, e: float, own) -> float:
        if not own:
            return 0.0
        ca = _text_sig(self.wtext(k, s, e))[2]
        if len(ca) < 4:
            return 0.0
        best = 0.0
        for k2, s2, e2 in own:
            cb = _text_sig(self.wtext(k2, s2, e2))[2]
            if len(cb) >= 4:
                best = max(best, len(ca & cb) / max(1, len(ca | cb)))
        return 0.25 * min(1.0, best / 0.15)

    def _packing_bonus(self, k: int, s: float, e: float) -> float:
        """When footage is tight, prefer windows that sit flush against used/claimed footage or the video's edges,
        so the unused remainder stays in one big piece instead of many unusable crumbs."""
        if self._scarcity <= 0.0:
            return 0.0
        src = self.src[k]
        lo, dur = float(src.get("min_start") or 0.0), float(src["duration"])
        flush = abs(s - lo) <= 1.2 or abs(e - dur) <= 1.2
        if not flush:
            for x, y in _merge_ivs(list(self.used[k]) + list(self.batch[k])):
                if abs(s - y) <= 1.2 or abs(e - x) <= 1.2:
                    flush = True
                    break
        return 0.6 * self._scarcity if flush else 0.0

    def _weighted(self, cands):
        lo = min(c[3] for c in cands)
        weights = [((c[3] - lo) + 0.08) ** 2 for c in cands]
        return self.rng.choices(cands, weights=weights, k=1)[0]

    def _pick(self, d: float, prefs: list[int], own, max_level: int | None = None, take: int = 12):
        """Best fresh window of about d seconds. Returns (k, s, e, score, level) or None."""
        top = (2 if self.allow_reuse else 1) if max_level is None else max_level
        for level in range(0, top + 1):
            for k in prefs:
                cands = []
                for s, e, sc in sorted(self.pool(k, d, level), key=lambda c: -c[2]):
                    ok, pen = self._fresh(k, s, e, level, own)
                    if not ok:
                        continue
                    cands.append((k, s, e, sc - pen + self._coherence(k, s, e, own) + self._packing_bonus(k, s, e)))
                    if len(cands) >= (take if self._scarcity <= 0.0 else take * 8):
                        break
                if cands:
                    cands.sort(key=lambda c: -c[3])
                    c = self._weighted(cands[:take])
                    return c[0], c[1], c[2], c[3], level
        return None

    # ------------------------------------------------------------------ planning
    @staticmethod
    def _part_durations(target: float, n: int) -> list[float]:
        base_w = [1.3, 0.85, 0.95, 1.1]
        raw_w = [base_w[i % 4] for i in range(n)] if n > 1 else [1.0]
        tot = sum(raw_w)
        durs = [round((w / tot) * target, 1) for w in raw_w]
        durs[-1] = round(target - sum(durs[:-1]), 1)
        if min(durs) < 0.8:
            durs = [round(target / n, 1)] * n
            durs[-1] = round(target - sum(durs[:-1]), 1)
        return durs

    def _fit_clip(self, ci: int, picks: dict, target: float, tol: float) -> None:
        """Swap moments for same-quality alternatives until the stitched length lands on the target."""
        def total() -> float:
            return sum(p[2] - p[1] for p in picks.values())

        for _ in range(5):
            diff = target - total()
            if abs(diff) <= tol:
                return
            own_all = {t: (p[0], p[1], p[2]) for t, p in picks.items()}
            best = None
            for tag, p in sorted(picks.items(), key=lambda kv: kv[1][3]):
                k0, s0, e0, sc0, lvl0 = p
                want = (e0 - s0) + diff
                if want < 2.5:
                    continue
                self._unclaim((ci, tag))          # free this moment while we look for a replacement
                own = [v for t, v in own_all.items() if t != tag]
                try:
                    for k in [k0] + [x for x in range(self.n) if x != k0]:
                        cand = sorted(self.pool(k, want, min(lvl0, 1)), key=lambda c: -c[2])[:40]
                        for s, e, sc in cand:
                            new_err = abs(target - (total() - (e0 - s0) + (e - s)))
                            if new_err >= abs(diff) - 0.2:
                                continue
                            ok, pen = self._fresh(k, s, e, lvl0, own)
                            if not ok:
                                continue
                            rank = (round(new_err, 1), -(sc - pen))
                            if best is None or rank < best[0]:
                                best = (rank, tag, (k, s, e, sc - pen, lvl0))
                finally:
                    self._claim((ci, tag), k0, s0, e0, self.wtext(k0, s0, e0))
            if best is None:
                return
            _, tag, newp = best
            self._unclaim((ci, tag))
            picks[tag] = newp
            self._claim((ci, tag), newp[0], newp[1], newp[2], self.wtext(newp[0], newp[1], newp[2]))

    def plan(self, target_s: float, count: int, moments_per_clip: int, order_mode: str) -> tuple[list[dict], dict]:
        """Plan `count` clips that share no footage. Returns (clips, report)."""
        rng = self.rng
        self._pools.clear()
        self._claims = {}
        self._rebuild_batch()
        usable = self.usable_seconds()
        fresh_before = self.fresh_seconds()
        target = round(max(1.0, min(float(target_s), usable)), 1)
        self._scarcity = min(1.0, (count * target) / max(1.0, fresh_before)) if (count * target) / max(1.0, fresh_before) >= 0.35 else 0.0
        n = _choose_part_count(target, moments_per_clip, self.n)
        durs = self._part_durations(target, n)
        tol = max(1.0, 0.06 * target) if any(self.units) else 0.4
        slot_order = sorted(range(n), key=lambda i: -durs[i])
        src_order = list(range(self.n))
        picks: list[dict] = [{} for _ in range(count)]
        assign = []
        for ci in range(count):
            rng.shuffle(src_order)
            assign.append([src_order[(ci + i) % self.n] for i in range(n)])
        for slot in slot_order:                       # slot by slot across clips so no clip hogs the best moments
            for ci in range(count):
                own = [(p[0], p[1], p[2]) for p in picks[ci].values()]
                prefs = [assign[ci][slot]] + [x for x in range(self.n) if x != assign[ci][slot]]
                got = self._pick(durs[slot], prefs, own)
                if got is None:
                    continue
                picks[ci][slot] = got
                self._claim((ci, slot), got[0], got[1], got[2], self.wtext(got[0], got[1], got[2]))
        clips = []
        for ci in range(count):
            if not picks[ci]:
                continue
            self._fit_clip(ci, picks[ci], target, tol)
            own = [(p[0], p[1], p[2]) for p in picks[ci].values()]
            tot = sum(p[2] - p[1] for p in picks[ci].values())
            missing = round(target - tot, 1)
            if missing > max(tol, 2.0):                # fill the gap with one more fresh moment
                got = self._pick(missing, list(range(self.n)), own)
                if got is not None:
                    tag = f"x{ci}"
                    picks[ci][tag] = got
                    self._claim((ci, tag), got[0], got[1], got[2], self.wtext(got[0], got[1], got[2]))
                    self._fit_clip(ci, picks[ci], target, tol)
            tot = sum(p[2] - p[1] for p in picks[ci].values())
            if tot > target + tol and len(picks[ci]) > 1:          # too long: drop the weakest moment if it still fits
                weakest = min(picks[ci].items(), key=lambda kv: kv[1][3])
                if tot - (weakest[1][2] - weakest[1][1]) >= target - tol:
                    picks[ci].pop(weakest[0])
                    self._unclaim((ci, weakest[0]))
                    tot = sum(p[2] - p[1] for p in picks[ci].values())
            moments = []
            for p in picks[ci].values():
                k, s, e, sc, lvl = p
                moments.append({
                    "k": k, "source": self.src[k]["path"], "source_name": self.src[k]["name"],
                    "start": round(s, 2), "end": round(e, 2), "text": self.wtext(k, s, e),
                    "score": round(float(self.scorers[k][0](s, e)), 3), "level": lvl,
                })
            moments = _order_moments(moments, order_mode, rng)
            for m in moments:
                m.pop("k", None)
            worst = max((m.pop("level") for m in moments), default=0)
            clips.append({
                "moments": moments, "worst": worst, "total": round(tot, 1),
                "shortfall": max(0.0, round(target - tot, 1)) if target - tot > tol else 0.0,
            })
        report = {
            "requested_clips": int(count), "made": len(clips), "target_s": target,
            "fresh_before_s": round(fresh_before, 1), "fresh_after_s": round(self.fresh_seconds_after_claims(), 1),
            "usable_s": round(usable, 1), "parts": n,
        }
        return clips, report

    def fresh_seconds_after_claims(self) -> float:
        tot = 0.0
        for k, s in enumerate(self.src):
            lo = float(s.get("min_start") or 0.0)
            dur = float(s["duration"])
            span = max(0.0, dur - lo)
            both = _merge_ivs(list(self.used[k]) + list(self.batch[k]))
            tot += max(0.0, span - _covered(lo, dur, both))
        return tot

    # ------------------------------------------------------------------ final gate
    def verify(self, moments: list[dict], target_s: float | None = None) -> dict:
        """Last check before rendering. Repairs overlaps / repeats with fresh footage, drops what cannot be fixed.
        Returns {moments, issues, replaced, dropped, shortfall_s, ok}."""
        issues: list[str] = []
        self._claims = {}
        self._rebuild_batch()
        moments = list(moments or [])
        result: list[dict | None] = [None] * len(moments)
        accepted: list[tuple[int, float, float]] = []
        bad: list[tuple[int, dict, str, float, int | None]] = []
        total = 0.0
        for pos, m in enumerate(moments):
            k = self.idx.get(m.get("source"))
            try:
                s, e = float(m["start"]), float(m["end"])
            except (KeyError, TypeError, ValueError):
                issues.append("A segment had no valid start/end and was removed.")
                continue
            if k is None:
                result[pos] = m                              # source not loaded here: cannot be verified
                total += max(0.0, e - s)
                continue
            dur = float(self.src[k]["duration"])
            s2, e2 = max(0.0, s), min(dur, e)
            if e2 - s2 < 0.5:
                bad.append((pos, m, "range is outside the video or shorter than 0.5s", max(1.0, e - s), k))
                continue
            txt = self.wtext(k, s2, e2)
            reason = None
            for k2, a2, b2 in accepted:
                if k2 == k and s2 < b2 - EPS_S and e2 > a2 + EPS_S:
                    reason = "overlaps another segment in the same clip"
                    break
                if text_similarity(txt, self.wtext(k2, a2, b2)) >= TEXT_DUP_AT:
                    reason = "repeats dialogue already in this clip"
                    break
                if not txt.strip():
                    en, en2 = self.src[k].get("energy"), self.src[k2].get("energy")
                    if en and en2 and (e2 - s2) >= 6 and (b2 - a2) >= 6:
                        n = int(min(e2 - s2, b2 - a2))
                        r = _pearson(en[int(s2):int(s2) + n], en2[int(a2):int(a2) + n])
                        if r is not None and r >= PROFILE_DUP_AT:
                            reason = "has the same audio pattern as another segment in this clip"
                            break
            if reason is None and not self.allow_reuse:
                if _covered(s2, e2, self.used[k]) > EPS_S:
                    reason = "was already used in another clip"
                elif any(text_similarity(txt, o) >= TEXT_DUP_AT for o in self.used_texts):
                    reason = "repeats dialogue from another clip"
            if reason:
                bad.append((pos, m, reason, e2 - s2, k))
                continue
            m2 = dict(m)
            m2["start"], m2["end"] = round(s2, 2), round(e2, 2)
            result[pos] = m2
            accepted.append((k, s2, e2))
            total += e2 - s2
            self._claim(("v", pos), k, s2, e2, txt)
        replaced = dropped = 0

        def _new_moment(got):
            kk, s, e, _sc, _lvl = got
            return {
                "source": self.src[kk]["path"], "source_name": self.src[kk]["name"], "start": round(s, 2),
                "end": round(e, 2), "text": self.wtext(kk, s, e),
                "score": round(float(self.scorers[kk][0](s, e)), 3),
            }

        top = 2 if self.allow_reuse else 1
        for pos, m, reason, dur, k in bad:
            label = f"{str(m.get('source_name') or 'segment')[:18]} {float(m.get('start', 0)):.1f}-{float(m.get('end', 0)):.1f}s"
            prefs = ([k] if k is not None else []) + [x for x in range(self.n) if x != k]
            got = self._pick(dur, prefs, list(accepted), max_level=top) if prefs else None
            if got is None:
                dropped += 1
                issues.append(f"Removed {label}: it {reason} and no fresh footage was left to replace it.")
                continue
            nm = _new_moment(got)
            result[pos] = nm
            accepted.append((got[0], got[1], got[2]))
            total += got[2] - got[1]
            self._claim(("v", pos), got[0], got[1], got[2], nm["text"])
            replaced += 1
            issues.append(f"Replaced {label}: it {reason}. New spot: {nm['source_name'][:18]} {got[1]:.1f}-{got[2]:.1f}s.")
        extra: list[dict] = []
        shortfall = 0.0
        if target_s:
            tol = max(1.0, 0.06 * float(target_s))
            missing = round(float(target_s) - total, 1)
            if missing > max(tol, 2.0) and (dropped or replaced):
                got = self._pick(missing, list(range(self.n)), list(accepted), max_level=top)
                if got is not None:
                    nm = _new_moment(got)
                    extra.append(nm)
                    total += got[2] - got[1]
                    issues.append(f"Added a fresh {got[2] - got[1]:.1f}s moment to make up for removed footage.")
            shortfall = max(0.0, round(float(target_s) - total, 1))
            if shortfall <= tol:
                shortfall = 0.0
        out = [m for m in result if m is not None] + extra
        return {"moments": out, "issues": issues, "replaced": replaced, "dropped": dropped,
                "shortfall_s": shortfall, "ok": bool(out)}


def build_mixed_candidates(
    brief: str,
    sources: list[dict],
    target_seconds: float,
    clip_count: int,
    target_platform: str,
    avoid: dict[str, list[list[float]]],
    seen_signatures: list[str] | None = None,
    allow_overlap: bool = False,
    analysis: dict | None = None,
    custom_hook: str = "",
    force_custom_hook: bool = False,
    title_offset: int = 0,
    moments_per_clip: int = 0,
    order_mode: str = "",
    used: dict | None = None,
    used_texts=(),
    smart_cuts: bool = True,
) -> tuple[list[dict], list[str], dict]:
    """Plan clips that share no footage. `avoid` = used + previewed spots, `used` = spots other clips really used.
    Returns (candidates, recipe signatures, report). Fewer candidates than asked means the fresh footage ran out."""
    count = max(1, min(6, int(clip_count or 2)))
    an = analysis if isinstance(analysis, dict) else {}
    term_src = " ".join(
        [str(brief or "")]
        + [str(x) for f in ("must_include", "required_scenes_or_moments", "deliverables") for x in (an.get(f) or [])]
    )
    key_terms = _extract_key_terms(term_src, limit=14)
    must_terms = _extract_key_terms(" ".join(str(x) for f in ("must_include", "required_scenes_or_moments")
                                             for x in (an.get(f) or [])), limit=8)
    seen = list(seen_signatures or [])
    has_signal = any(s.get("energy") or s.get("motion") or s.get("transcript") for s in sources)
    used_map = used if used is not None else avoid
    offered_map = {p: [iv for iv in (avoid or {}).get(p, [])] for p in (avoid or {})}
    eng = FootageEngine(
        sources, key_terms, must_terms, random.Random(uuid.uuid4().int),
        used=used_map, offered=offered_map, used_texts=used_texts,
        allow_reuse=allow_overlap, smart_cuts=smart_cuts,
    )

    def _quality(cl: list[dict]) -> float:
        return (sum(m["score"] for c in cl for m in c["moments"])
                - 3.0 * sum(c["shortfall"] for c in cl) + 5.0 * len(cl))

    # Not enough unused footage for every clip at full length? Make fewer FULL clips instead of many stubs.
    chosen = None
    for n_try in range(count, 0, -1):
        for _attempt in range(6):                         # greedy packing is random: try several packings before giving up a clip
            eng.rng = random.Random(uuid.uuid4().int)
            clips, report = eng.plan(target_seconds, n_try, moments_per_clip, order_mode)
            worst_ratio = max((c["shortfall"] / max(1.0, report["target_s"]) for c in clips), default=1.0)
            if clips and len(clips) == n_try and (worst_ratio <= 0.35 or n_try == 1):
                chosen = (n_try, clips, report)
                break
        if chosen:
            break
    if chosen is None:
        return [], list(seen_signatures or []), {
            "requested_clips": count, "made": 0, "target_s": float(target_seconds), "fresh_before_s": 0.0,
            "fresh_after_s": 0.0, "usable_s": eng.usable_seconds(), "parts": 0, "reduced_to": 0,
        }
    n_final, clips, report = chosen
    best = (_quality(clips), clips, report)
    for _ in range(2):                                    # two more independent plans for the same clip count; keep the best
        eng.rng = random.Random(uuid.uuid4().int)
        c2, r2 = eng.plan(target_seconds, n_final, moments_per_clip, order_mode)
        if len(c2) == len(clips) and _quality(c2) > best[0]:
            best = (_quality(c2), c2, r2)
    _, clips, report = best
    report["requested_clips"] = count
    report["reduced_to"] = n_final if n_final < count else 0
    results: list[dict] = []
    for idx, c in enumerate(clips):
        moments = c["moments"]
        for m in moments:
            m["text"] = normalize_english_subtitle_text(m.get("text") or "")
        sig = _moments_signature(moments)
        seen.append(sig)
        pick_num = int(title_offset) + idx + 1
        stitched_dur = round(sum(max(0.1, m["end"] - m["start"]) for m in moments), 1)
        names: list[str] = []
        for m in moments:
            if m["source_name"] not in names:
                names.append(m["source_name"])
        all_spoken = " ".join(m["text"] for m in moments if m.get("text")).strip()
        span_summary = ", ".join(f"{m['source_name'][:10]} {m['start']:.1f}-{m['end']:.1f}s" for m in moments)
        good_hook = pick_good_hook(
            all_spoken, brief=brief, analysis=analysis, clip_index=pick_num - 1,
            custom_hook=custom_hook, force_custom=force_custom_hook,
        )
        avg_score = sum(m.get("score", 0.0) for m in moments) / max(1, len(moments))
        if not has_signal:
            conf = "guessed (no audio/motion/speech signal)"
        elif avg_score >= 0.5:
            conf = "high"
        elif avg_score >= 0.2:
            conf = "medium"
        else:
            conf = "low"
        notes: list[str] = []
        if c["worst"] == 1:
            notes.append("Fresh footage was limited, so part of this clip uses spots that were only previewed (never rendered).")
        if c["worst"] >= 2:
            notes.append("Reuse is switched on: part of this clip reuses footage another clip already used.")
        if c["shortfall"] > 0:
            notes.append(f"Only {stitched_dur:.1f}s of unused footage was left, so this clip is {c['shortfall']:.1f}s shorter than asked.")
        results.append({
            "cid": uuid.uuid4().hex[:8],
            "title": f"Mix Stitch #{pick_num} ({len(moments)} moment{'s' if len(moments) != 1 else ''} · {len(names)} video{'s' if len(names) != 1 else ''})",
            "source_video_name": " + ".join(names),
            "sources_used": names,
            "moments": moments,
            "start": moments[0]["start"] if moments else 0.0,
            "end": moments[-1]["end"] if moments else stitched_dur,
            "stitched_duration": stitched_dur,
            "mode": "Auto Peak Stitch",
            "target_platform": target_platform,
            "reason": all_spoken[:160] if all_spoken else f"Stitched spots: {span_summary} ({stitched_dur:.1f}s total).",
            "campaign_match": f"Stitched {len(moments)} moments from {len(names)} video(s) ({stitched_dur:.1f}s)",
            "hook": str(good_hook)[:44],
            "risk": "",
            "confidence": conf,
            "relaxed": c["worst"] > 0,
            "requested_moments": int(moments_per_clip or 0),
            "moments_capped": bool(moments_per_clip and len(moments) < int(moments_per_clip)),
            "peak_score": round(avg_score, 3),
            "signature": sig,
            "overlap_with_others": 0.0,
            "unique_footage": c["worst"] < 2,
            "shortfall_s": c["shortfall"],
            "unique_notes": notes,
            "cuts": "sentence-aware" if (smart_cuts and any(s.get("transcript") for s in sources)) else "timed",
        })
    return results, seen, report


def refresh_candidate_fields(c: dict) -> None:
    """Recompute everything derived from a candidate's moments after the moments were repaired."""
    moments = c.get("moments") or []
    names: list[str] = []
    for m in moments:
        if m.get("source_name") and m["source_name"] not in names:
            names.append(m["source_name"])
    dur = round(sum(max(0.1, float(m["end"]) - float(m["start"])) for m in moments), 1)
    c["stitched_duration"] = dur
    c["sources_used"] = names
    c["source_video_name"] = " + ".join(names)
    if moments:
        c["start"], c["end"] = float(moments[0]["start"]), float(moments[-1]["end"])
        c["signature"] = _moments_signature(moments)
        c["peak_score"] = round(sum(m.get("score", 0.0) for m in moments) / len(moments), 3)
        c["campaign_match"] = f"Stitched {len(moments)} moments from {len(names)} video(s) ({dur:.1f}s)"
        head = str(c.get("title") or "").split(" (")[0] or "Mix Stitch"
        c["title"] = f"{head} ({len(moments)} moment{'s' if len(moments) != 1 else ''} · {len(names)} video{'s' if len(names) != 1 else ''})"


# ----------------------------- CAMPAIGN & CLIP INTELLIGENCE -------------
def heuristic_campaign_analysis(brief: str, project_name: str) -> dict:
    low = brief.lower()
    platforms = []
    for p_label, keys in [
        ("YouTube", ["youtube", "yt", "shorts"]),
        ("Instagram", ["instagram", "ig", "reels"]),
        ("Facebook", ["facebook", "fb"]),
    ]:
        if any(k in low for k in keys):
            platforms.append(p_label)
    if not platforms:
        platforms = ["YouTube", "Instagram", "Facebook"]

    wants_onscreen_captions = any(
        k in low for k in ["caption reading", "on-screen caption", "on screen caption", "subtitles", "captions", "text on screen", "writing on screen"]
    )
    wants_8s_hook = any(
        k in low for k in ["8s hook", "8-second hook", "8 sec hook", "eight second hook", "8 seconds hook", "first 8s", "first 8 seconds"]
    )
    wants_video_hook = wants_8s_hook or any(
        k in low for k in ["hook", "opening hook", "visual hook", "hook through video"]
    )
    wants_logo_watermark = any(k in low for k in ["watermark", "logo", "brand mark"])
    wants_standard_watermark = wants_logo_watermark and (
        "standard" in low or ("not everywhere" in low and "everywhere watermark" not in low)
    )

    hashtags = sorted(set(re.findall(r"#[A-Za-z0-9_]+", brief)))[:10]
    lines = [ln.strip(" -•*\t") for ln in brief.splitlines() if ln.strip()]
    must_include = [ln for ln in lines if any(w in ln.lower() for w in ["include", "must", "mention", "call to action", "cta", "show", "hook", "caption", "logo", "watermark"])][:6]
    prohibited = [ln for ln in lines if any(w in ln.lower() for w in ["avoid", "don't", "do not", "never", "prohibited", "no "])][:6]
    caption_reqs = [ln for ln in lines if any(w in ln.lower() for w in ["caption", "hashtag", "tag", "description", "link", "mention"])][:6]

    return {
        "campaign_name": project_name.strip() or "Campaign Brief",
        "plain_english_summary": (
            f"Campaign across {', '.join(platforms)} ({len(lines)} brief line(s)). "
            f"Section 3 mixes moments from all loaded videos → Section 4 gives instant download, SRT/logo controls & multi-style captions → Section 5 burn-in English subtitles & Stage 6 voiceover."
        ),
        "deliverables": ["Multi-video peak stitch clips with multi-style captions & instant download"],
        "platforms": platforms,
        "requires_onscreen_captions": wants_onscreen_captions,
        "requires_8s_hook": wants_8s_hook,
        "requires_video_hook": wants_video_hook,
        "requires_logo_watermark": wants_logo_watermark,
        "prefers_standard_watermark": wants_standard_watermark,
        "clip_length_seconds": {"min": 8 if wants_8s_hook else 15, "max": 60},
        "required_scenes_or_moments": must_include[:4],
        "must_include": must_include,
        "prohibited_content": prohibited,
        "branding_requirements": ["Standard corner logo watermark (not tiled/everywhere)" if wants_standard_watermark else "Include brand logo/handle if specified in campaign brief"],
        "caption_requirements": caption_reqs,
        "hashtags": hashtags,
        "links_and_submission_steps": [],
        "assets_to_request": [],
        "unclear_or_conflicting_points": [] if len(brief.strip()) >= 30 else ["Brief is short—add more details on hooks, captions, or rules for sharper campaign alignment."],
        "pre_publish_checklist": [
            "Download extracted clips in Section 4 or generate style-specific captions",
            "Use Section 5 to burn English subtitles or Stage 6 to add voiceover",
            "Check YouTube, Instagram, and Facebook captions/tags",
        ],
    }


def ai_campaign_analysis(brief: str, project_name: str = "") -> dict:
    client = get_openai_client()
    base_heur = heuristic_campaign_analysis(brief, project_name)
    if not client:
        return base_heur
    prompt = """You are a careful campaign operations analyst. Read the complete campaign brief.
Return ONLY valid JSON with this schema:
{
 "campaign_name": string, "plain_english_summary": string,
 "requires_onscreen_captions": boolean, "requires_8s_hook": boolean, "requires_video_hook": boolean,
 "requires_logo_watermark": boolean, "prefers_standard_watermark": boolean,
 "deliverables": [string], "platforms": [string],
 "clip_length_seconds": {"min": number|null, "max": number|null},
 "required_scenes_or_moments": [string], "must_include": [string],
 "prohibited_content": [string], "branding_requirements": [string],
 "caption_requirements": [string], "hashtags": [string],
 "links_and_submission_steps": [string], "assets_to_request": [string],
 "unclear_or_conflicting_points": [string], "pre_publish_checklist": [string]
}
Do not invent requirements. If absent, use empty arrays/false/null. Distinguish explicit rules from recommendations.
"""
    response = client.chat.completions.create(
        model="gpt-4o-mini", temperature=0.1,
        response_format={"type": "json_object"},
        messages=[
            {"role": "system", "content": prompt},
            {"role": "user", "content": brief[:45000]},
        ],
    )
    parsed = parse_json_response(response.choices[0].message.content or "{}")
    parsed.setdefault("requires_onscreen_captions", base_heur["requires_onscreen_captions"])
    parsed.setdefault("requires_8s_hook", base_heur["requires_8s_hook"])
    parsed.setdefault("requires_video_hook", base_heur["requires_video_hook"])
    parsed.setdefault("requires_logo_watermark", base_heur["requires_logo_watermark"])
    parsed.setdefault("prefers_standard_watermark", base_heur["prefers_standard_watermark"])
    parsed.setdefault("caption_requirements", base_heur["caption_requirements"])
    parsed.setdefault("hashtags", base_heur["hashtags"])
    return parsed


def evaluate_video_against_campaign(analysis: dict, video_info: dict, transcript: dict | None, total_videos: int = 1) -> dict:
    strengths = []
    gaps = []
    warnings = list(analysis.get("prohibited_content", []) or [])

    dur = float(video_info.get("duration", 0) or 0)
    w = int(video_info.get("width", 0) or 0)
    h = int(video_info.get("height", 0) or 0)
    if total_videos > 1:
        strengths.append(f"{total_videos}/{MAX_SOURCE_VIDEOS} source videos loaded — clips will mix moments from all of them.")
    if dur > 0:
        strengths.append(f"Active video duration is {dur:.1f}s ({fmt_time(dur)}) at {w}x{h} — clean 9:16 fit + multi-moment stitch ready.")
    if analysis.get("requires_logo_watermark"):
        wm_style = st.session_state.get("logo_watermark_mode", "Standard Corner (Subtle)")
        strengths.append(f"Logo watermark requirement detected → set to '{wm_style}' (standard corner, not everywhere).")
    if not video_info.get("has_audio", True):
        gaps.append("No audio stream detected in source video—peak spots will be picked from on-screen motion instead, and a silent track is synthesized.")
    if analysis.get("caption_requirements") or analysis.get("hashtags"):
        strengths.append("Campaign caption/tag requirements detected—Section 4 copy pack will incorporate them.")
    if analysis.get("requires_8s_hook"):
        strengths.append("8-second hook banner rule detected.")
    elif analysis.get("requires_video_hook"):
        strengths.append("Video hook banner framing ready.")

    must_items = analysis.get("must_include", []) or []
    req_scenes = analysis.get("required_scenes_or_moments", []) or []
    t_text = ((transcript or {}).get("text") or "").lower()

    if transcript and t_text.strip():
        strengths.append(f"Speech transcript captured ({len(t_text.split())} words) for Section 5 English burn-in subtitles & .SRT.")
        for req in (must_items + req_scenes)[:5]:
            key_words = [
                kw for kw in re.findall(r"[a-z]{4,}", req.lower())
                if kw not in {"with", "from", "that", "this", "your", "show", "must", "include", "hook", "caption"}
            ]
            if key_words and any(kw in t_text for kw in key_words[:4]):
                strengths.append(f"Transcript shows alignment with: {req}")
            else:
                gaps.append(f"Verify spoken/visual coverage for requirement: {req}")
    else:
        gaps.append("No speech transcript yet—Section 5 can still burn English subtitles from clip text/hooks or add OPENAI_API_KEY for Whisper speech sync.")

    return {
        "ready": True,
        "verdict": "Ready for Go-Ahead — Section 3 Mix & Stitch, Section 4 Download & Captions, Section 5 & Stage 6 Ready",
        "strengths": strengths,
        "gaps": gaps,
        "warnings": warnings,
    }


def extract_audio(video_path: str) -> Path:
    ws_dir = workspace_dir(st.session_state.get("workspace_key", "default"))
    audio_path = ws_dir / f"audio_{next(tempfile._get_candidate_names())}.mp3"
    p = run_cmd([
        "ffmpeg", "-y", "-i", video_path, "-vn", "-ac", "1", "-ar", "16000", "-b:a", "48k", str(audio_path),
    ], timeout=600)
    if p.returncode or not audio_path.exists() or audio_path.stat().st_size == 0:
        raise RuntimeError(p.stderr[-1800:] or "Audio extraction failed or source has no audio.")
    if audio_path.stat().st_size > 24 * 1024 * 1024:
        raise RuntimeError("Extracted audio exceeds the transcription API file limit.")
    return audio_path


def transcribe_video(video_path: str) -> dict:
    client = get_openai_client()
    if not client:
        raise RuntimeError("OPENAI_API_KEY not set.")
    audio_path = extract_audio(video_path)
    try:
        with audio_path.open("rb") as f:
            try:
                result = client.audio.transcriptions.create(
                    model="whisper-1", file=f, response_format="verbose_json",
                    timestamp_granularities=["word", "segment"],
                )
            except Exception as word_timing_error:
                f.seek(0)
                try:
                    result = client.audio.transcriptions.create(
                        model="whisper-1", file=f, response_format="verbose_json",
                        timestamp_granularities=["segment"],
                    )
                except Exception:
                    raise word_timing_error
        if isinstance(result, dict):
            return result
        if hasattr(result, "model_dump"):
            return result.model_dump()
        return {"text": getattr(result, "text", str(result)), "segments": []}
    finally:
        audio_path.unlink(missing_ok=True)


def ensure_transcripts() -> None:
    """Transcribe every loaded video that has audio and no transcript yet (needs OPENAI_API_KEY)."""
    try:
        client = get_openai_client()
    except Exception:
        client = None
    if not client:
        return
    sync_legacy_keys_to_active_video()
    slots = list(st.session_state.get("source_videos") or [])
    for i, sl in enumerate(slots):
        if sl.get("transcript") or not sl.get("path") or not Path(sl["path"]).exists():
            continue
        if not (sl.get("info") or {}).get("has_audio", True):
            continue
        try:
            with st.spinner(f"Transcribing {sl.get('name', 'video')}..."):
                sl["transcript"] = transcribe_video(sl["path"])
        except Exception as exc:
            st.warning(f"Transcription skipped for {sl.get('name', 'video')}: {exc}")
        slots[i] = sl
    st.session_state["source_videos"] = slots
    sync_active_video_to_legacy_keys()


def all_transcripts() -> dict:
    sync_legacy_keys_to_active_video()
    return {
        sl.get("path"): sl.get("transcript")
        for sl in (st.session_state.get("source_videos") or [])
        if sl.get("path") and sl.get("transcript")
    }


def make_contact_sheet(video_path: str, duration: float, max_frames: int = 6) -> Path:
    from PIL import Image, ImageDraw
    ws_dir = workspace_dir(st.session_state.get("workspace_key", "default"))
    safe_dur = max(0.5, float(duration or 1.0))
    count = max(1, min(max_frames, int(safe_dur // 20) + 1))
    interval = max(1.0, safe_dur / count)
    paths: list[tuple[float, Path]] = []
    try:
        for i in range(count):
            ts = min(max(0.0, safe_dur - 0.1), i * interval)
            frame = ws_dir / f"frame_{next(tempfile._get_candidate_names())}.jpg"
            p = run_cmd([
                "ffmpeg", "-y", "-ss", str(ts), "-i", video_path,
                "-frames:v", "1", "-vf", "scale=240:-1", "-q:v", "6", str(frame),
            ], timeout=60)
            if p.returncode == 0 and frame.exists():
                paths.append((ts, frame))
        if not paths:
            raise RuntimeError("Could not extract video preview frames.")
        tiles = []
        for ts, path in paths:
            with Image.open(path) as raw_im:
                im = raw_im.convert("RGB")
            draw = ImageDraw.Draw(im)
            draw.rectangle((0, 0, 95, 22), fill=(0, 0, 0))
            draw.text((6, 4), f"{ts:.1f}s", fill=(255, 255, 255))
            tiles.append(im)
        cols = 3
        rows = (len(tiles) + cols - 1) // cols
        w, h = 240, tiles[0].height
        sheet = Image.new("RGB", (cols * w, rows * (h + 24)), (18, 22, 32))
        draw = ImageDraw.Draw(sheet)
        for i, im in enumerate(tiles):
            x = (i % cols) * w
            y = (i // cols) * (h + 24)
            sheet.paste(im, (x, y))
            draw.text((x + 6, y + h + 4), f"Frame {i+1}", fill=(220, 225, 240))
        out = ws_dir / f"contact_{next(tempfile._get_candidate_names())}.jpg"
        sheet.save(out, quality=80)
        return out
    finally:
        for _, p in paths:
            p.unlink(missing_ok=True)
        gc.collect()


def build_campaign_caption_context(analysis: dict | None, brief: str) -> str:
    if not analysis:
        return brief.strip()[:2000]
    parts = []
    if analysis.get("plain_english_summary"):
        parts.append(f"Summary: {analysis['plain_english_summary']}")
    for key, label in [
        ("caption_requirements", "Caption/Description Requirements"),
        ("must_include", "Must Include"),
        ("hashtags", "Campaign Hashtags"),
        ("links_and_submission_steps", "Links / CTA / Submission"),
        ("prohibited_content", "Avoid / Prohibited"),
    ]:
        vals = analysis.get(key) or []
        if vals:
            parts.append(f"{label}: " + "; ".join(str(v) for v in vals[:8]))
    if brief.strip():
        parts.append(f"Raw Brief Notes: {brief.strip()[:1500]}")
    return "\n".join(parts)


def _build_grounded_fallback_copy(
    brief: str,
    analysis: dict | None,
    clip_info: dict | None,
    transcript_text: str,
    custom_instructions: str = "",
    clip_index: int = 0,
    caption_style: str = "Hook / Viral",
) -> dict:
    an = analysis if isinstance(analysis, dict) else {}
    c_info = clip_info if isinstance(clip_info, dict) else {}
    raw_tags = list(an.get("hashtags") or [])
    key_terms = _extract_key_terms(f"{transcript_text or ''} {brief or ''}", limit=4)

    tags: list[str] = []
    for t in raw_tags[:6]:
        t_clean = re.sub(r"[^A-Za-z0-9_#]", "", str(t or ""))
        if t_clean:
            tags.append(t_clean if t_clean.startswith("#") else f"#{t_clean}")
    for kw in key_terms:
        if len(tags) >= 5:
            break
        cand_tag = f"#{re.sub(r'[^A-Za-z0-9]', '', kw).capitalize()}"
        if len(cand_tag) > 2 and cand_tag.lower() not in {x.lower() for x in tags}:
            tags.append(cand_tag)
    if not tags:
        tags = ["#Shorts", "#Reels", f"#Clip{clip_index + 1}"]
    clean_tags = " ".join(tags[:6])

    clip_title = c_info.get("title") or f"Clip #{clip_index + 1}"
    clip_hook = c_info.get("hook") or pick_good_hook(
        transcript_text, brief=brief, analysis=an, clip_index=clip_index
    )
    moments = c_info.get("moments") or []
    if moments:
        window_label = " (" + " + ".join(f"{float(m['start']):.0f}s–{float(m['end']):.0f}s" for m in moments) + ")"
    else:
        s_val = c_info.get("start")
        e_val = c_info.get("end")
        window_label = f" ({float(s_val):.0f}s–{float(e_val):.0f}s)" if s_val is not None and e_val is not None else ""

    spoken_summary = re.sub(r"\s+", " ", str(transcript_text or "").strip())
    if len(spoken_summary) > 220:
        spoken_summary = spoken_summary[:217].rsplit(" ", 1)[0] + "..."

    must_items = [str(x).strip() for x in (an.get("must_include") or []) if str(x).strip()][:3]
    cap_reqs = [str(x).strip() for x in (an.get("caption_requirements") or []) if str(x).strip()][:3]
    camp_note = ""
    if must_items or cap_reqs:
        combined_reqs = must_items + [r for r in cap_reqs if r not in must_items]
        camp_note = "Brief check: " + "; ".join(combined_reqs[:3])

    req_note = str(custom_instructions or "").strip()
    context_line = (
        spoken_summary
        or str(an.get("plain_english_summary") or "").strip()[:180]
        or f"Highlights from {clip_title}{window_label}."
    )

    if caption_style == "Engaging / Story":
        lead = f"{clip_hook}{window_label} — {context_line}"
        cta = "Which moment stood out most here, and what would you add? Share in the comments."
    elif caption_style == "Short & Punchy":
        lead = f"{clip_hook}{window_label}"
        cta = ""
    elif caption_style == "Campaign / CTA":
        lead = f"{clip_hook}{window_label} — {context_line}"
        cta = camp_note or "Follow the campaign details and share this clip with someone who needs it."
    else:
        lead = f"{clip_hook}{window_label}: {context_line}"
        cta = "Watch through to the end and share if this caught your attention."

    yt_title = f"{clip_hook} | {clean_tags.split()[0] if clean_tags else '#Shorts'}"[:95]
    yt_body = "\n\n".join([p for p in [
        f"Clip: {clip_title}{window_label}",
        lead,
        cta,
        camp_note if caption_style != "Campaign / CTA" else "",
        req_note,
        clean_tags,
    ] if p]).strip()

    ig_body = "\n\n".join([p for p in [
        lead,
        cta,
        camp_note if caption_style != "Campaign / CTA" else "",
        req_note,
        clean_tags,
    ] if p]).strip()

    fb_body = "\n\n".join([p for p in [
        f"{clip_hook}{window_label}",
        context_line,
        cta,
        camp_note if caption_style != "Campaign / CTA" else "",
        req_note,
        clean_tags,
    ] if p]).strip()

    full_yt = f"{yt_title}\n\n{yt_body}".strip()
    return {
        "caption_style": caption_style,
        "youtube": full_yt,
        "instagram": ig_body,
        "facebook": fb_body,
        "caption": ig_body,
        "description": full_yt,
    }


def generate_multi_platform_copy(
    brief: str,
    analysis: dict | None,
    clip_info: dict | None,
    transcript_text: str,
    custom_instructions: str = "",
    clip_index: int = 0,
    caption_style: str = "Hook / Viral",
) -> dict:
    fallback = _build_grounded_fallback_copy(
        brief=brief,
        analysis=analysis,
        clip_info=clip_info,
        transcript_text=transcript_text,
        custom_instructions=custom_instructions,
        clip_index=clip_index,
        caption_style=caption_style,
    )
    try:
        client = get_openai_client()
    except Exception:
        return fallback
    if not client:
        return fallback

    camp_ctx = build_campaign_caption_context(analysis, brief)
    prompt = f"""You are writing tailored social copy for ONE specific video clip (Clip #{clip_index + 1}) in style "{caption_style}" for YouTube, Instagram, and Facebook.

Strict grounding rules:
- Base the copy ONLY on THIS CLIP'S details, THIS CLIP'S transcript/spoken moments, and the CAMPAIGN BRIEF & CAPTION REQUIREMENTS below.
- Do NOT invent facts, products, games, or topics that are not in the transcript or campaign brief.
- Match the requested caption style ("{caption_style}") and honor any campaign hashtags, must-include items, or caption rules.

CAPTION STYLE: {caption_style}
THIS CLIP DETAILS:
{json.dumps(clip_info or {}, ensure_ascii=False)}

THIS CLIP'S TRANSCRIPT / SPOKEN MOMENTS:
{(transcript_text or "").strip()[:1800] or "No transcript available; rely on clip details and campaign brief."}

CAMPAIGN BRIEF & CAPTION REQUIREMENTS:
{camp_ctx[:3500]}

EXTRA USER INSTRUCTIONS:
{(custom_instructions or "").strip() or "None"}

Return ONLY valid JSON:
{{
  "youtube": "YouTube title + description ready to paste",
  "instagram": "Instagram caption ready to paste",
  "facebook": "Facebook post/reel caption ready to paste"
}}
"""
    try:
        resp = client.chat.completions.create(
            model="gpt-4o-mini",
            temperature=0.45,
            response_format={"type": "json_object"},
            messages=[
                {
                    "role": "system",
                    "content": "You write accurate, grounded, platform-native social copy strictly aligned with provided clip transcripts and campaign briefs.",
                },
                {"role": "user", "content": prompt},
            ],
        )
        parsed = parse_json_response(resp.choices[0].message.content or "{}")
        yt = str(parsed.get("youtube", "")).strip()
        ig = str(parsed.get("instagram", "")).strip()
        fb = str(parsed.get("facebook", "")).strip()
        if not (yt or ig or fb):
            return fallback
        return {
            "caption_style": caption_style,
            "youtube": yt or fallback["youtube"],
            "instagram": ig or fallback["instagram"],
            "facebook": fb or fallback["facebook"],
            "caption": ig or yt or fallback["caption"],
            "description": yt or fb or fallback["description"],
        }
    except Exception:
        return fallback


def build_clips_manifest_text(clips: list[dict], project_name: str) -> str:
    lines = [f"Project: {project_name}", f"Generated: {time.strftime('%Y-%m-%d %H:%M:%S')}", "=" * 50]
    for i, cl in enumerate(clips, start=1):
        lines.append(f"\n--- Clip {i}: {cl.get('name', 'Clip')} ---")
        if cl.get("youtube"):
            lines.append(f"[YouTube]\n{cl['youtube']}")
        if cl.get("instagram"):
            lines.append(f"[Instagram]\n{cl['instagram']}")
        if cl.get("facebook"):
            lines.append(f"[Facebook]\n{cl['facebook']}")
        if cl.get("x"):
            lines.append(f"[X]\n{cl['x']}")
    return "\n".join(lines)


# ----------------------------- SUBTITLE & FRAME PIPELINE --------------
def normalize_english_subtitle_text(text: str, ascii_only: bool = False) -> str:
    if ascii_only:
        cleaned = str(text or "").replace("\u2014", " - ").replace("\u2013", " - ")
        cleaned = cleaned.replace("\u2018", "'").replace("\u2019", "'").replace("\u201c", '"').replace("\u201d", '"')
        import unicodedata as _ud
        cleaned = _ud.normalize("NFKD", cleaned)
        cleaned = "".join(ch for ch in cleaned if not _ud.combining(ch))
        cleaned = cleaned.replace("\u00bf", "").replace("\u00a1", "")
        cleaned = re.sub(r"[^\x20-\x7E]", " ", cleaned)
    else:
        # keep accented Latin letters and Spanish/other punctuation (needed for non-English campaign rules)
        cleaned = re.sub(r"[^\x20-\x7E\u00A1\u00BF\u00C0-\u024F\u2014\u2013\u2018\u2019\u201c\u201d]", " ", str(text or ""))
        cleaned = cleaned.replace("\u2014", " — ").replace("\u2013", " - ")
    return re.sub(r"\s+", " ", cleaned).strip()


def wrap_text_lines(text: str, max_chars: int = 26, max_lines: int = 2, ascii_only: bool = False) -> list[str]:
    words = normalize_english_subtitle_text(text, ascii_only=ascii_only).split()
    if not words:
        return []
    lines: list[str] = []
    cur = ""
    for w in words:
        piece = w[:max_chars] if len(w) > max_chars else w
        candidate = f"{cur} {piece}".strip() if cur else piece
        if len(candidate) <= max_chars:
            cur = candidate
        else:
            if cur:
                lines.append(cur)
                if len(lines) >= max_lines:
                    return lines[:max_lines]
            cur = piece
    if cur and len(lines) < max_lines:
        lines.append(cur)
    return lines[:max_lines]


def wrap_caption_lines(text: str, max_chars: int = 26, max_lines: int = 2) -> str:
    return "\n".join(wrap_text_lines(text, max_chars=max_chars, max_lines=max_lines))


def parse_srt_file(srt_path: str | Path) -> list[tuple[float, float, str]]:
    path = Path(srt_path)
    raw = path.read_text(encoding="utf-8-sig", errors="replace")
    raw = raw.replace("\r\n", "\n").replace("\r", "\n")
    blocks = re.split(r"\n\s*\n", raw.strip())
    cues: list[tuple[float, float, str]] = []
    time_re = re.compile(r"(?P<a>\d{1,2}:\d{2}:\d{2}[,.]\d{3})\s*-->\s*(?P<b>\d{1,2}:\d{2}:\d{2}[,.]\d{3})")

    def to_seconds(value: str) -> float:
        hh, mm, tail = value.replace(",", ".").split(":")
        ss, ms = tail.split(".")
        return int(hh) * 3600 + int(mm) * 60 + int(ss) + int(ms) / 1000

    for block in blocks:
        lines = [ln.strip("\ufeff") for ln in block.split("\n") if ln.strip()]
        if not lines:
            continue
        time_idx = next((i for i, ln in enumerate(lines) if time_re.search(ln)), None)
        if time_idx is None:
            continue
        match = time_re.search(lines[time_idx])
        try:
            a, b = to_seconds(match.group("a")), to_seconds(match.group("b"))
        except Exception:
            continue
        text = normalize_english_subtitle_text(" ".join(lines[time_idx + 1:]))
        if text and b > a:
            cues.append((a, b, text))
    cues.sort(key=lambda x: (x[0], x[1]))
    if not cues:
        raise ValueError("No valid subtitle cues were found. Please upload a standard .srt file.")
    return cues


def srt_cues_for_clip(full_cues: list, start: float, end: float, max_chars: int = 28) -> list[tuple[float, float, str]]:
    out = []
    for cue in full_cues or []:
        a, b, text = float(cue[0]), float(cue[1]), str(cue[2])
        if b <= start or a >= end:
            continue
        rel_a = max(0.0, a - start)
        rel_b = min(end, b) - start
        if rel_b > rel_a + 0.04:
            out.append((round(rel_a, 3), round(rel_b, 3), wrap_caption_lines(text, max_chars=max_chars, max_lines=2)))
    return out


def srt_cues_for_stitched_clip(
    full_cues: list,
    moments: list[dict],
    max_chars: int = 28,
    active_path: str | None = None,
) -> list[tuple[float, float, str]]:
    """Uploaded SRT only belongs to the active video; moments from other videos advance the timeline but get no SRT cues."""
    out: list[tuple[float, float, str]] = []
    timeline_offset = 0.0
    for moment in moments:
        source_a = float(moment.get("start", 0.0))
        source_b = float(moment.get("end", source_a))
        if source_b <= source_a:
            continue
        m_src = moment.get("source")
        applies = (not m_src) or (not active_path) or (str(m_src) == str(active_path))
        if applies:
            for cue in full_cues or []:
                a, b, text = float(cue[0]), float(cue[1]), str(cue[2])
                if b <= source_a or a >= source_b:
                    continue
                rel_a = timeline_offset + max(0.0, a - source_a)
                rel_b = timeline_offset + min(source_b, b) - source_a
                if rel_b > rel_a + 0.04:
                    out.append((round(rel_a, 3), round(rel_b, 3), wrap_caption_lines(text, max_chars=max_chars, max_lines=2)))
        timeline_offset += source_b - source_a
    out.sort(key=lambda x: x[0])
    return out


def build_caption_cues(
    transcript: dict | None,
    start: float,
    end: float,
    fallback_text: str = "",
    max_chars: int = 26,
) -> list[tuple]:
    clip_dur = max(0.5, round(end - start, 2))
    cues: list[tuple] = []
    tr = transcript if isinstance(transcript, dict) else {}

    raw_words = tr.get("words") or []
    timed_words = []
    for word_obj in raw_words:
        if not isinstance(word_obj, dict):
            continue
        try:
            a = float(word_obj.get("start", 0.0) or 0.0)
            b = float(word_obj.get("end", 0.0) or 0.0)
            word = normalize_english_subtitle_text(str(word_obj.get("word", word_obj.get("text", ""))))
        except (AttributeError, TypeError, ValueError):
            continue
        if word and b > start and a < end and b > a:
            timed_words.append({
                "start": max(0.0, a - start),
                "end": min(clip_dur, b - start),
                "word": word,
            })

    if timed_words:
        for idx in range(0, len(timed_words), 4):
            group = timed_words[idx:idx + 4]
            if not group:
                continue
            cue_start = max(0.0, float(group[0]["start"]))
            cue_end = min(clip_dur, float(group[-1]["end"]))
            if cue_end <= cue_start + 0.08:
                continue
            words = [str(w["word"]) for w in group]
            text = wrap_caption_lines(" ".join(words), max_chars=max_chars, max_lines=2)
            durations = []
            for j, item in enumerate(group):
                if j + 1 < len(group):
                    duration = max(0.04, float(group[j + 1]["start"]) - float(item["start"]))
                else:
                    duration = max(0.04, float(item["end"]) - float(item["start"]))
                durations.append(duration)
            total = sum(durations) or (cue_end - cue_start)
            event_len = cue_end - cue_start
            durations = [max(0.03, d * event_len / total) for d in durations]
            if text:
                cues.append((round(cue_start, 2), round(cue_end, 2), text, durations))

    if cues:
        return cues[:80]

    raw_segs = tr.get("segments") or []
    overlapping = []
    for sg in raw_segs:
        if not isinstance(sg, dict):
            continue
        a = float(sg.get("start", 0.0) or 0.0)
        b = float(sg.get("end", 0.0) or 0.0)
        txt = normalize_english_subtitle_text(str(sg.get("text", "")))
        if not txt or b <= start or a >= end:
            continue
        rel_a = round(max(0.0, a - start), 2)
        rel_b = round(min(clip_dur, b - start), 2)
        if rel_b > rel_a + 0.15:
            overlapping.append((rel_a, rel_b, txt))

    for rel_a, rel_b, txt in overlapping:
        clauses = [p.strip() for p in re.split(r"(?<=[.!?])\s+|,\s+|\s+-\s+|\s+—\s+", txt) if p.strip()]
        chunks: list[str] = []
        for cl in clauses:
            words = cl.split()
            if len(words) <= 5:
                chunks.append(cl)
            else:
                for i in range(0, len(words), 5):
                    chunks.append(" ".join(words[i:i + 5]))

        total_words = sum(max(1, len(c.split())) for c in chunks) or 1
        span = rel_b - rel_a
        cursor = rel_a
        for ch in chunks:
            w_share = max(1, len(ch.split())) / total_words
            ch_dur = max(0.35, span * w_share)
            ch_end = round(min(rel_b, cursor + ch_dur), 2)
            wrapped = wrap_caption_lines(ch, max_chars=max_chars, max_lines=2)
            if wrapped and ch_end > cursor + 0.12:
                cues.append((round(cursor, 2), ch_end, wrapped))
            cursor = ch_end

    if not cues:
        clean_speech = normalize_english_subtitle_text(fallback_text)
        if clean_speech:
            words = clean_speech.split()
            phrases = [" ".join(words[i:i + 5]) for i in range(0, len(words), 5)]
            n_p = max(1, len(phrases))
            step = clip_dur / n_p
            for i, ph in enumerate(phrases):
                b_start = round(i * step, 2)
                b_end = round(min(clip_dur, (i + 1) * step), 2)
                wrapped = wrap_caption_lines(ph, max_chars=max_chars, max_lines=2)
                if wrapped and b_end > b_start + 0.12:
                    cues.append((b_start, b_end, wrapped))

    return cues[:80]


def build_stitched_caption_cues(
    transcript: dict | None,
    moments: list[dict],
    max_chars: int = 26,
    fallback_text: str = "",
    clip_duration: float = 15.0,
    transcripts: dict | None = None,
) -> list[tuple]:
    stitched_cues: list[tuple] = []
    timeline_offset = 0.0
    for m in moments:
        m_start = float(m.get("start", 0.0) or 0.0)
        m_end = float(m.get("end", m_start + 3.0) or (m_start + 3.0))
        m_dur = max(0.5, round(m_end - m_start, 2))
        m_tr = (transcripts or {}).get(m.get("source")) if m.get("source") else None
        if m_tr is None and (not m.get("source") or not transcripts):
            m_tr = transcript
        local_cues = build_caption_cues(
            transcript=m_tr,
            start=m_start,
            end=m_end,
            fallback_text=m.get("text") or "",
            max_chars=max_chars,
        )
        for cue in local_cues:
            c_a, c_b, c_txt = cue[:3]
            if len(cue) > 3:
                stitched_cues.append((
                    round(timeline_offset + c_a, 2),
                    round(timeline_offset + min(m_dur, c_b), 2),
                    c_txt,
                    cue[3],
                ))
            else:
                stitched_cues.append((
                    round(timeline_offset + c_a, 2),
                    round(timeline_offset + min(m_dur, c_b), 2),
                    c_txt,
                ))
        timeline_offset = round(timeline_offset + m_dur, 2)

    if not stitched_cues and normalize_english_subtitle_text(fallback_text):
        stitched_cues = build_caption_cues(
            transcript=None,
            start=0.0,
            end=max(1.0, float(clip_duration or timeline_offset or 15.0)),
            fallback_text=fallback_text,
            max_chars=max_chars,
        )

    return stitched_cues[:40]


def write_srt_file(cues: list[tuple], clip_duration: float, srt_path: Path) -> Path:
    blocks: list[str] = []
    idx = 1
    for cue in cues:
        c_start, c_end, c_text = cue[:3]
        a_sec = max(0.0, min(clip_duration, float(c_start)))
        b_sec = max(a_sec + 0.15, min(clip_duration, float(c_end)))
        clean_lines = "\n".join(
            normalize_english_subtitle_text(ln)
            for ln in (c_text or "").splitlines()
            if normalize_english_subtitle_text(ln)
        )
        if not clean_lines:
            continue
        blocks.append(f"{idx}\n{fmt_srt_time(a_sec)} --> {fmt_srt_time(b_sec)}\n{clean_lines}\n")
        idx += 1

    srt_path.write_text("\n".join(blocks), encoding="utf-8")
    return srt_path


def resolve_target_dimensions(aspect: str, resolution: str, src_w: int, src_h: int) -> tuple[int, int]:
    src_w = max(2, int(src_w or 1280))
    src_h = max(2, int(src_h or 720))

    if aspect == "9:16 Vertical":
        default_4k, default_1k, default_720 = (2160, 3840), (1080, 1920), (720, 1280)
    elif aspect == "16:9 Landscape":
        default_4k, default_1k, default_720 = (3840, 2160), (1920, 1080), (1280, 720)
    elif aspect == "1:1 Square":
        default_4k, default_1k, default_720 = (2160, 2160), (1080, 1080), (720, 720)
    elif aspect == "4:5 Portrait":
        default_4k, default_1k, default_720 = (2160, 2700), (1080, 1350), (720, 900)
    else:
        default_4k = (max(src_w, 3840), max(src_h, 2160))
        default_1k = (max(src_w, 1920), max(src_h, 1080))
        default_720 = (max(src_w, 1280), max(src_h, 720))

    if resolution == "Match Source (Zero Resize Loss)" and aspect == "Keep original":
        tw, th = src_w, src_h
    elif resolution == "4K Ultra Sharp":
        tw, th = default_4k
    elif resolution == "1080p Full HD":
        tw, th = default_1k
    elif resolution == "720p HD":
        tw, th = default_720
    else:
        tw, th = default_720 if aspect != "Keep original" else (src_w, src_h)

    return max(2, int(tw) - (int(tw) % 2)), max(2, int(th) - (int(th) % 2))


def motion_focus_x(video_path: str, start: float, end: float, box=None) -> float:
    """0..1 horizontal position of the on-screen action in [start,end]. 0.5 = centre (fallback)."""
    try:
        import numpy as np
        fps, w, h = 5, 64, 36
        fb = w * h
        dur = max(0.5, float(end) - float(start))
        cmd = ["ffmpeg", "-v", "error", "-ss", f"{max(0.0, float(start)):.2f}", "-t", f"{dur:.2f}",
               "-i", str(video_path), "-an", "-vf",
               (f"crop={box[0]}:{box[1]}:{box[2]}:{box[3]}," if box else "") + f"fps={fps},scale={w}:{h},format=gray",
               "-f", "rawvideo", "-"]
        p = subprocess.run(cmd, capture_output=True, timeout=60)
        raw = p.stdout or b""
        n = len(raw) // fb
        if n < 3:
            return 0.5
        fr = np.frombuffer(raw[: n * fb], dtype=np.uint8).reshape(n, h, w).astype(np.float32)
        d = np.abs(np.diff(fr, axis=0)).sum(axis=(0, 1))
        d = d - d.min()
        if d.sum() < 1e-3:
            return 0.5
        d = np.convolve(d, np.ones(5) / 5.0, mode="same")
        xs = np.arange(w, dtype=np.float32)
        cen = float((d * xs).sum() / d.sum()) / (w - 1)
        # blend with centre so the crop never jumps to an extreme edge
        return float(max(0.08, min(0.92, 0.25 * 0.5 + 0.75 * cen)))
    except Exception:
        return 0.5


# ----------------------------- SMART 9:16 REFRAMING ENGINE -----------------------------
# Replaces the blind centre-crop. A low-resolution scan of the clip (streamed from FFmpeg one frame at a time,
# never the whole video in memory) finds faces / people (OpenCV, when installed), hands and fast-moving regions
# (motion + skin tone) and a "visual focus" map. The crop window then follows that focus with damping:
# a dead-zone (no jitter), a speed limit (no whip-pans), eased keyframes and a fixed zoom (no sudden zooms).
# If the important content cannot fit inside a 9:16 window the engine switches to a blurred-background fit.
try:
    import cv2 as _cv2          # optional: faces / people. Without it the engine tracks motion + focus only.
except Exception:               # pragma: no cover
    _cv2 = None

REFRAME_SMOOTHNESS = {          # name -> (max speed in source-widths/s, follow strength, dead-zone as share of the window)
    "Cinematic (slowest, smoothest)": (0.16, 1.1, 0.16),
    "Balanced": (0.28, 2.0, 0.10),
    "Responsive (fast action)": (0.50, 3.5, 0.06),
}
REFRAME_DEFAULTS = {
    "reframe_smoothness": "Balanced",
    "reframe_safe_margin": 8,          # % of the window kept free around faces / key action
    "reframe_subject": "Auto (faces, people, action)",
    "reframe_auto_fallback": True,
    "reframe_zoom": 1.0,               # extra tightening on top of the fill crop (1.0 = none)
    "manual_crop_x": 50, "manual_crop_y": 40, "manual_crop_zoom": 1.0,
    "manual_pan_on": False, "manual_crop_x2": 50,
    "smart_category": "🤖 Auto (any video)",
    "fullscreen_bg": "Blurred video",
}
REFRAME_SUBJECTS = ["Auto (faces, people, action)", "Faces & people first", "Action / gameplay (motion)", "Centre only"]
STATE_FIELDS += list(REFRAME_DEFAULTS.keys())

FULL_SCREEN_BGS = ["Blurred video", "Black", "White"]
CUSTOM_CATEGORY = "⚙️ Custom (my own settings)"


def _cat(smooth="Balanced", subject=0, margin=8, fallback=True, fit=SMART_CROP) -> dict:
    return {"vertical_fit_mode": fit, "reframe_smoothness": smooth, "reframe_subject": REFRAME_SUBJECTS[subject],
            "reframe_safe_margin": margin, "reframe_auto_fallback": fallback, "reframe_zoom": 1.0}


SMART_CATEGORIES = {
    "🤖 Auto (any video)": _cat(fit=AUTO_ZOOM),
    "🎙 Talking head / vlog": _cat("Cinematic (slowest, smoothest)", 1, 10),
    "🎧 Podcast / interview": _cat("Cinematic (slowest, smoothest)", 1, 12),
    "🎮 Gameplay": _cat("Responsive (fast action)", 2, 8, False),
    "⚽ Sports / action": _cat("Responsive (fast action)", 2, 12),
    "💃 Dance / full body": _cat("Balanced", 0, 15),
    "🖥 Full screen, nothing cut (tutorials, screen recordings)": _cat(fit=FULL_SCREEN),
}


def current_category() -> str:
    """The category whose settings match what is set now, else Custom."""
    ss = st.session_state
    name = ss.get("smart_category")
    preset = SMART_CATEGORIES.get(name)
    if preset:
        keys = ["vertical_fit_mode"] if preset["vertical_fit_mode"] == FULL_SCREEN else list(preset)
        if all(ss.get(k, REFRAME_DEFAULTS.get(k)) == preset[k] for k in keys):
            return name
    return CUSTOM_CATEGORY


def _apply_category(widget_key: str) -> None:
    name = st.session_state.get(widget_key)
    if name in SMART_CATEGORIES:
        st.session_state["smart_category"] = name
        for k, v in SMART_CATEGORIES[name].items():
            st.session_state[k] = v


def _push_setting(widget_key: str, canon: str) -> None:
    st.session_state[canon] = st.session_state[widget_key]


def render_category_picker(prefix: str) -> None:
    ss = st.session_state
    wk, bk = f"{prefix}_category_w", f"{prefix}_fsbg_w"
    ss[wk] = current_category()
    st.selectbox("Smart 9:16 category", list(SMART_CATEGORIES) + [CUSTOM_CATEGORY], key=wk,
                 on_change=_apply_category, args=(wk,))
    if ss.get("vertical_fit_mode") == FULL_SCREEN:
        ss[bk] = ss.get("fullscreen_bg", FULL_SCREEN_BGS[0])
        st.radio("Fill the space above and below with", FULL_SCREEN_BGS, horizontal=True, key=bk,
                 on_change=_push_setting, args=(bk, "fullscreen_bg"))

_CV_CACHE: dict = {}


def _cv_detectors() -> dict:
    """Load the OpenCV face / people detectors once. Missing OpenCV or model files simply disable that detector."""
    if _CV_CACHE:
        return _CV_CACHE
    _CV_CACHE["ok"] = False
    if _cv2 is None:
        return _CV_CACHE
    try:
        base = getattr(getattr(_cv2, "data", None), "haarcascades", "") or ""
        for name, fn in (("face", "haarcascade_frontalface_default.xml"), ("profile", "haarcascade_profileface.xml")):
            p = Path(base) / fn if base else None
            if p and p.exists():
                c = _cv2.CascadeClassifier(str(p))
                if not c.empty():
                    _CV_CACHE[name] = c
        try:
            hog = _cv2.HOGDescriptor()
            hog.setSVMDetector(_cv2.HOGDescriptor_getDefaultPeopleDetector())
            _CV_CACHE["hog"] = hog
        except Exception:
            pass
        _CV_CACHE["ok"] = bool(_CV_CACHE.get("face") or _CV_CACHE.get("hog"))
    except Exception:
        _CV_CACHE["ok"] = False
    return _CV_CACHE


def reframe_engine_status() -> str:
    det = _cv_detectors()
    if det.get("ok"):
        bits = [n for n in ("face", "profile", "hog") if det.get(n) is not None]
        return "Faces & people detection: ON (" + ", ".join(
            {"face": "faces", "profile": "side faces", "hog": "full-body people"}[b] for b in bits) + ")"
    return ("Faces & people detection: OFF (OpenCV not installed). Motion / hands / focus tracking is still active. "
            "Add `opencv-python-headless` to requirements.txt to switch face tracking on.")


def _scan_frames(video_path: str, start: float, end: float, box, sw: int, sh: int, max_frames: int = 160):
    """Stream a few low-res RGB frames from FFmpeg. Returns (frames[n,sh,sw,3] uint8, fps)."""
    import numpy as np
    dur = max(0.5, float(end) - float(start))
    fps = max(0.5, min(4.0, max_frames / dur))
    crop = f"crop={box[0]}:{box[1]}:{box[2]}:{box[3]}," if box else ""
    cmd = ["ffmpeg", "-nostdin", "-v", "error", "-ss", f"{max(0.0, float(start)):.2f}", "-t", f"{dur:.2f}",
           "-i", str(video_path), "-an", "-sn", "-vf", f"{crop}fps={fps:.3f},scale={sw}:{sh}:flags=fast_bilinear,format=rgb24",
           "-f", "rawvideo", "-"]
    fb = sw * sh * 3
    frames = []
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    try:
        t0 = time.time()
        while len(frames) < max_frames + 4:
            buf = proc.stdout.read(fb)
            if not buf or len(buf) < fb:
                break
            frames.append(np.frombuffer(buf, dtype=np.uint8).reshape(sh, sw, 3).copy())
            if time.time() - t0 > 90:
                break
    finally:
        try:
            proc.kill()
        except Exception:
            pass
        try:
            proc.stdout.close()
            proc.wait(timeout=5)
        except Exception:
            pass
    if not frames:
        return np.zeros((0, sh, sw, 3), dtype=np.uint8), fps
    return np.stack(frames), fps


def _weighted_focus(points):
    """points: [(x, y, weight)] in 0..1 -> (x, y) or None."""
    tw = sum(p[2] for p in points)
    if tw <= 1e-6:
        return None
    return (sum(p[0] * p[2] for p in points) / tw, sum(p[1] * p[2] for p in points) / tw)


def analyse_subjects(frames, subject_mode: str = REFRAME_DEFAULTS["reframe_subject"]) -> dict:
    """Per-frame focus (x,y), important-region extents (lo,hi) and which cues were found."""
    import numpy as np
    n = len(frames)
    out = {"fx": np.full(n, np.nan), "fy": np.full(n, np.nan), "lo": np.full(n, np.nan), "hi": np.full(n, np.nan),
           "faces": 0, "people": 0, "motion": 0, "n": n}
    if n == 0:
        return out
    sh, sw = frames.shape[1], frames.shape[2]
    gray = (frames[..., 0] * 0.299 + frames[..., 1] * 0.587 + frames[..., 2] * 0.114).astype(np.float32)
    det = _cv_detectors() if subject_mode != "Action / gameplay (motion)" and subject_mode != "Centre only" else {}
    use_faces = bool(det.get("ok"))
    face_step = max(1, n // 40)
    xs_grid = (np.arange(sw, dtype=np.float32) + 0.5) / sw
    ys_grid = (np.arange(sh, dtype=np.float32) + 0.5) / sh
    for i in range(n):
        pts = []            # (x, y, weight)
        ext = []            # (lo, hi) important regions
        # ---- faces / people ----
        if use_faces and i % face_step == 0:
            try:
                scale_up = max(1, int(round(320.0 / sw)))
                g8 = gray[i].astype(np.uint8)
                if scale_up > 1:
                    g8 = _cv2.resize(g8, (sw * scale_up, sh * scale_up), interpolation=_cv2.INTER_LINEAR)
                g8 = _cv2.equalizeHist(g8)
                gh, gw = g8.shape[:2]
                found = []
                for key in ("face", "profile"):
                    c = det.get(key)
                    if c is not None:
                        r = c.detectMultiScale(g8, scaleFactor=1.12, minNeighbors=5, minSize=(max(14, gw // 28), max(14, gw // 28)))
                        found += [tuple(map(float, b)) for b in (r if len(r) else [])]
                for (x, y, w, h) in found:
                    pts.append(((x + w / 2) / gw, (y + h / 2) / gh, 4.0 + 6.0 * min(1.0, w / (gw * 0.25))))
                    ext.append((max(0.0, x / gw - 0.02), min(1.0, (x + w) / gw + 0.02)))
                    out["faces"] += 1
                if not found and det.get("hog") is not None and gw >= 240:
                    rects, ws = det["hog"].detectMultiScale(g8, winStride=(8, 8), padding=(8, 8), scale=1.07)
                    for (x, y, w, h), sc in zip(rects, ws if len(ws) else []):
                        if float(sc) > 0.3:
                            pts.append(((x + w / 2) / gw, (y + h * 0.3) / gh, 3.0))
                            ext.append((max(0.0, x / gw), min(1.0, (x + w) / gw)))
                            out["people"] += 1
            except Exception:
                pass
        # ---- motion: hands, gameplay, anything that is moving ----
        if i > 0 and subject_mode != "Centre only":
            d = np.abs(gray[i] - gray[i - 1])
            d = np.where(d > 14.0, d, 0.0)
            tot = float(d.sum())
            if tot > 0.002 * sw * sh * 255:
                col = d.sum(axis=0)
                row = d.sum(axis=1)
                cx = float((col * xs_grid).sum() / col.sum())
                cy = float((row * ys_grid).sum() / row.sum())
                wmot = 1.2 if subject_mode == "Action / gameplay (motion)" else 0.9
                pts.append((cx, cy, wmot * min(3.0, 0.5 + tot / (sw * sh * 255 * 0.02))))
                out["motion"] += 1
                # fast-moving skin tone = hands
                try:
                    f = frames[i].astype(np.int16)
                    r, g, b = f[..., 0], f[..., 1], f[..., 2]
                    skin = (r > 95) & (g > 40) & (b > 20) & (r > g) & (r > b) & ((r - g) > 15) & (d > 0)
                    if skin.sum() > 0.003 * sw * sh:
                        sc_x = float((skin.sum(axis=0) * xs_grid).sum() / skin.sum())
                        sc_y = float((skin.sum(axis=1) * ys_grid).sum() / skin.sum())
                        pts.append((sc_x, sc_y, 1.2))
                except Exception:
                    pass
        # ---- visual focus (edge density) for still scenes / products ----
        if not pts and subject_mode != "Centre only":
            gx = np.abs(np.diff(gray[i], axis=1))
            col = gx.sum(axis=0)
            if float(col.sum()) > 1e-3:
                k = np.ones(max(3, sw // 10)) / max(3, sw // 10)
                col = np.convolve(col, k, mode="same") + 1e-6
                col = col ** 2
                col = col * (1.0 - 0.5 * np.abs(xs_grid[:-1] - 0.5))
                cx = float((col * xs_grid[:-1]).sum() / col.sum())
                pts.append((0.5 * 0.4 + 0.6 * cx, 0.45, 0.4))
        fc = _weighted_focus(pts)
        if fc:
            out["fx"][i], out["fy"][i] = fc
        if ext:
            out["lo"][i] = min(e[0] for e in ext)
            out["hi"][i] = max(e[1] for e in ext)
    return out


def _fill_nan(a):
    import numpy as np
    a = np.array(a, dtype=float)
    idx = np.where(~np.isnan(a))[0]
    if len(idx) == 0:
        return a, False
    for i in range(len(a)):
        if np.isnan(a[i]):
            j = idx[np.argmin(np.abs(idx - i))]
            a[i] = a[j]
    return a, True


def smooth_crop_path(an: dict, fps: float, window_frac: float, smoothness: str, safe_margin_pct: float) -> dict:
    """Turn raw per-frame focus into a damped, jitter-free list of crop-centre keyframes."""
    import numpy as np
    vmax, follow, dz_share = REFRAME_SMOOTHNESS.get(smoothness, REFRAME_SMOOTHNESS["Balanced"])
    n = int(an["n"])
    wf = max(0.05, min(1.0, float(window_frac)))
    m = max(0.0, min(0.3, float(safe_margin_pct) / 100.0))
    fx, has = _fill_nan(an["fx"])
    if not has:
        return {"kf": [(0.0, 0.5)], "has_signal": False, "coverage": 1.0, "unfit": 0.0, "wf": wf}
    # median filter: one wrong detection can never drag the camera
    k = 5 if n >= 5 else 1
    pad = k // 2
    padded = np.pad(fx, pad, mode="edge")
    med = np.array([np.median(padded[i:i + k]) for i in range(n)])
    lo_raw, hi_raw = an["lo"], an["hi"]
    # target = focus, nudged so faces keep their safe margin inside the window
    target = med.copy()
    unfit = 0
    have_ext = 0
    half = 0.5 * wf
    for i in range(n):
        lo, hi = lo_raw[i], hi_raw[i]
        if np.isnan(lo) or np.isnan(hi):
            continue
        have_ext += 1
        room = (1.0 - 2.0 * m) * wf
        if (hi - lo) > room:
            unfit += 1
            target[i] = 0.5 * (lo + hi)
        else:
            lo_c = hi - (0.5 - m) * wf
            hi_c = lo + (0.5 - m) * wf
            target[i] = min(max(target[i], lo_c), hi_c) if lo_c <= hi_c else 0.5 * (lo + hi)
    unfit_ratio = (unfit / have_ext) if have_ext else 0.0
    # damped follower on a fixed 10 Hz clock
    dur = (n - 1) / fps if n > 1 else 0.0
    tgrid = np.arange(0.0, max(dur, 0.1) + 1e-6, 0.1)
    tsrc = np.arange(n) / fps
    tgt = np.interp(tgrid, tsrc, target)
    pos = np.empty_like(tgt)
    cur = float(np.clip(np.median(tgt[: min(len(tgt), 10)]), half, 1.0 - half)) if wf < 1.0 else 0.5
    dz = dz_share * wf
    for i, tv in enumerate(tgt):
        diff = float(tv) - cur
        if abs(diff) > dz:
            step = np.sign(diff) * min(abs(diff) - dz * 0.5, 0.1 * vmax, abs(diff) * follow * 0.1)
            cur += step
        cur = float(np.clip(cur, half, 1.0 - half))
        pos[i] = cur
    # round the corners (about 1 s moving average)
    kk = 9
    pp = np.pad(pos, kk // 2, mode="edge")
    pos = np.convolve(pp, np.ones(kk) / kk, mode="valid")[: len(pos)]
    pos = np.clip(pos, half, 1.0 - half)
    # coverage: how often the faces / key action stay inside the safe window
    inside = 0
    for i in range(n):
        lo, hi = lo_raw[i], hi_raw[i]
        if np.isnan(lo) or np.isnan(hi):
            continue
        c = float(np.interp(i / fps, tgrid, pos))
        inside += int(lo >= c - half and hi <= c + half)
    coverage = (inside / have_ext) if have_ext else 1.0
    # keyframes at ~2 Hz, dropping ones that do not change the path
    kf = []
    if wf >= 0.999:
        kf = [(0.0, 0.5)]
    else:
        step_n = 5
        last_v = None
        for j in range(0, len(tgrid), step_n):
            v = (float(pos[j]) - half) / (1.0 - wf)
            if last_v is None or abs(v - last_v) > 0.004 or j + step_n >= len(tgrid):
                kf.append((round(float(tgrid[j]), 2), round(float(np.clip(v, 0.0, 1.0)), 4)))
                last_v = v
        if len(kf) > 40:
            idx = np.linspace(0, len(kf) - 1, 40).astype(int)
            kf = [kf[i] for i in idx]
        if len(kf) == 1:
            kf.append((round(float(tgrid[-1]) + 0.1, 2), kf[0][1]))
    fy_arr, fy_ok = _fill_nan(an["fy"])
    fy = float(np.clip(np.median(fy_arr), 0.0, 1.0)) if fy_ok else 0.4
    return {"kf": kf, "has_signal": True, "coverage": round(coverage, 3), "unfit": round(unfit_ratio, 3), "wf": wf, "fy": fy}


def _kf_expr(kf: list[tuple[float, float]]) -> str:
    """FFmpeg expression of t: eased (smoothstep) interpolation between keyframes."""
    if not kf:
        return "0.5"
    if len(kf) == 1 or all(abs(v - kf[0][1]) < 1e-4 for _, v in kf):
        return f"{kf[0][1]:.4f}"
    expr = f"{kf[-1][1]:.4f}"
    for (t0, v0), (t1, v1) in reversed(list(zip(kf[:-1], kf[1:]))):
        dt = max(0.05, t1 - t0)
        if abs(v1 - v0) < 1e-4:
            seg = f"{v0:.4f}"
        else:
            u = f"((t-{t0:.2f})/{dt:.2f})"
            seg = f"({v0:.4f}+({v1 - v0:.4f})*{u}*{u}*(3-2*{u}))"
        expr = f"if(lt(t,{t1:.2f}),{seg},{expr})"
    return f"if(lt(t,{kf[0][0]:.2f}),{kf[0][1]:.4f},{expr})"


def plan_auto_zoom(frames, fps: float, an: dict, wmin: float, smoothness: str, margin_pct: float) -> dict:
    """Keyframes for how much of the source width to show (w) and where (c), decided shot by shot."""
    import numpy as np
    n = len(frames)
    if n == 0:        # nothing to judge: show everything rather than risk cutting it
        return {"zkf": [(0.0, 1.0)], "ckf": [(0.0, 0.5)], "cuts": 0}
    sw = frames.shape[2]
    gray = frames.astype(np.float32).mean(axis=3)
    m = max(0.0, min(0.25, margin_pct / 100.0))

    def span(col):                       # columns holding the middle 94% of the energy
        total = float(col.sum())
        if total <= 1e-3:
            return None
        cum = np.cumsum(col) / total
        return np.searchsorted(cum, 0.03) / sw, min(1.0, (np.searchsorted(cum, 0.97) + 1) / sw)

    cuts = [0] + [i for i in range(1, n) if float(np.abs(gray[i] - gray[i - 1]).mean()) > 38.0] + [n]
    cuts = sorted(set(cuts))
    need, cen = np.ones(n), np.full(n, 0.5)
    for a, b in zip(cuts[:-1], cuts[1:]):
        faces = [i for i in range(a, b) if not np.isnan(an["lo"][i])]
        for i in range(a, b):
            if faces:                    # people in this shot: frame them (hold the nearest detection)
                j = min(faces, key=lambda k: abs(k - i))
                lo, hi = float(an["lo"][j]), float(an["hi"][j])
                width = (hi - lo) * 1.6 / (1.0 - 2.0 * m)
                if hi - lo < 0.15 and i > a:          # small face (facecam, far away): don't lose wide action
                    d = np.abs(gray[i] - gray[i - 1])
                    moving = span(np.where(d > 14.0, d, 0.0).sum(axis=0))
                    if moving and moving[1] - moving[0] > 0.6:
                        lo, hi, width = min(lo, moving[0]), max(hi, moving[1]), 1.0
            else:                        # no faces: keep text, screens, products and movement in view
                e = np.abs(np.diff(gray[i], axis=1))
                col = np.where(e > 12.0, e, 0.0).sum(axis=0)
                if i > a:
                    d = np.abs(gray[i] - gray[i - 1])[:, 1:]
                    col = col + np.where(d > 14.0, d, 0.0).sum(axis=0)
                sp = span(col)
                lo, hi = sp if sp else (0.0, 1.0)
                width = (hi - lo) / (1.0 - m)
            if width > 0.78:                  # nearly the whole picture matters: show all of it
                width = 1.0
            need[i] = min(1.0, max(wmin, width))
            cen[i] = 0.5 * (lo + hi)

    rate = {"Cinematic (slowest, smoothest)": 0.14, "Balanced": 0.24, "Responsive (fast action)": 0.45}.get(smoothness, 0.24)
    zkf, ckf = [], []
    for a, b in zip(cuts[:-1], cuts[1:]):
        t0, t1 = a / fps, max(a / fps + 0.1, (b - 1) / fps)
        tg = np.arange(t0, t1 + 1e-6, 0.25)
        look = int(round(fps))           # widen ahead of time, tighten only after a moment
        wide = np.array([need[max(a, i - look):min(b, i + look + 1)].max() for i in range(a, b)])
        ts = np.arange(a, b) / fps
        wt, ct = np.interp(tg, ts, wide), np.interp(tg, ts, cen[a:b])
        w, c = float(np.median(wt[:6])), float(np.median(ct[:6]))
        for k, t in enumerate(tg):
            if abs(wt[k] - w) > 0.05:
                w += float(np.clip(wt[k] - w, -rate * 0.25, rate * 0.25))
            if abs(ct[k] - c) > 0.04:
                c += float(np.clip(ct[k] - c, -rate * 0.25, rate * 0.25))
            c_in = float(np.clip(c, w / 2, 1.0 - w / 2)) if w < 1.0 else 0.5
            start_t = float(t) if k or not a else float(t) + 0.01   # snap at a camera cut, no glide
            if k == 0 and a and zkf:
                zkf.append((round(float(t) - 0.04, 2), zkf[-1][1]))
                ckf.append((round(float(t) - 0.04, 2), ckf[-1][1]))
            zkf.append((round(start_t, 2), round(w, 4)))
            ckf.append((round(start_t, 2), round(c_in, 4)))

    def thin(kf, limit=40):              # drop points on flat stretches, then cap the expression length
        tol = 0.006
        while True:
            out = [kf[0]]
            for prev, cur, nxt in zip(kf, kf[1:], kf[2:]):
                if abs(cur[1] - out[-1][1]) > tol or abs(nxt[1] - cur[1]) > tol:
                    out.append(cur)
            if len(kf) > 1:
                out.append(kf[-1])
            if len(out) <= limit:
                return out
            tol *= 1.6

    return {"zkf": thin(zkf), "ckf": thin(ckf), "cuts": len(cuts) - 2}


def build_auto_zoom_filter(in_label: str, out_label: str, out_w: int, out_h: int, plan: dict) -> str:
    """Moving zoom: the picture is resized every frame and laid over a blurred copy, so nothing is ever black."""
    wx, cx = _kf_expr(plan["zkf"]), _kf_expr(plan["ckf"])
    ar = float(plan["src_ar"])
    fy = max(0.0, min(1.0, float(plan.get("fy", 0.4))))
    bw, bh = out_w // 8 * 2, out_h // 8 * 2
    p = out_label
    return (
        f"[{in_label}]scale='trunc(iw*sar/2)*2':ih,setsar=1,split[{p}_b0][{p}_f0];"
        f"[{p}_b0]scale={bw}:{bh}:force_original_aspect_ratio=increase,crop={bw}:{bh},"
        f"gblur=sigma=6,scale={out_w}:{out_h},eq=brightness=-0.12,setsar=1[{p}_bg];"
        f"[{p}_f0]scale=w='2*trunc({out_w}/({wx})/2)':h='2*trunc({out_w}/({wx})/{ar:.5f}/2)':eval=frame:flags=bicubic,"
        f"setsar=1[{p}_fg];"
        f"[{p}_bg][{p}_fg]overlay=x='min(0,max(W-w,W/2-({cx})*w))':y='if(gt(h,H),(H-h)*{fy:.3f},(H-h)/2)'"
        f":eval=frame:shortest=1,setsar=1[{p}]"
    )


def _src_dims_for_plan(source: str, box, src_w: int, src_h: int) -> tuple[int, int]:
    if box:
        return int(box[0]), int(box[1])
    return int(src_w or 0), int(src_h or 0)


def plan_reframe(source: str, start: float, end: float, cw: int, ch: int, out_w: int, out_h: int,
                 box=None, mode: str | None = None) -> dict:
    """Decide how to turn this stretch of footage into the target shape. Cached by what it depends on."""
    ss = st.session_state
    mode = mode or SMART_CROP
    cfg = {k: ss.get(k, v) for k, v in REFRAME_DEFAULTS.items()}
    try:
        stt = Path(source).stat()
        sig = (str(source), round(stt.st_mtime), stt.st_size)
    except Exception:
        sig = (str(source), 0, 0)
    key = json.dumps([sig, round(float(start), 1), round(float(end), 1), box, out_w, out_h, mode,
                      cfg["reframe_smoothness"], cfg["reframe_safe_margin"], cfg["reframe_subject"],
                      cfg["reframe_auto_fallback"], cfg["reframe_zoom"], cfg["manual_crop_x"], cfg["manual_crop_y"],
                      cfg["manual_crop_zoom"], cfg["manual_pan_on"], cfg["manual_crop_x2"]], default=str)
    cache = ss.setdefault("_reframe_cache", {})
    if key in cache:
        return cache[key]
    cw, ch = max(2, int(cw or 1280)), max(2, int(ch or 720))
    tgt_ar, src_ar = out_w / float(out_h), cw / float(ch)
    plan = {"mode": "crop", "kf": [(0.0, 0.5)], "fy": 0.4, "zoom": 1.0, "note": "", "has_signal": False}
    try:
        if mode == MANUAL_CROP:
            z = max(1.0, min(4.0, float(cfg["manual_crop_zoom"])))
            x1 = max(0.0, min(1.0, float(cfg["manual_crop_x"]) / 100.0))
            x2 = max(0.0, min(1.0, float(cfg["manual_crop_x2"]) / 100.0)) if cfg["manual_pan_on"] else x1
            dur = max(0.5, float(end) - float(start))
            plan.update(kf=[(0.0, x1), (dur, x2)] if x2 != x1 else [(0.0, x1)], fy=max(0.0, min(1.0, float(cfg["manual_crop_y"]) / 100.0)),
                        zoom=z, note="Manual crop" + (f" (pan {x1 * 100:.0f}% → {x2 * 100:.0f}%)" if x2 != x1 else ""), has_signal=True)
        elif mode == AUTO_ZOOM and src_ar > tgt_ar * 1.03:
            tight = max(1.0, min(2.0, float(cfg["reframe_zoom"])))
            sw = 192
            sh = min(360, max(36, int(round(sw * ch / cw / 2)) * 2))
            frames, fps = _scan_frames(source, start, end, box, sw, sh, max_frames=240)
            an = analyse_subjects(frames, cfg["reframe_subject"])
            az = plan_auto_zoom(frames, fps, an, (tgt_ar / src_ar) / tight, cfg["reframe_smoothness"],
                                float(cfg["reframe_safe_margin"]))
            fy_arr, fy_ok = _fill_nan(an["fy"])
            widths = [v for _, v in az["zkf"]]
            plan.update(mode="autozoom", zkf=az["zkf"], ckf=az["ckf"], kf=az["ckf"], src_ar=src_ar,
                        fy=float(fy_arr.mean()) if fy_ok else 0.4, has_signal=True,
                        note=f"Auto Zoom · showing {min(widths) * 100:.0f}% to {max(widths) * 100:.0f}% of the width"
                             + (f", {az['cuts']} camera cut(s) followed" if az["cuts"] else ""))
        elif cfg["reframe_subject"] == "Centre only" or abs(src_ar - tgt_ar) / tgt_ar < 0.03:
            plan.update(note="Centred (picture already the target shape)" if abs(src_ar - tgt_ar) / tgt_ar < 0.03 else "Centred")
        else:
            zoom = max(1.0, min(2.0, float(cfg["reframe_zoom"])))
            wf = min(1.0, (tgt_ar / src_ar) / zoom) if src_ar > tgt_ar else 1.0
            sw = 192
            sh = max(36, int(round(sw * ch / cw / 2)) * 2)
            sh = min(sh, 360)
            frames, fps = _scan_frames(source, start, end, box, sw, sh)
            an = analyse_subjects(frames, cfg["reframe_subject"])
            sm = smooth_crop_path(an, fps, wf, cfg["reframe_smoothness"], cfg["reframe_safe_margin"])
            plan.update(kf=sm["kf"], fy=sm.get("fy", 0.4), zoom=zoom, has_signal=sm["has_signal"],
                        coverage=sm.get("coverage"), unfit=sm.get("unfit"), faces=an["faces"], people=an["people"],
                        motion=an["motion"])
            cues = []
            if an["faces"]:
                cues.append(f"{an['faces']} face hit(s)")
            if an["people"]:
                cues.append(f"{an['people']} person hit(s)")
            if an["motion"]:
                cues.append("motion tracked")
            plan["note"] = "Smart crop · " + (", ".join(cues) if cues else "no clear subject, kept centred")
            if (cfg["reframe_auto_fallback"] and wf < 0.999 and sm["has_signal"]
                    and (sm["unfit"] > 0.35 or (an["faces"] + an["people"] > 0 and sm["coverage"] < 0.6))):
                plan.update(mode="blur", note="Auto-switched to Blurred Background: the faces / key action are wider than a 9:16 window, "
                                              "so cropping would have cut them off.")
    except Exception as exc:   # never let analysis break a render
        plan.update(mode="crop", kf=[(0.0, 0.5)], note=f"Centred (analysis skipped: {str(exc)[:80]})")
    cache[key] = plan
    if len(cache) > 300:
        for k0 in list(cache)[:100]:
            cache.pop(k0, None)
    return plan


def build_reframe_filter(in_label: str, out_label: str, out_w: int, out_h: int, plan: dict) -> str:
    """scale-to-cover (+ optional zoom) then a crop whose x follows the damped keyframes."""
    z = max(1.0, float(plan.get("zoom") or 1.0))
    sw, sh = int(round(out_w * z / 2)) * 2, int(round(out_h * z / 2)) * 2
    fx = _kf_expr(plan.get("kf") or [(0.0, 0.5)])
    fy = max(0.0, min(1.0, float(plan.get("fy", 0.4))))
    # faces sit in the upper part of the frame: bias vertical placement a little towards the top when we have to choose
    return (f"[{in_label}]scale={sw}:{sh}:force_original_aspect_ratio=increase:flags=lanczos,"
            f"crop={out_w}:{out_h}:x='(iw-ow)*({fx})':y='(ih-oh)*{fy:.3f}',setsar=1[{out_label}]")


def build_frame_stage_filter(
    in_label: str,
    out_w: int,
    out_h: int,
    aspect: str,
    out_label: str,
    fit_mode: str = "Fit All (Full Frame + Ambient Blur)",
    crop_x_frac: float | None = None,
    reframe: dict | None = None,
) -> str:
    if fit_mode == FULL_SCREEN:
        # whole source picture, never cropped or stretched; only the empty space gets a background
        bg = st.session_state.get("fullscreen_bg", "Blurred video")
        square = "scale='trunc(iw*sar/2)*2':ih,setsar=1"
        fit = f"scale={out_w}:{out_h}:force_original_aspect_ratio=decrease:force_divisible_by=2:flags=lanczos"
        if bg in ("Black", "White"):
            return (f"[{in_label}]{square},{fit},pad={out_w}:{out_h}:(ow-iw)/2:(oh-ih)/2:color={bg.lower()},"
                    f"setsar=1[{out_label}]")
        bw, bh = out_w // 8 * 2, out_h // 8 * 2
        return (
            f"[{in_label}]{square},split[{out_label}_b0][{out_label}_f0];"
            f"[{out_label}_b0]scale={bw}:{bh}:force_original_aspect_ratio=increase,crop={bw}:{bh},"
            f"gblur=sigma=6,scale={out_w}:{out_h},eq=brightness=-0.12,setsar=1[{out_label}_bg];"
            f"[{out_label}_f0]{fit},setsar=1[{out_label}_fg];"
            f"[{out_label}_bg][{out_label}_fg]overlay=(W-w)/2:(H-h)/2:shortest=1,setsar=1[{out_label}]"
        )
    if fit_mode == AUTO_ZOOM and reframe and reframe.get("zkf"):
        return build_auto_zoom_filter(in_label, out_label, out_w, out_h, reframe)
    if fit_mode in (SMART_CROP, MANUAL_CROP, AUTO_ZOOM) and reframe:
        return build_reframe_filter(in_label, out_label, out_w, out_h, reframe)
    if fit_mode in ("Fill & Crop (9:16 Zoom)", SMART_FIT, SMART_CROP, MANUAL_CROP, AUTO_ZOOM):
        fx = 0.5 if crop_x_frac is None else max(0.0, min(1.0, float(crop_x_frac)))
        return (
            f"[{in_label}]scale={out_w}:{out_h}:force_original_aspect_ratio=increase:flags=lanczos,"
            f"crop={out_w}:{out_h}:(iw-{out_w})*{fx:.3f}:(ih-{out_h})/2,setsar=1[{out_label}]"
        )
    if fit_mode == "Letterbox Fit":
        return (
            f"[{in_label}]scale={out_w}:{out_h}:force_original_aspect_ratio=decrease:flags=lanczos,"
            f"pad={out_w}:{out_h}:(ow-iw)/2:(oh-ih)/2:color=#090c13,setsar=1[{out_label}]"
        )
    if fit_mode == "Fit All (Pure Full Frame)":
        return f"[{in_label}]scale={out_w}:{out_h}:flags=lanczos,setsar=1[{out_label}]"

    bg_lbl = f"{out_label}_bg"
    fg_lbl = f"{out_label}_fg"
    composed_lbl = f"{out_label}_comp"
    is_vertical = out_h > out_w
    vignette_step = ",vignette=PI/4.5" if is_vertical else ""
    return (
        f"[{in_label}]split[{bg_lbl}_raw][{fg_lbl}_raw];"
        f"[{bg_lbl}_raw]scale={out_w//8*2}:{out_h//8*2}:force_original_aspect_ratio=increase:flags=fast_bilinear,"
        f"crop={out_w//8*2}:{out_h//8*2},gblur=sigma=6:steps=1,scale={out_w}:{out_h}:flags=bilinear,"
        f"eq=brightness=-0.12:saturation=1.08:contrast=1.05{vignette_step},setsar=1[{bg_lbl}];"
        f"[{fg_lbl}_raw]scale={out_w}:{out_h}:force_original_aspect_ratio=decrease:flags=lanczos,"
        f"eq=contrast=1.03:saturation=1.04,setsar=1[{fg_lbl}];"
        f"[{bg_lbl}][{fg_lbl}]overlay=(W-w)/2:(H-h)/2:shortest=1[{composed_lbl}];"
        f"[{composed_lbl}]drawbox=x=0:y=0:w={out_w}:h=4:color=white@0.12:t=fill[{out_label}]"
    )


def logo_geometry(out_w: int, mode: str, position: str, clip_dur: float) -> tuple[int, str, float, str]:
    """(logo pixel width, overlay x:y, alpha, enable expression). Size/opacity come from the Look Studio sliders."""
    pos = position if position in LOGO_POSITIONS else LOGO_POSITIONS[0]
    m = mode if mode in LOGO_WATERMARK_MODES else "Standard Corner (Subtle)"
    try:
        size_pct = float(st.session_state.get("logo_size_pct", 12.0))
    except Exception:
        size_pct = 12.0
    try:
        alpha = max(0.1, min(1.0, float(st.session_state.get("logo_opacity", 90)) / 100.0))
    except Exception:
        alpha = 0.9
    size_pct = max(3.0, min(45.0, size_pct))
    if pos.startswith("Bottom-Left"):
        xy = "W*0.05:H-h-H*0.09"
    elif pos.startswith("Top-Right"):
        xy = "W-w-W*0.04:H*0.04"
    else:
        xy = "W-w-W*0.035:H-h-H*0.035"
    if m == "Solid Corner":
        alpha = 1.0
    w_px = int(out_w * size_pct / 100.0)
    w_px = max(24, w_px - (w_px % 2))
    enable = f":enable='between(t,0,{min(max(1.0, clip_dur), 8.0):.2f})'" if m == "Standard Corner (First 8s)" else ""
    return w_px, xy, alpha, enable


def _ass_safe_text(value: str) -> str:
    clean = sfw_text(normalize_english_subtitle_text(value))
    return clean.replace("{", "(").replace("}", ")").replace("\\", "")


def write_creator_ass_file(
    cues: list[tuple],
    clip_duration: float,
    out_w: int,
    out_h: int,
    font_size: int,
    output_path: Path,
    accent_colour: str = "Creator Yellow",
) -> Path:
    accent = SUBTITLE_ACCENT_PALETTE.get(accent_colour, SUBTITLE_ACCENT_PALETTE["Creator Yellow"])
    if st.session_state.get("caption_hl_hex"):
        accent = hex_to_ass(st.session_state.get("caption_hl_hex"))
    box_look = str(st.session_state.get("caption_look", CAPTION_LOOKS[0])).startswith("Black Box")
    scale = max(0.75, min(2.0, float(out_h) / 1280.0))
    font_px = max(24, min(76, int(round(int(font_size) * scale))))

    # Caption position is independent from the hook banner position.
    cap_pos = str(style_val("caption_position"))
    if cap_pos.startswith("Auto"):
        cap_pos = "Top (under hook)" if box_look else "Bottom"
    align = {"Bottom": 2, "Middle": 5}.get(cap_pos, 8)
    if cap_pos == "Bottom":
        margin_v = max(58, int(round(out_h * (0.115 if out_h >= out_w else 0.075))))
    elif cap_pos == "Middle":
        margin_v = 0
    else:
        margin_v = int(round(out_h * (0.185 if out_h >= out_w else 0.10)))
        if str(style_val("hook_position")).startswith("Top"):
            hook_bottom = hook_metrics(out_w, out_h, 2)[3]
            margin_v = max(margin_v, int(hook_bottom + out_h * 0.02))  # never overlap the hook

    bold_flag = -1 if style_val("caption_bold") else 0
    txt_col = hex_to_ass(style_val("caption_text_hex"))
    box_col = hex_to_ass(style_val("caption_box_hex"), style_val("caption_box_opacity"))
    try:
        outline_px = max(0.0, min(10.0, float(style_val("caption_outline"))))
    except (TypeError, ValueError):
        outline_px = 3.2
    if box_look:
        style_line = (
            f"Style: Creator,Arial,{font_px},{txt_col},{txt_col},{box_col},{box_col},{bold_flag},0,0,0,100,100,0,0,3,"
            f"{max(8, int(font_px * 0.28))},0,{align},60,60,{margin_v},1"
        )
    else:
        # karaoke: Primary = highlight colour (spoken word), Secondary = normal text colour
        style_line = (
            f"Style: Creator,Arial,{font_px},{accent},{txt_col},&H00101010,&H64000000,{bold_flag},0,0,0,100,100,0,0,1,"
            f"{outline_px:.1f},1.4,{align},48,48,{margin_v},1"
        )
    header = f"""[Script Info]
Title: ClipStream Studio Creator Captions
ScriptType: v4.00+
WrapStyle: 2
ScaledBorderAndShadow: yes
PlayResX: {max(2, int(out_w))}
PlayResY: {max(2, int(out_h))}

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
{style_line}

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""

    def ass_time(seconds: float) -> str:
        cs = max(0, int(round(seconds * 100)))
        hh, rem = divmod(cs, 360000)
        mm, rem = divmod(rem, 6000)
        ss, cc = divmod(rem, 100)
        return f"{hh}:{mm:02d}:{ss:02d}.{cc:02d}"

    events = []
    for cue in (cues or [])[:120]:
        cue_start, cue_end, cue_text = cue[:3]
        start = max(0.0, min(float(clip_duration), float(cue_start)))
        end = max(start + 0.12, min(float(clip_duration), float(cue_end)))
        if end <= start:
            continue

        safe_text = _ass_safe_text(str(cue_text or "").replace("\\N", " "))
        if style_val("caption_uppercase"):
            safe_text = safe_text.upper()
        max_chars = max(16, min(30, int(out_w / max(1.0, font_px * 0.58))))
        wrapped_lines = wrap_text_lines(safe_text, max_chars=max_chars, max_lines=2)
        words_by_line = [line.split() for line in wrapped_lines if line.strip()]
        words = [word for line_words in words_by_line for word in line_words]
        if not words:
            continue

        weights = [max(1, len(re.sub(r"[^A-Za-z0-9]", "", word))) for word in words]
        total_weight = sum(weights) or len(words)
        supplied_word_durations = cue[3] if len(cue) > 3 and isinstance(cue[3], (list, tuple)) else None
        if supplied_word_durations and len(supplied_word_durations) == len(words):
            raw_cs = [max(1, int(round(float(d) * 100))) for d in supplied_word_durations]
            total_cs = max(len(words), int(round((end - start) * 100)))
            raw_sum = sum(raw_cs) or total_cs
            duration_values = [max(1, int(round(value * total_cs / raw_sum))) for value in raw_cs]
            duration_values[-1] = max(1, total_cs - sum(duration_values[:-1]))
        else:
            total_cs = max(len(words), int(round((end - start) * 100)))
            remaining = total_cs
            duration_values = []
            for idx, weight in enumerate(weights):
                if idx == len(words) - 1:
                    duration_cs = max(1, remaining)
                else:
                    duration_cs = max(1, int(round(total_cs * weight / total_weight)))
                    duration_cs = min(duration_cs, max(1, remaining - (len(words) - idx - 1)))
                remaining -= duration_cs
                duration_values.append(duration_cs)

        if box_look:
            karaoke_parts = list(words)
        else:
            karaoke_parts = [f"{{\\kf{duration_cs}}}{word}" for word, duration_cs in zip(words, duration_values)]
        karaoke_lines = []
        word_cursor = 0
        for line_words in words_by_line:
            line_count = len(line_words)
            karaoke_lines.append(" ".join(karaoke_parts[word_cursor:word_cursor + line_count]))
            word_cursor += line_count
        karaoke_text = r"\N".join(karaoke_lines)
        events.append(f"Dialogue: 0,{ass_time(start)},{ass_time(end)},Creator,,0,0,0,,{{\\an{align}\\q2}}{karaoke_text}")

    output_path.write_text(header + "\n".join(events) + "\n", encoding="utf-8")
    return output_path


def _drawtext_subtitle_filters(
    cues: list[tuple],
    clip_duration: float,
    out_h: int,
    caption_font_size: int,
    temp_files: list[Path],
    ascii_only: bool = False,
) -> list[str]:
    sys_font = find_system_font(bold=bool(style_val("caption_bold")))
    font_opt = f":fontfile='{sys_font}'" if sys_font else ""
    txt_col = hex_to_ff(style_val("caption_text_hex"))
    scale_ratio = max(0.8, float(out_h) / 1280.0)
    sub_px = max(22, min(54, int(round(int(caption_font_size) * scale_ratio))))
    bottom_margin = max(52, int(round(out_h * 0.115)))
    line_step = int(sub_px * 1.22)
    filters = []
    for cue in (cues or [])[:80]:
        c_start, c_end, c_text = cue[:3]
        c_a = max(0.0, min(clip_duration, float(c_start)))
        c_b = max(c_a + 0.15, min(clip_duration, float(c_end)))
        shown = sfw_text(" ".join(str(c_text).splitlines()))
        if style_val("caption_uppercase"):
            shown = shown.upper()
        lines_list = wrap_text_lines(shown, max_chars=26, max_lines=2, ascii_only=ascii_only)
        if not lines_list:
            continue
        base_y = out_h - bottom_margin - line_step * len(lines_list)
        for line_idx, line in enumerate(lines_list):
            text_path = WORK_DIR / f"caption_fallback_{next(tempfile._get_candidate_names())}.txt"
            text_path.write_text(line, encoding="utf-8")
            temp_files.append(text_path)
            escaped = escape_ffmpeg_path(text_path)
            y_pos = max(24, base_y + line_idx * line_step)
            filters.append(
                f"drawtext=textfile='{escaped}'{font_opt}:fontcolor={txt_col}:fontsize={sub_px}:"
                f"x=max(24\\,(w-text_w)/2):y={y_pos}:"
                f"borderw=4:bordercolor=black@0.98:shadowcolor=black@0.75:shadowx=2:shadowy=2:"
                f"enable='between(t,{c_a:.2f},{c_b:.2f})'"
            )
    return filters


def ui_fragment(func):
    """Changing a control inside this section reruns only the section; settings are still auto-saved."""
    if not hasattr(st, "fragment"):
        return func

    @functools.wraps(func)
    def body(*args, **kwargs):
        func(*args, **kwargs)
        auto = globals().get("autosave_workspace")
        if auto:
            auto()

    return st.fragment(body)


# ----------------------------- SHARED FFMPEG BUILDERS -----------------------------
def logo_filter_parts(base_label: str, logo_idx: int, out_label: str, out_w: int, mode: str, clip_dur: float) -> list[str]:
    """The only place a logo overlay is built (new renders and finished clips)."""
    lw, lxy, lalpha, lena = logo_geometry(out_w, mode, st.session_state.get("logo_position", LOGO_POSITIONS[0]), clip_dur)
    return [
        f"[{logo_idx}:v]scale={lw}:-1:flags=lanczos,format=rgba,colorchannelmixer=aa={lalpha:.2f}[logo]",
        f"[{base_label}][logo]overlay={lxy}:format=auto{lena}[{out_label}]",
    ]


def encode_filtered_clip(src: str, out: Path, *, vf: str | None = None, graph: str | None = None,
                         extra_inputs: tuple = (), crf: int = 21, preset: str = "veryfast",
                         timeout: int = 1800) -> tuple[bool, str]:
    """Re-encode a finished clip with a video filter. Audio is copied, or converted to AAC if copying fails.
    A failed attempt never leaves a partial file behind."""
    cmd = ["ffmpeg", "-y", "-i", src]
    for extra in extra_inputs:
        cmd += ["-i", str(extra)]
    if graph:
        cmd += ["-filter_complex", graph, "-map", "[vout]"]
    else:
        cmd += ["-vf", vf or "null", "-map", "0:v:0"]
    cmd += ["-map", "0:a?", "-c:v", "libx264", "-preset", preset, "-crf", str(crf), "-pix_fmt", "yuv420p"]
    err = ""
    for audio in (["-c:a", "copy"], ["-c:a", "aac", "-b:a", "128k"]):
        try:
            res = run_cmd([*cmd, *audio, "-movflags", "+faststart", str(out)], timeout=timeout)
        except Exception as exc:
            out.unlink(missing_ok=True)
            return False, str(exc)
        if res.returncode == 0 and out.exists() and out.stat().st_size > 0:
            return True, ""
        out.unlink(missing_ok=True)
        err = (res.stderr or "")[-1500:]
    return False, err or "FFmpeg failed."


def append_overlays_and_subs(
    graph: list[str],
    current_label: str,
    clip_duration: float,
    out_w: int,
    out_h: int,
    logo: str | None,
    logo_input_idx: int | None,
    cues: list[tuple] | None,
    hook_banner_text: str,
    hook_banner_duration: float,
    caption_font_size: int,
    srt_output_path: str | None,
    temp_text_files: list[Path],
    ascii_only: bool = False,
    use_ass: bool = True,
    subtitle_accent_colour: str = "Creator Yellow",
    logo_watermark_mode: str = "Standard Corner (Subtle)",
    hook_fade: bool | None = None,
    text_wm: bool = True,
) -> tuple[str, str | None]:
    current = current_label
    srt_file: Path | None = None

    # ---- hook banner: uses ONLY the hook_* settings (never the caption look) ----
    hook_src = sfw_text(str(hook_banner_text or ""))
    if style_val("hook_uppercase"):
        hook_src = hook_src.upper()
    hook_px0 = hook_metrics(out_w, out_h)[0]
    hook_chars = max(12, min(30, int(out_w / (hook_px0 * 0.62)) - 2))
    hook_lines = wrap_text_lines(hook_src, max_chars=hook_chars, max_lines=2, ascii_only=ascii_only)
    if hook_lines:
        hook_px, hook_step, top_y, _ = hook_metrics(out_w, out_h, len(hook_lines))
        hook_font = find_system_font(bold=bool(style_val("hook_bold")))
        hook_font_opt = f":fontfile='{hook_font}'" if hook_font else ""
        active_end = min(clip_duration, max(1.0, float(hook_banner_duration)))
        use_fade = bool(style_val("hook_fade")) if hook_fade is None else bool(hook_fade)
        fade_opt = f":alpha='clip(min(t/0.35,({active_end:.2f}-t)/0.35),0,1)'" if use_fade else ""
        box_op = max(0, min(100, int(style_val("hook_box_opacity")))) / 100.0
        text_col = hex_to_ff(style_val("hook_text_hex"))
        box_col = hex_to_ff(style_val("hook_box_hex"))
        box_pad = max(8, int(hook_px * 0.28))
        hook_filters: list[str] = []

        for h_i, h_line in enumerate(hook_lines):
            hook_txt_path = WORK_DIR / f"hook_{next(tempfile._get_candidate_names())}.txt"
            hook_txt_path.write_text(h_line, encoding="utf-8")
            temp_text_files.append(hook_txt_path)
            hook_file_esc = escape_ffmpeg_path(hook_txt_path)
            y_hook = top_y + (h_i * hook_step)
            hook_filters.append(
                f"drawtext=textfile='{hook_file_esc}'{hook_font_opt}:fontcolor={text_col}:fontsize={hook_px}:"
                f"x=max(24\\,(w-text_w)/2):y={y_hook}:"
                f"box=1:boxcolor={box_col}@{box_op:.2f}:boxborderw={box_pad}:"
                f"enable='between(t,0,{active_end:.2f})'{fade_opt}"
            )

        graph.append(f"[{current}]{','.join(hook_filters)}[vhook]")
        current = "vhook"

    if logo and Path(logo).exists() and logo_input_idx is not None:
        graph += logo_filter_parts(current, logo_input_idx, "vlogo", out_w, logo_watermark_mode, clip_duration)
        current = "vlogo"

    _wm_f = text_watermark_filter(out_w, out_h, temp_text_files) if text_wm else None
    if _wm_f:
        graph.append(f"[{current}]{_wm_f}[vwm]")
        current = "vwm"

    if cues:
        if srt_output_path:
            srt_file = write_srt_file(cues, clip_duration, Path(srt_output_path))

        if use_ass:
            ass_path = WORK_DIR / f"captions_{next(tempfile._get_candidate_names())}.ass"
            write_creator_ass_file(
                cues=cues,
                clip_duration=clip_duration,
                out_w=out_w,
                out_h=out_h,
                font_size=caption_font_size,
                output_path=ass_path,
                accent_colour=subtitle_accent_colour,
            )
            temp_text_files.append(ass_path)
            ass_escaped = escape_ffmpeg_path(ass_path)
            graph.append(f"[{current}]subtitles=filename='{ass_escaped}'[vsub]")
            current = "vsub"
        else:
            sub_filters = _drawtext_subtitle_filters(
                cues, clip_duration, out_h, caption_font_size, temp_text_files, ascii_only=ascii_only
            )
            if sub_filters:
                graph.append(f"[{current}]{','.join(sub_filters)}[vsub]")
                current = "vsub"

    return current, (str(srt_file) if srt_file and srt_file.exists() else None)


def build_audio_stage(
    graph: list[str],
    inputs: list[str],
    input_spec: str,
    clip_duration: float,
    mute_original: bool = False,
    voiceover_path: str | None = None,
    normalize_audio: bool = False,
    vo_input_idx: int | None = None,
    orig_volume: float = 1.0,
    vo_volume: float = 1.15,
    source_has_audio: bool = True,
) -> tuple[str, bool]:
    # "0:a?" is only valid for -map, never inside a filter graph label.
    input_spec = str(input_spec).rstrip("?")
    if not source_has_audio:
        mute_original = True
    has_vo = bool(voiceover_path and Path(voiceover_path).exists())
    if has_vo and vo_input_idx is None:
        vo_input_idx = sum(1 for i in range(0, len(inputs) - 1, 2) if inputs[i] == "-i")
        inputs += ["-i", str(voiceover_path)]

    safe_orig_vol = max(0.0, min(2.5, float(orig_volume if orig_volume is not None else 1.0)))
    safe_vo_vol = max(0.1, min(2.5, float(vo_volume if vo_volume is not None else 1.15)))

    if mute_original:
        if has_vo and vo_input_idx is not None:
            graph.append(
                f"[{vo_input_idx}:a]atrim=0:{clip_duration:.2f},asetpts=PTS-STARTPTS,"
                f"aformat=sample_fmts=fltp:sample_rates=44100:channel_layouts=stereo,volume={safe_vo_vol:.2f}[aout]"
            )
            return "[aout]", True
        graph.append(f"anullsrc=r=44100:cl=stereo:d={clip_duration:.2f}[aout]")
        return "[aout]", True

    if has_vo and vo_input_idx is not None:
        mix_orig_vol = min(safe_orig_vol, 0.35) if safe_orig_vol >= 0.8 else safe_orig_vol
        graph.append(
            f"[{input_spec}]aformat=sample_fmts=fltp:sample_rates=44100:channel_layouts=stereo,volume={mix_orig_vol:.2f}[orig_a];"
            f"[{vo_input_idx}:a]atrim=0:{clip_duration:.2f},asetpts=PTS-STARTPTS,"
            f"aformat=sample_fmts=fltp:sample_rates=44100:channel_layouts=stereo,volume={safe_vo_vol:.2f}[vo_a];"
            f"[orig_a][vo_a]amix=inputs=2:duration=first:dropout_transition=2"
            + (",loudnorm=I=-14:TP=-1.5:LRA=11,aresample=44100" if normalize_audio else "") + "[aout]"
        )
        return "[aout]", True

    if normalize_audio:
        graph.append(
            f"[{input_spec}]aformat=sample_fmts=fltp:sample_rates=44100:channel_layouts=stereo,"
            f"volume={safe_orig_vol:.2f},loudnorm=I=-14:TP=-1.5:LRA=11,aresample=44100[aout]"
        )
        return "[aout]", True

    if abs(safe_orig_vol - 1.0) > 0.02:
        graph.append(
            f"[{input_spec}]aformat=sample_fmts=fltp:sample_rates=44100:channel_layouts=stereo,"
            f"volume={safe_orig_vol:.2f}[aout]"
        )
        return "[aout]", True

    return "", False


def render_video(
    source: str,
    output: str,
    start: float,
    end: float,
    aspect: str,
    resolution: str,
    crf: int,
    logo: str | None = None,
    cues: list[tuple] | None = None,
    hook_banner_text: str = "",
    hook_banner_duration: float = 8.0,
    src_w: int = 1280,
    src_h: int = 720,
    caption_font_size: int = 28,
    encode_preset: str = "ultrafast",
    normalize_audio: bool = False,
    clip_index: int = 0,
    srt_output_path: str | None = None,
    fit_mode: str = "Fit All (Full Frame + Ambient Blur)",
    mute_original: bool = False,
    voiceover_path: str | None = None,
    subtitle_accent_colour: str = "Creator Yellow",
    logo_watermark_mode: str = "Standard Corner (Subtle)",
    orig_volume: float = 1.0,
    vo_volume: float = 1.15,
) -> str | None:
    if not source or not Path(source).exists():
        raise RuntimeError("Source video file is missing.")
    ensure_space(300)

    clip_duration = max(0.5, round(float(end) - float(start), 1))
    out_w, out_h = resolve_target_dimensions(aspect, resolution, src_w, src_h)
    try:
        src_has_audio = bool(probe_video(source).get("has_audio", True))
    except Exception:
        src_has_audio = True

    for ass_mode in (True, False):
        ascii_flag = not ass_mode
        _stage, _cinfo = build_clean_frame_stage("0:v", "vstage", out_w, out_h, aspect, fit_mode, source, start, end, src_w, src_h)
        graph: list[str] = [_stage]
        inputs: list[str] = ["-ss", str(round(float(start), 2)), "-i", source]
        next_idx = 1
        has_logo = bool(logo and Path(logo).exists())
        logo_idx: int | None = None
        if has_logo:
            logo_idx = next_idx
            next_idx += 1
            inputs += ["-i", str(logo)]

        has_vo = bool(voiceover_path and Path(voiceover_path).exists())
        vo_idx: int | None = None
        if has_vo:
            vo_idx = next_idx
            next_idx += 1
            inputs += ["-i", str(voiceover_path)]

        temp_text_files: list[Path] = []
        try:
            current, saved_srt = append_overlays_and_subs(
                graph=graph,
                current_label="vstage",
                clip_duration=clip_duration,
                out_w=out_w,
                out_h=out_h,
                logo=logo,
                logo_input_idx=logo_idx,
                cues=cues,
                hook_banner_text=hook_banner_text,
                hook_banner_duration=hook_banner_duration,
                caption_font_size=caption_font_size,
                srt_output_path=srt_output_path,
                temp_text_files=temp_text_files,
                ascii_only=ascii_flag,
                use_ass=ass_mode,
                subtitle_accent_colour=subtitle_accent_colour,
                logo_watermark_mode=logo_watermark_mode,
            )

            a_label, custom_audio = build_audio_stage(
                graph=graph,
                inputs=inputs,
                input_spec="0:a",
                source_has_audio=src_has_audio,
                clip_duration=clip_duration,
                mute_original=mute_original,
                voiceover_path=voiceover_path,
                normalize_audio=normalize_audio,
                vo_input_idx=vo_idx,
                orig_volume=orig_volume,
                vo_volume=vo_volume,
            )

            args = ["ffmpeg", "-y", *inputs, "-filter_complex", ";".join(graph), "-map", f"[{current}]"]
            args += ["-map", a_label] if custom_audio else ["-map", "0:a?"]
            args += [
                "-t", str(clip_duration),
                "-c:v", "libx264",
                "-preset", encode_preset,
                "-crf", str(int(crf)),
                "-pix_fmt", "yuv420p",
                "-c:a", "aac",
                "-b:a", "128k",
                "-movflags", "+faststart",
                output,
            ]
            p = run_cmd(args, timeout=1800)
            if p.returncode == 0 and Path(output).exists() and Path(output).stat().st_size > 0:
                return saved_srt
            if ascii_flag:
                raise RuntimeError(p.stderr[-2500:] or "FFmpeg render failed.")
        finally:
            for tf in temp_text_files:
                tf.unlink(missing_ok=True)
            gc.collect()

    return None


def _guard_moments(moments: list[dict], default_source: str | None) -> None:
    """Last line of defence before FFmpeg runs: a clip may never repeat or overlap its own footage."""
    seen: list[tuple[str, float, float]] = []
    for m in moments:
        msrc = str(m.get("source") or default_source or "")
        try:
            a, b = float(m["start"]), float(m["end"])
        except (KeyError, TypeError, ValueError):
            raise RuntimeError("A segment has no valid start/end time.")
        if b - a < 0.5:
            raise RuntimeError(f"A segment ({a:.1f}s-{b:.1f}s) is shorter than half a second.")
        for s2, a2, b2 in seen:
            if s2 == msrc and a < b2 - EPS_S and b > a2 + EPS_S:
                raise RuntimeError(
                    f"Segments {a:.1f}-{b:.1f}s and {a2:.1f}-{b2:.1f}s overlap, so the clip would repeat footage. "
                    "Pick different spots and try again.")
        seen.append((msrc, a, b))
    free = free_disk_mb()
    if 0 <= free < 250:
        raise RuntimeError(f"Only {free:.0f} MB of disk space is free. Delete old clips or use Clean temp files, then try again.")


def render_stitched_clip(
    source: str,
    output: str,
    moments: list[dict],
    aspect: str,
    resolution: str,
    crf: int,
    logo: str | None = None,
    cues: list[tuple] | None = None,
    hook_banner_text: str = "",
    hook_banner_duration: float = 8.0,
    src_w: int = 1280,
    src_h: int = 720,
    caption_font_size: int = 28,
    encode_preset: str = "ultrafast",
    srt_output_path: str | None = None,
    fit_mode: str = "Fit All (Full Frame + Ambient Blur)",
    mute_original: bool = False,
    voiceover_path: str | None = None,
    subtitle_accent_colour: str = "Creator Yellow",
    logo_watermark_mode: str = "Standard Corner (Subtle)",
    orig_volume: float = 1.0,
    vo_volume: float = 1.15,
    status_cb=None,
    clean_output_path: str | None = None,
) -> str | None:
    """Stitch moments into one clip. Each moment may carry its own "source" file,
    so one clip can mix footage from up to 3 different videos."""
    if not moments:
        raise RuntimeError("No peak moments selected to stitch.")
    _guard_moments(moments, source)
    ensure_space(300)
    for m in moments:
        msrc = m.get("source") or source
        if not msrc or not Path(msrc).exists():
            raise RuntimeError(f"Source video file is missing: {Path(str(msrc)).name if msrc else 'unknown'}")

    out_w, out_h = resolve_target_dimensions(aspect, resolution, src_w, src_h)
    audio_cache: dict[str, bool] = {}
    dims_cache: dict[str, tuple[int, int]] = {}

    def dims_for(path: str) -> tuple[int, int]:
        if path not in dims_cache:
            try:
                pi = probe_video(path)
                dims_cache[path] = (int(pi.get("width") or src_w), int(pi.get("height") or src_h))
            except Exception:
                dims_cache[path] = (int(src_w or 1280), int(src_h or 720))
        return dims_cache[path]

    def has_audio_for(path: str) -> bool:
        if path not in audio_cache:
            try:
                audio_cache[path] = bool(probe_video(path).get("has_audio", True))
            except Exception:
                audio_cache[path] = True
        return audio_cache[path]

    ws_dir = workspace_dir(st.session_state.get("workspace_key", "default"))
    clean_notes: list[str] = []
    seg_files: list[Path] = []
    concat_list_path = ws_dir / f"concat_{next(tempfile._get_candidate_names())}.txt"
    joined_raw_path = ws_dir / f"joined_{next(tempfile._get_candidate_names())}.mp4"
    total_dur = 0.0

    try:
        for idx, m in enumerate(moments):
            m_src = str(m.get("source") or source)
            src_has_audio = has_audio_for(m_src)
            s_v = round(max(0.0, float(m["start"])), 2)
            e_v = round(max(s_v + 0.5, float(m["end"])), 2)
            try:
                src_len = float(probe_video(m_src).get("duration") or 0.0)
            except Exception:
                src_len = 0.0
            if src_len > 1.0 and e_v > src_len:          # never ask FFmpeg for footage past the end of the file
                e_v = round(src_len, 2)
                if e_v - s_v < 0.5:
                    s_v = max(0.0, round(e_v - 0.5, 2))
            seg_d = round(e_v - s_v, 2)
            total_dur = round(total_dur + seg_d, 2)
            if status_cb:
                status_cb(f"Segment {idx + 1}/{len(moments)} · {Path(m_src).name[:18]} ({s_v:.1f}s–{e_v:.1f}s)...")

            cover_f = src_hook_cover_filter("0:v", "vcov", *dims_for(m_src))
            in_lbl = "vcov" if cover_f else "0:v"

            def _seg_vf(box_arg="auto", fit_override=None, _in=in_lbl, _cf=cover_f, _ms=m_src, _s=s_v, _e=e_v):
                stage, binfo = build_clean_frame_stage(_in, "vseg", out_w, out_h, aspect, fit_mode, _ms, _s, _e,
                                                       *dims_for(_ms), box=box_arg, fit_override=fit_override)
                return ((_cf + ";") if _cf else "") + stage, binfo

            def _encode_seg(vf_seg: str, _ms=m_src, _s=s_v, _d=seg_d, _sa=src_has_audio) -> Path:
                seg_p = ws_dir / f"seg_{idx}_{next(tempfile._get_candidate_names())}.mp4"
                af_seg = (
                    f"anullsrc=r=44100:cl=stereo:d={_d:.2f},aformat=sample_fmts=fltp:sample_rates=44100:channel_layouts=stereo[aseg]"
                    if (mute_original or not _sa)
                    else f"[0:a]aformat=sample_fmts=fltp:sample_rates=44100:channel_layouts=stereo,apad=pad_dur={_d:.2f},atrim=0:{_d:.2f},asetpts=PTS-STARTPTS[aseg]"
                )
                tail = ["-map", "[vseg]", "-map", "[aseg]", "-t", str(_d), "-c:v", "libx264", "-preset", "ultrafast",
                        "-crf", "18", "-pix_fmt", "yuv420p", "-r", "30", "-c:a", "aac", "-b:a", "128k",
                        "-movflags", "+faststart", str(seg_p)]
                r1 = run_cmd(["ffmpeg", "-y", "-ss", str(_s), "-t", str(_d), "-i", _ms, "-filter_complex", f"{vf_seg};{af_seg}"] + tail, timeout=1200)
                if r1.returncode != 0 or not seg_p.exists() or seg_p.stat().st_size == 0:
                    no_aud = (f"{vf_seg};anullsrc=r=44100:cl=stereo:d={_d:.2f},"
                              "aformat=sample_fmts=fltp:sample_rates=44100:channel_layouts=stereo[aseg]")
                    r2 = run_cmd(["ffmpeg", "-y", "-ss", str(_s), "-t", str(_d), "-i", _ms, "-filter_complex", no_aud] + tail, timeout=1200)
                    if r2.returncode != 0 or not seg_p.exists() or seg_p.stat().st_size == 0:
                        raise RuntimeError(r2.stderr[-1800:] or r1.stderr[-1800:] or f"Failed segment {idx + 1}.")
                return seg_p

            vf_first, binfo = _seg_vf()
            if binfo.get("reframe_note"):
                clean_notes.append(f"Segment {idx + 1}: {binfo['reframe_note']}")
            seg_out = _encode_seg(vf_first)
            if binfo.get("box"):
                bw, bh = binfo["box"][0], binfo["box"][1]
                clean_notes.append(f"Segment {idx + 1}: black bars trimmed (picture is {bw}×{bh}).")
            # quality check on the finished segment: black still showing? then fix it properly
            if (auto_clean_enabled() and not cover_f and aspect != "Keep original"
                    and binfo.get("fit") in (SMART_FIT, FILL_FIT, SMART_CROP, MANUAL_CROP)):
                try:
                    bad = output_has_black_bars(str(seg_out))
                except Exception:
                    bad = False
                if bad:
                    box2 = detect_content_box(m_src, s_v, e_v, n=9, use_cache=False)
                    if box2 and box2 != binfo.get("box"):
                        vf_b, binfo = _seg_vf(box_arg=box2)
                        seg_new = _encode_seg(vf_b)
                        seg_out.unlink(missing_ok=True)
                        seg_out = seg_new
                        clean_notes.append(f"Segment {idx + 1}: black bars found after the cut, re-detected and trimmed.")
                        try:
                            bad = output_has_black_bars(str(seg_out))
                        except Exception:
                            bad = False
                    if bad and binfo.get("box"):
                        vf_c, binfo = _seg_vf(box_arg=binfo["box"], fit_override=AMBIENT_FIT)
                        seg_new = _encode_seg(vf_c)
                        seg_out.unlink(missing_ok=True)
                        seg_out = seg_new
                        clean_notes.append(f"Segment {idx + 1}: reshaped with a soft blurred background so no black shows.")
            seg_files.append(seg_out)

        st.session_state["_clean_notes"] = list(clean_notes)
        if status_cb:
            status_cb("Joining stitched segments...")
        list_lines = [f"file '{sf.resolve().as_posix().replace(chr(39), chr(39)+chr(92)+chr(39)+chr(39))}'" for sf in seg_files]
        concat_list_path.write_text("\n".join(list_lines) + "\n", encoding="utf-8")

        join_res = run_cmd([
            "ffmpeg", "-y", "-f", "concat", "-safe", "0", "-fflags", "+genpts",
            "-i", str(concat_list_path),
            "-c:v", "copy", "-c:a", "aac", "-b:a", "128k",
            "-movflags", "+faststart", str(joined_raw_path),
        ], timeout=300)
        if join_res.returncode != 0 or not joined_raw_path.exists():
            join_res = run_cmd([
                "ffmpeg", "-y", "-f", "concat", "-safe", "0", "-fflags", "+genpts",
                "-i", str(concat_list_path),
                "-c:v", "libx264", "-preset", encode_preset, "-crf", str(int(crf)),
                "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "128k",
                "-movflags", "+faststart", str(joined_raw_path),
            ], timeout=450)
            if join_res.returncode != 0 or not joined_raw_path.exists():
                raise RuntimeError(join_res.stderr[-1800:] or "Failed joining stitched segments.")

        has_vo = bool(voiceover_path and Path(voiceover_path).exists())
        has_logo = bool(logo and Path(logo).exists())
        needs_overlay_pass = bool(
            hook_banner_text.strip()
            or cues
            or has_logo
            or mute_original
            or has_vo
            or wm_active()
            or abs(float(orig_volume or 1.0) - 1.0) > 0.02
        )

        if clean_output_path:
            try:
                shutil.copy2(joined_raw_path, clean_output_path)
            except Exception:
                pass

        if not needs_overlay_pass:
            shutil.move(str(joined_raw_path), output)
            return None

        if status_cb:
            status_cb("Applying hook, logo, subtitles & audio...")

        for ass_mode in (True, False):
            ascii_flag = not ass_mode
            graph: list[str] = ["[0:v]setsar=1[vbase]"]
            inputs: list[str] = ["-i", str(joined_raw_path)]
            next_idx = 1
            logo_idx: int | None = None
            if has_logo:
                logo_idx = next_idx
                next_idx += 1
                inputs += ["-i", str(logo)]
            vo_idx: int | None = None
            if has_vo:
                vo_idx = next_idx
                next_idx += 1
                inputs += ["-i", str(voiceover_path)]

            temp_text_files: list[Path] = []
            try:
                current, saved_srt = append_overlays_and_subs(
                    graph=graph,
                    current_label="vbase",
                    clip_duration=max(0.5, total_dur),
                    out_w=out_w,
                    out_h=out_h,
                    logo=logo,
                    logo_input_idx=logo_idx,
                    cues=cues,
                    hook_banner_text=hook_banner_text,
                    hook_banner_duration=hook_banner_duration,
                    caption_font_size=caption_font_size,
                    srt_output_path=srt_output_path,
                    temp_text_files=temp_text_files,
                    ascii_only=ascii_flag,
                    use_ass=ass_mode,
                    subtitle_accent_colour=subtitle_accent_colour,
                    logo_watermark_mode=logo_watermark_mode,
                )
                a_label, custom_audio = build_audio_stage(
                    graph=graph,
                    inputs=inputs,
                    input_spec="0:a",
                    clip_duration=max(0.5, total_dur),
                    mute_original=mute_original,
                    voiceover_path=voiceover_path,
                    normalize_audio=False,
                    vo_input_idx=vo_idx,
                    orig_volume=orig_volume,
                    vo_volume=vo_volume,
                )
                cmd = ["ffmpeg", "-y", *inputs, "-filter_complex", ";".join(graph), "-map", f"[{current}]"]
                cmd += ["-map", a_label] if custom_audio else ["-map", "0:a?"]
                cmd += [
                    "-c:v", "libx264", "-preset", encode_preset, "-crf", str(int(crf)),
                    "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "128k",
                    "-movflags", "+faststart", output,
                ]
                p = run_cmd(cmd, timeout=1800)
                if p.returncode == 0 and Path(output).exists() and Path(output).stat().st_size > 0:
                    return saved_srt
                if ascii_flag:
                    raise RuntimeError(p.stderr[-2000:] or "Final overlay pass failed.")
            finally:
                for tf in temp_text_files:
                    tf.unlink(missing_ok=True)
        return None
    finally:
        for sf in seg_files:
            sf.unlink(missing_ok=True)
        concat_list_path.unlink(missing_ok=True)
        joined_raw_path.unlink(missing_ok=True)
        gc.collect()


def apply_logo_to_clip(
    clip_rec: dict,
    logo_path: str | None,
    logo_watermark_mode: str = "Standard Corner (Subtle)",
) -> tuple[dict, str]:
    """Kept for existing callers; uses the same logo stamp as everything else."""
    mode = logo_watermark_mode if logo_watermark_mode in LOGO_WATERMARK_MODES else "Standard Corner (Subtle)"
    updated, msg = stamp_logo_onto_existing_clip(clip_rec, logo_path, mode)
    if updated is not clip_rec:
        updated["meta"]["logo_applied"] = True
    return updated, msg


def burn_subtitles_into_clip(
    clip_rec: dict,
    transcript: dict | None,
    caption_font_size: int = 28,
    subtitle_accent_colour: str = "Creator Yellow",
    supplied_cues: list | None = None,
    force_reburn: bool = False,
) -> tuple[dict, str]:
    src_p = clip_rec.get("path") or ""
    if not src_p or not Path(src_p).exists():
        return clip_rec, "Skipped (clip video file not found)."
    if not ffmpeg_ready():
        return clip_rec, "Skipped (FFmpeg not available)."

    c_meta = dict(clip_rec.get("meta") or {})
    if c_meta.get("subtitles_burned_en") and not force_reburn:
        return clip_rec, "Subtitles are already burned into this clip."

    try:
        info = probe_video(src_p)
        clip_dur = max(0.8, float(info.get("duration") or max(0.8, float(clip_rec.get("end", 15)) - float(clip_rec.get("start", 0)))))
        w_px = max(2, int(info.get("width", 0) or 720))
        h_px = max(2, int(info.get("height", 0) or 1280))
    except Exception:
        clip_dur = max(0.8, round(float(clip_rec.get("end", 15)) - float(clip_rec.get("start", 0)), 1))
        w_px, h_px = 720, 1280

    moments = c_meta.get("moments") or []
    wrap_chars = 28 if h_px >= w_px else 38
    fallback_bits = [
        c_meta.get("transcript_excerpt") or "",
        " ".join(str(m.get("text") or "") for m in moments),
        c_meta.get("hook") or "",
        clip_rec.get("caption") or "",
        clip_rec.get("name") or "English subtitle highlight",
    ]
    fallback_txt = next((normalize_english_subtitle_text(b) for b in fallback_bits if normalize_english_subtitle_text(b)), "English highlight clip")

    if supplied_cues is not None:
        cues = [(max(0.0, float(c[0])), min(clip_dur, float(c[1])), str(c[2])) for c in supplied_cues if float(c[1]) > float(c[0]) and float(c[0]) < clip_dur and float(c[1]) > 0]
    elif moments:
        cues = build_stitched_caption_cues(
            transcript=transcript, moments=moments, max_chars=wrap_chars,
            fallback_text=fallback_txt, clip_duration=clip_dur,
            transcripts=all_transcripts(),
        )
    else:
        source_offset = float(c_meta.get("source_offset", 0.0) or 0.0)
        clip_start = float(clip_rec.get("start", 0.0) or 0.0) + source_offset
        cues = build_caption_cues(
            transcript=transcript, start=clip_start, end=clip_start + clip_dur,
            fallback_text=fallback_txt, max_chars=wrap_chars,
        )

    if not cues:
        cues = [(0.0, round(clip_dur, 2), wrap_caption_lines(fallback_txt, max_chars=wrap_chars, max_lines=2))]

    ws_dir = workspace_dir(st.session_state.get("workspace_key", "default"))
    stem = f"{safe_name(Path(src_p).stem)}_creator_sub_{next(tempfile._get_candidate_names())}"
    out_mp4 = ws_dir / f"{stem}.mp4"
    out_srt = ws_dir / f"{stem}.srt"
    out_ass = ws_dir / f"{stem}.ass"
    write_srt_file(cues, clip_dur, out_srt)

    updated = dict(clip_rec)
    updated_meta = dict(c_meta)
    for ass_mode in (True, False):
        temp_files: list[Path] = []
        try:
            if ass_mode:
                write_creator_ass_file(cues, clip_dur, w_px, h_px, caption_font_size, out_ass, subtitle_accent_colour)
                vf = f"subtitles=filename='{escape_ffmpeg_path(out_ass)}'"
            else:
                fallback_filters = _drawtext_subtitle_filters(cues, clip_dur, h_px, caption_font_size, temp_files, ascii_only=True)
                if not fallback_filters:
                    return clip_rec, "No readable subtitle cues were available."
                vf = ",".join(fallback_filters)

            cmd = [
                "ffmpeg", "-y", "-i", src_p, "-vf", vf,
                "-c:v", "libx264", "-preset", "veryfast", "-crf", "21",
                "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "128k",
                "-movflags", "+faststart", str(out_mp4),
            ]
            res = run_cmd(cmd, timeout=600)
            if res.returncode == 0 and out_mp4.exists() and out_mp4.stat().st_size > 0:
                updated["path"] = str(out_mp4)
                updated["srt_path"] = str(out_srt)
                updated["ass_path"] = str(out_ass) if ass_mode else None
                updated_meta["subtitles_burned_en"] = True
                updated_meta["subtitle_style"] = "Creator Bold / Word Highlight" if ass_mode else "Creator Bold / Compatibility Fallback"
                updated["meta"] = updated_meta
                return updated, f"Burned {len(cues)} timed subtitle cue(s) with {updated_meta['subtitle_style']}."
            if not ass_mode:
                return clip_rec, (res.stderr[-1600:] or "Subtitle burn-in failed; original clip was kept safe.")
        except Exception as exc:
            if not ass_mode:
                return clip_rec, f"Subtitle burn-in failed; original clip was kept safe: {exc}"
        finally:
            for tf in temp_files:
                tf.unlink(missing_ok=True)
            gc.collect()

    return clip_rec, "Could not burn subtitles—original clip was kept safe."


# ----------------------------- CANDIDATE PLANNING ----------------------
def _mix_slots() -> list[dict]:
    """Slots that take part in auto-clipping (all loaded videos, or only the active one)."""
    sync_legacy_keys_to_active_video()
    slots = [s for s in (st.session_state.get("source_videos") or []) if s.get("path")]
    if not bool(st.session_state.get("mix_all_videos", True)) and slots:
        idx = max(0, min(len(slots) - 1, int(st.session_state.get("active_video_idx", 0) or 0)))
        slots = [slots[idx]]
    return slots


def loaded_total_duration() -> float:
    total = 0.0
    for s in _mix_slots():
        try:
            d_s = float((s.get("info") or {}).get("duration") or 0)
            total += max(0.0, d_s - src_hook_skip_seconds(d_s))
        except (TypeError, ValueError):
            pass
    return total


def _plan_key() -> str:
    ss = st.session_state
    paths = "|".join(str(s.get("path")) for s in _mix_slots())
    return (
        f"{round(_clamp_secs(ss.get('auto_clip_seconds'), 30.0), 2)}#"
        f"{int(ss.get('auto_clip_count') or 2)}#{int(ss.get('moments_per_clip') or 0)}#"
        f"{ss.get('moment_order')}#{bool(ss.get('mix_all_videos', True))}#"
        f"{bool(ss.get('allow_overlap_windows', False))}#{bool(ss.get('smart_cuts', True))}#"
        f"{bool(ss.get('src_hook_remove', True))}#{ss.get('src_hook_skip_s')}#{own_hook_text()}#{paths}"
    )


def _gather_sources() -> list[dict]:
    out: list[dict] = []
    for sl in _mix_slots():
        p = sl.get("path")
        if not p or not Path(p).exists():
            continue
        info = sl.get("info") or {}
        dur = float(info.get("duration") or 0)
        if dur <= 0:
            try:
                info = probe_video(p)
                dur = float(info.get("duration") or 0)
            except Exception:
                continue
        if dur < 0.8:
            continue
        has_audio = bool(info.get("has_audio", True))
        try:
            energy = compute_energy_profile(p, dur, has_audio)
        except Exception:
            energy = None
        try:
            motion = compute_motion_profile(p, dur)
        except Exception:
            motion = None
        out.append({
            "path": p,
            "name": sl.get("name") or Path(p).name,
            "duration": _floor1(dur),
            "min_start": src_hook_skip_seconds(dur),
            "energy": energy,
            "motion": motion,
            "transcript": sl.get("transcript"),
            "has_audio": has_audio,
        })
    return out


# ======================= FOOTAGE LEDGER (what was used, across clips, regeneration and reloads) =======================
# Source of truth = every rendered clip's recorded moments, plus the saved "used spots" list. Rebuilt from the clips on every
# plan and every workspace reload, so nothing is lost when a workspace is reopened. Only "Reset used spots", Re-clip Fresh and
# Start New Job free footage again.
def _slot_maps():
    slots = [s for s in (st.session_state.get("source_videos") or []) if s.get("path")]
    by_path = {s["path"]: s for s in slots}
    by_name: dict[str, str] = {}
    by_file: dict[str, str] = {}
    for s in slots:
        by_name.setdefault(str(s.get("name") or ""), s["path"])
        by_file.setdefault(Path(str(s["path"])).name, s["path"])
    return by_path, by_name, by_file


def _resolve_source_key(path, name, maps) -> str | None:
    """Map a recorded source (path or display name) to the path of the video that is loaded now."""
    by_path, by_name, by_file = maps
    if path and path in by_path:
        return path
    if path and Path(str(path)).name in by_file:
        return by_file[Path(str(path)).name]
    if name and str(name) in by_name:
        return by_name[str(name)]
    return str(path) if path else None


def clip_footage(cl: dict, maps=None) -> list[tuple[str, float, float, str]]:
    """(source path, start, end, spoken text) for every piece of source footage a rendered clip is made of."""
    maps = maps or _slot_maps()
    meta = cl.get("meta") or {}
    out: list[tuple[str, float, float, str]] = []
    moments = meta.get("moments") or []
    if moments:
        for m in moments:
            try:
                a, b = float(m["start"]), float(m["end"])
            except (KeyError, TypeError, ValueError):
                continue
            key = _resolve_source_key(m.get("source"), m.get("source_name"), maps)
            if key and b > a:
                out.append((key, a, b, str(m.get("text") or "")))
        return out
    try:
        off = float(meta.get("source_offset") or cl.get("source_offset") or 0.0)
        a = float(meta.get("abs_start", float(cl.get("start", 0.0)) + off))
        b = float(meta.get("abs_end", float(cl.get("end", 0.0)) + off))
    except (TypeError, ValueError):
        return out
    key = _resolve_source_key(meta.get("source_path"), meta.get("source_video_name"), maps)
    if meta.get("mode") in ("Manual Clip", "Quick Mode") and key and b > a:
        out.append((key, a, b, str(meta.get("transcript_excerpt") or "")))
    return out


def ledger_rebuild_from_clips() -> int:
    """Fold the footage of every rendered clip into the saved used-spots list. Never removes anything. Returns windows added."""
    ss = st.session_state
    maps = _slot_maps()
    ignored = {str(p) for p in (ss.get("ledger_ignored_clips") or [])}
    used: dict[str, list] = {}
    for k, v in (ss.get("mix_used_windows") or {}).items():
        used[k] = [list(iv) for iv in _norm_windows(v)]
    added = 0
    for cl in ss.get("clips") or []:
        if str(cl.get("path")) in ignored:
            continue
        for key, a, b, _t in clip_footage(cl, maps):
            if _covered(a, b, _merge_ivs(used.get(key, []))) < (b - a) - EPS_S:
                used.setdefault(key, []).append([round(a, 2), round(b, 2)])
                added += 1
    ss["mix_used_windows"] = {k: [[round(a, 2), round(b, 2)] for a, b in _merge_ivs(v)] for k, v in used.items() if v}
    return added


def ledger_used_map() -> dict[str, list[list[float]]]:
    """Merged used footage per source path (clips + saved list + older per-video lists)."""
    ss = st.session_state
    ledger_rebuild_from_clips()
    sync_legacy_keys_to_active_video()
    used: dict[str, list] = {k: list(v) for k, v in (ss.get("mix_used_windows") or {}).items()}
    for sl in ss.get("source_videos") or []:
        p = sl.get("path")
        if p:
            used.setdefault(p, []).extend(_norm_windows(sl.get("used_clip_windows") or []))
    return {k: [[a, b] for a, b in _merge_ivs(v)] for k, v in used.items() if v}


def ledger_used_texts(limit: int = 600) -> list[str]:
    """Dialogue of every footage piece that rendered clips already used (for repeated-dialogue detection)."""
    ss = st.session_state
    maps = _slot_maps()
    by_path = maps[0]
    ignored = {str(p) for p in (ss.get("ledger_ignored_clips") or [])}
    texts: list[str] = []
    for cl in ss.get("clips") or []:
        if str(cl.get("path")) in ignored:
            continue
        for key, a, b, txt in clip_footage(cl, maps):
            if not txt.strip() and key in by_path:
                txt = transcript_slice(by_path[key].get("transcript"), a, b)
            if txt.strip():
                texts.append(txt)
    return texts[-limit:]


def _owner_video_path(part_path: str | None) -> str | None:
    """A manual clip may be cut from a 'broken part' file; its footage belongs to the full video that part came from."""
    for sl in st.session_state.get("source_videos") or []:
        if sl.get("path") == part_path:
            return part_path
        for bp in sl.get("broken_parts") or []:
            if bp.get("path") == part_path:
                return sl.get("path")
    return part_path


def ledger_record(moments: list[dict]) -> None:
    """Remember footage a freshly rendered clip used."""
    ss = st.session_state
    used = dict(ss.get("mix_used_windows") or {})
    for m in moments or []:
        try:
            used.setdefault(m["source"], []).append([round(float(m["start"]), 2), round(float(m["end"]), 2)])
        except (KeyError, TypeError, ValueError):
            continue
    ss["mix_used_windows"] = {k: [[round(a, 2), round(b, 2)] for a, b in _merge_ivs(v)] for k, v in used.items() if v}


def footage_stats() -> list[dict]:
    """Per loaded video: duration, used / previewed ranges and fresh seconds. Light enough to run on every page view."""
    ss = st.session_state
    used = ledger_used_map()
    offered = ss.get("mix_offered_windows") or {}
    out = []
    for sl in _mix_slots():
        p = sl.get("path")
        dur = float((sl.get("info") or {}).get("duration") or 0.0)
        if not p or dur <= 0:
            continue
        lo = src_hook_skip_seconds(dur)
        u = _merge_ivs(used.get(p, []))
        o = _merge_ivs(offered.get(p, []))
        out.append({
            "name": str(sl.get("name") or Path(p).name), "path": p, "duration": dur, "min_start": lo,
            "used": u, "offered": o,
            "fresh_s": max(0.0, (dur - lo) - _covered(lo, dur, u)),
            "usable_s": max(0.0, dur - lo),
        })
    return out


def audit_clip_footage(clips: list[dict]) -> dict:
    """Compare finished clips with each other: shared seconds of footage and repeated dialogue. Used by My Clips."""
    maps = _slot_maps()
    per = [(i, clip_footage(c, maps)) for i, c in enumerate(clips)]
    shared: list[tuple[int, int, float]] = []
    dialogue: list[tuple[int, int]] = []
    for x in range(len(per)):
        for y in range(x + 1, len(per)):
            sec = 0.0
            dup = False
            for ka, a0, a1, ta in per[x][1]:
                for kb, b0, b1, tb in per[y][1]:
                    if ka == kb:
                        sec += max(0.0, min(a1, b1) - max(a0, b0))
                    if not dup and ta and tb and text_similarity(ta, tb) >= TEXT_DUP_AT:
                        dup = True
            if sec > EPS_S:
                shared.append((per[x][0], per[y][0], round(sec, 1)))
            if dup:
                dialogue.append((per[x][0], per[y][0]))
    within: list[int] = []
    for i, items in per:
        hit = False
        for a in range(len(items)):
            for b in range(a + 1, len(items)):
                if items[a][0] == items[b][0] and items[a][1] < items[b][2] - EPS_S and items[a][2] > items[b][1] + EPS_S:
                    hit = True
        if hit:
            within.append(i)
    return {"shared": shared, "dialogue": dialogue, "within": within}


def gate_candidates(cands: list[dict], sources: list[dict], used: dict, used_texts: list[str], target_s: float,
                    allow_reuse: bool, smart_cuts: bool) -> int:
    """Final duplicate check on a fresh plan: every clip is verified against used footage AND against the clips before it."""
    if not cands:
        return 0
    eng = FootageEngine(sources, (), (), random.Random(uuid.uuid4().int), used=used, offered={},
                        used_texts=used_texts, allow_reuse=allow_reuse, smart_cuts=smart_cuts)
    run_used = {k: [list(iv) for iv in v] for k, v in (used or {}).items()}
    run_texts = list(used_texts)
    fixed = 0
    for c in cands:
        eng.set_ledger(run_used, {}, run_texts)
        res = eng.verify(c.get("moments") or [], target_s)
        if res["issues"]:
            for mm in res["moments"]:
                mm["text"] = normalize_english_subtitle_text(mm.get("text") or "")
            c["moments"] = res["moments"]
            c.setdefault("unique_notes", []).extend(res["issues"])
            c["shortfall_s"] = res["shortfall_s"]
            refresh_candidate_fields(c)
            fixed += 1
        for m in c.get("moments") or []:
            run_used.setdefault(m["source"], []).append([m["start"], m["end"]])
            if m.get("text"):
                run_texts.append(m["text"])
    return fixed


def verify_before_render(moments: list[dict], target_s: float | None = None) -> dict:
    """Run immediately before rendering one clip: checks it against what is really used right now."""
    sources = _gather_sources()
    if not sources:
        return {"moments": list(moments or []), "issues": [], "replaced": 0, "dropped": 0, "shortfall_s": 0.0, "ok": True}
    ss = st.session_state
    eng = FootageEngine(sources, (), (), random.Random(uuid.uuid4().int), used=ledger_used_map(), offered={},
                        used_texts=ledger_used_texts(), allow_reuse=bool(ss.get("allow_overlap_windows", False)),
                        smart_cuts=bool(ss.get("smart_cuts", True)))
    res = eng.verify(moments, target_s)
    for mm in res["moments"]:
        if not mm.get("text"):
            mm["text"] = ""
    return res


def _gather_sources(progress=None) -> list[dict]:
    out: list[dict] = []
    slots = _mix_slots()
    for n_i, sl in enumerate(slots):
        p = sl.get("path")
        if not p or not Path(p).exists():
            continue
        info = sl.get("info") or {}
        dur = float(info.get("duration") or 0)
        if dur <= 0:
            try:
                info = probe_video(p)
                dur = float(info.get("duration") or 0)
            except Exception:
                continue
        if dur < 0.8:
            continue
        has_audio = bool(info.get("has_audio", True))
        name = sl.get("name") or Path(p).name
        if progress:
            progress(f"Scanning audio in {name} ({n_i + 1}/{len(slots)})...")
        try:
            energy = compute_energy_profile(p, dur, has_audio)
        except Exception:
            energy = None
        if progress:
            progress(f"Scanning motion in {name} ({n_i + 1}/{len(slots)})...")
        try:
            motion = compute_motion_profile(p, dur)
        except Exception:
            motion = None
        out.append({
            "path": p,
            "name": name,
            "duration": _floor1(dur),
            "min_start": src_hook_skip_seconds(dur),
            "energy": energy,
            "motion": motion,
            "transcript": sl.get("transcript"),
            "has_audio": has_audio,
        })
    return out


def refresh_auto_candidates(mode: str = "pick_new") -> list[dict]:
    """Single entry point for (re)generating mixed peak-moment candidates.

    mode="replan"   -> forget un-rendered picks, pick again (still avoids rendered clips)
    mode="pick_new" -> keep everything already shown, pick spots that were never shown
    mode="reset"    -> forget all used/offered spots and recipes, start over
    Footage used by a rendered clip is never picked again (unless reuse is switched on), and the plan is
    verified a second time before it is shown.
    """
    ss = st.session_state
    if mode == "reset":
        ss["mix_used_windows"] = {}
        ss["mix_offered_windows"] = {}
        ss["mix_signatures"] = []
        ss["used_clip_windows"] = []
        ss["offered_clip_windows"] = []
        ss["ledger_ignored_clips"] = [str(c.get("path")) for c in (ss.get("clips") or []) if c.get("path")]
        slots = []
        for s in ss.get("source_videos") or []:
            s = dict(s)
            s["used_clip_windows"], s["offered_clip_windows"] = [], []
            slots.append(s)
        ss["source_videos"] = slots
    elif mode == "replan":
        ss["mix_offered_windows"] = {}

    try:
        with st.status("Analysing your footage...", expanded=True) as status:
            status.write("1/4 · Reading speech")
            ensure_transcripts()   # word timing is needed to cut on whole sentences, even with subtitles off
            status.write("2/4 · Scanning audio and motion")
            sources = _gather_sources(progress=lambda msg: status.write(msg))
            if not sources:
                ss["auto_candidates"] = []
                ss["plan_report"] = {"requested_clips": int(ss.get("auto_clip_count") or 2), "made": 0, "no_sources": True}
                ss["plan_exhausted_for"] = _plan_key()
                status.update(label="No usable video loaded", state="error", expanded=False)
                return []

            seconds = _clamp_secs(ss.get("auto_clip_seconds") or ss.get("desired_clip_seconds"), 30.0)
            count = max(1, min(6, int(ss.get("auto_clip_count") or 2)))
            mpc = max(0, min(12, int(ss.get("moments_per_clip") or 0)))
            allow_reuse = bool(ss.get("allow_overlap_windows", False))
            smart = bool(ss.get("smart_cuts", True))

            status.write("3/4 · Choosing moments that have never been used")
            used_all = ledger_used_map()
            used = {s["path"]: used_all.get(s["path"], []) for s in sources}
            used_texts = ledger_used_texts()
            offered = {k: _dedupe_windows(v) for k, v in (ss.get("mix_offered_windows") or {}).items()}
            avoid = {s["path"]: list(used.get(s["path"], [])) + list(offered.get(s["path"], [])) for s in sources}

            cands, sigs, report = build_mixed_candidates(
                brief=str(ss.get("brief") or ""),
                sources=sources,
                target_seconds=seconds,
                clip_count=count,
                target_platform=str(ss.get("target_platform_choice") or "YouTube + IG + Facebook"),
                avoid=avoid,
                seen_signatures=list(ss.get("mix_signatures") or []),
                allow_overlap=allow_reuse,
                analysis=ss.get("brief_analysis"),
                custom_hook=str(ss.get("custom_hook_fallback") or ""),
                force_custom_hook=bool(ss.get("force_custom_hook", False)) or bool(own_hook_text()),
                title_offset=len(ss.get("clips") or []),
                moments_per_clip=mpc,
                order_mode=str(ss.get("moment_order") or ""),
                used=used,
                used_texts=used_texts,
                smart_cuts=smart,
            )
            status.write("4/4 · Checking every clip for repeated footage and dialogue")
            fixed = gate_candidates(cands, sources, used, used_texts, report.get("target_s") or seconds, allow_reuse, smart)
            cands = [c for c in cands if c.get("moments")]
            report["made"] = len(cands)
            report["repaired_clips"] = fixed
            report["no_transcript"] = [s["name"] for s in sources if not (s.get("transcript") or {}).get("segments")]
            status.update(label=f"Plan ready · {len(cands)} clip(s) with no repeated footage", state="complete", expanded=False)
    except Exception as exc:
        st.error(f"Could not plan clips: {str(exc)[-400:]}")
        ss["auto_candidates"] = []
        return []

    plan_key = _plan_key()
    new_offered = {k: list(v) for k, v in offered.items()}
    for c in cands:
        c["plan_key"] = plan_key
        for m in c.get("moments") or []:
            new_offered.setdefault(m["source"], []).append([round(float(m["start"]), 1), round(float(m["end"]), 1)])
    ss["mix_offered_windows"] = {k: _dedupe_windows(v) for k, v in new_offered.items()}
    ss["mix_signatures"] = sigs[-300:]
    ss["auto_candidates"] = cands
    ss["plan_report"] = report
    ss["plan_exhausted_for"] = plan_key if len(cands) < count else None
    sync_legacy_keys_to_active_video()
    return cands


# ----------------------------- CAMPAIGN RULES: READ A BRIEF'S RULES AND APPLY THEM AS EFFECTS -----------------
# Paste any campaign "rules to keep eligible" text. ClipStream reads it (generic, no brand is built in) and can:
#   - mute the original sound / use ONLY the supplied track (hook audible)
#   - put hook, subtitles and social captions in the required language
#   - add the required hashtags to every caption
#   - keep clips at least / at most N seconds
#   - show a post-time checklist (visible likes, no reposting ...) in the pre-upload QA
# Everything here belongs to ONE job: Start New Job (and Re-clip Fresh, by default) wipes it all again.
CR_DEFAULTS = {
    "cr_active": False, "cr_mute": False, "cr_supplied_only": False, "cr_lang": "English (no change)",
    "cr_tags": "", "cr_min_s": 0.0, "cr_max_s": 0.0, "cr_hook_start": 0.0, "cr_checklist": [],
    "cr_checked": [], "cr_audio_url": "", "cr_paste": "", "cr_msgs": [],
}
CR_KEYS = list(CR_DEFAULTS.keys())
STATE_FIELDS += CR_KEYS
# language -> (ISO code). Latin-script languages only: the burned-in fonts cannot draw other scripts.
CR_LANGS = {
    "Spanish": "es", "French": "fr", "Portuguese": "pt", "German": "de", "Italian": "it", "Dutch": "nl",
    "Indonesian": "id", "Turkish": "tr", "Polish": "pl", "Swahili": "sw", "Romanian": "ro",
}
CR_LANG_OFF = "English (no change)"
CR_LANG_CHOICES = [CR_LANG_OFF] + list(CR_LANGS.keys())
CR_MUSIC_PREFIXES = ("mus", "s7", "s3", "man")


def cr_fresh_values() -> dict:
    return {k: (list(v) if isinstance(v, list) else v) for k, v in CR_DEFAULTS.items()}


def parse_campaign_rules(text: str) -> dict:
    """Generic reader: pulls the common rule types out of a pasted brief. Nothing is invented."""
    t = str(text or "")
    low = t.lower()
    res = cr_fresh_values()
    res.pop("cr_paste", None)
    res.pop("cr_msgs", None)
    res["cr_active"] = False
    # audio
    if re.search(r"\b(mute|muted|silence|remove|replace|no)\b[^.\n]{0,60}\b(original|game|source|video|dialogue|existing)\b[^.\n]{0,30}\b(audio|sound|dialogue|voice|music)\b", low) \
            or re.search(r"\b(original|game)\s+(audio|sound|dialogue)\b[^.\n]{0,40}\b(muted|removed|silenced)\b", low):
        res["cr_mute"] = True
    if re.search(r"\b(only|solely|exclusively)\b[^.\n]{0,40}\b(supplied|provided|official|given|campaign|designated)\b[^.\n]{0,25}\b(audio|sound|music|track|song)\b", low) \
            or re.search(r"\b(supplied|provided|official|campaign)\s+(audio|sound|music|track)\b[^.\n]{0,25}\bonly\b", low):
        res["cr_supplied_only"] = True
        res["cr_mute"] = True
    m = re.search(r"https?://[^\s)\]>`'\"]*(?:/audio/|/music/|/sound/|/reels/audio)[^\s)\]>`'\"]*", t)
    if m:
        res["cr_audio_url"] = m.group(0).rstrip(".,;")
    # language
    for lang in CR_LANGS:
        ll = lang.lower()
        if re.search(rf"\bin\s+{ll}(\s+language)?\s+only\b|\b{ll}(\s+language)?\s+only\b|\b(must|should|needs? to)\s+(all\s+)?be\s+in\s+{ll}\b|\b{ll}-language\b|\bwritten\s+in\s+{ll}\b|\bin\s+{ll}\b", low):
            res["cr_lang"] = lang
            break
    # hashtags (a '#' glued to a word, not part of a URL or an entity)
    tags = []
    for h in re.findall(r"(?<![\w/&#])#([A-Za-z0-9_À-ɏ]{2,40})", t):
        if h.lower() not in [x.lower() for x in tags]:
            tags.append(h)
    res["cr_tags"] = " ".join("#" + h for h in tags[:8])
    # length
    def _secs(num: str, unit: str) -> float:
        v = float(num)
        return v * 60.0 if unit.lower().startswith("min") else v
    unit = r"(seconds?|secs?|s|minutes?|mins?)\b"
    mm = re.search(rf"(\d+(?:\.\d+)?)\s*{unit}\s*(?:or\s+(?:longer|more|above|over)|\+|minimum|min\b)", low) \
        or re.search(rf"(?:at\s+least|minimum(?:\s+of)?|min\.?|no\s+shorter\s+than|longer\s+than|over)\s*(\d+(?:\.\d+)?)\s*{unit}", low)
    if mm:
        res["cr_min_s"] = _secs(mm.group(1), mm.group(2))
    mx = re.search(rf"(?:up\s+to|at\s+most|maximum(?:\s+of)?|max\.?|no\s+longer\s+than|no\s+more\s+than|under|within|shorter\s+than|less\s+than)\s*(\d+(?:\.\d+)?)\s*{unit}", low) \
        or re.search(rf"(\d+(?:\.\d+)?)\s*{unit}\s*(?:or\s+(?:shorter|less|under)|max\b|maximum)", low)
    if mx:
        res["cr_max_s"] = _secs(mx.group(1), mx.group(2))
    if res["cr_min_s"] and res["cr_max_s"] and res["cr_max_s"] < res["cr_min_s"]:
        res["cr_max_s"] = 0.0
    # post-time checklist: clauses ClipStream cannot apply itself but a poster must respect
    items = []
    pats = (r"repost", r"visible", r"likes?\b", r"comments?\b", r"public\b", r"disclos|#ad\b|sponsor|paid partnership",
            r"\btag\b|mention", r"do not|don't|never|must not", r"watermark", r"original content", r"caption")
    key_re = r"repost|visible|likes?\b|comments?\b|public\b|disclos|#ad\b|sponsor|\btag\b|mention|do not|don't|never|must not"
    for sent in re.split(r"(?<=[.!?])\s+|\n+|[*\u2022]\s+|;\s+", t):
        sent = re.sub(r"\s+", " ", sent).strip(" -*\u2022`")
        sent = re.sub(r"^[A-Za-z &/]{3,30}:\s*", "", sent)          # drop a leading label such as "Length & Visibility:"
        for clause in re.split(r",\s*(?:and\s+)?|\s+and\s+(?=do not|don't|never|must not)", sent):
            c = clause.strip(" .-`")
            if 10 <= len(c) <= 160 and re.search(key_re, c.lower()) and c not in items:
                items.append(c[0].upper() + c[1:])
    res["cr_checklist"] = items[:8]
    res["cr_checked"] = []
    res["cr_active"] = bool(res["cr_mute"] or res["cr_supplied_only"] or res["cr_lang"] != CR_LANG_OFF or res["cr_tags"]
                            or res["cr_min_s"] or res["cr_max_s"] or res["cr_checklist"])
    return res


def cr_on() -> bool:
    return bool(st.session_state.get("cr_active"))


def cr_lang_code() -> str | None:
    if not cr_on():
        return None
    return CR_LANGS.get(str(st.session_state.get("cr_lang") or ""))


def cr_tag_list() -> list[str]:
    if not cr_on():
        return []
    out = []
    for w in re.split(r"[\s,]+", str(st.session_state.get("cr_tags") or "")):
        w = w.strip().lstrip("#")
        if w:
            out.append("#" + w)
    return out


def _cr_set_music_widgets(replace: bool | None = None, mode: str | None = None, start: float | None = None, auto: bool | None = None) -> None:
    ss = st.session_state
    for p in CR_MUSIC_PREFIXES:
        if replace is not None:
            ss[f"{p}_replace"] = bool(replace)
        if auto is not None:
            ss[f"{p}_auto"] = bool(auto)
        if mode is not None:
            ss[f"{p}_mode"] = mode
        if start is not None:
            ss[f"{p}_manual"] = float(start)


def cr_apply_effects() -> list[str]:
    """Push the rules into the real settings (mute, track only, clip length). Returns plain-words notes."""
    ss = st.session_state
    notes = []
    if not cr_on():
        return notes
    if ss.get("cr_mute") or ss.get("cr_supplied_only"):
        ss["mute_original_audio"] = True
        ss["ed_mute_orig"] = True
        notes.append("Original sound is muted on new clips.")
    if ss.get("cr_supplied_only"):
        ss["music_replace_original"] = True
        ss["music_auto_apply"] = True
        _cr_set_music_widgets(replace=True, auto=True)
        if float(ss.get("cr_hook_start") or 0) > 0:
            ss["music_moment_mode"] = "Manual start"
            ss["music_manual_start"] = float(ss["cr_hook_start"])
            _cr_set_music_widgets(mode="Manual start", start=float(ss["cr_hook_start"]))
        if music_ready():
            notes.append(f"Only your supplied track ({ss.get('music_name') or 'track'}) plays on new clips.")
        else:
            notes.append("Upload the supplied track under Background Track (the app cannot fetch it from a link). Until then clips are silent, not wrong.")
    lo, hi = float(ss.get("cr_min_s") or 0), float(ss.get("cr_max_s") or 0)
    if (lo or hi) and "_cr_prev_len" not in ss:
        ss["_cr_prev_len"] = (float(ss.get("desired_clip_seconds") or 30.0), float(ss.get("auto_clip_seconds") or 30.0))
    for key in ("desired_clip_seconds", "auto_clip_seconds"):
        cur = float(ss.get(key) or 30.0)
        new = cur
        if lo and new < lo:
            new = lo
        if hi and new > hi:
            new = hi
        if new != cur:
            ss[key] = _clamp_secs(new, 30.0)
    if lo or hi:
        notes.append("Clip length set to fit " + (f"at least {lo:.0f}s" if lo else "") + (" and " if lo and hi else "") + (f"at most {hi:.0f}s" if hi else "") + ".")
    if cr_lang_code():
        notes.append(f"Hook, subtitles and captions come out in {ss.get('cr_lang')}.")
    if cr_tag_list():
        notes.append("Required hashtags are added to every caption: " + " ".join(cr_tag_list()) + ".")
    return notes


def cr_clear_effects(full: bool = False) -> None:
    """Undo every effect the rules had and forget them. Used by Clear, Start New Job and (by default) Re-clip Fresh."""
    ss = st.session_state
    was = cr_on()
    for k, v in cr_fresh_values().items():
        ss[k] = v
    for k in ("cr_w_mute", "cr_w_sup", "cr_w_lang", "cr_w_tags", "cr_w_min", "cr_w_max", "cr_w_hs", "cr_w_url", "cr_w_paste"):
        ss.pop(k, None)
    for k in [k for k in list(ss.keys()) if str(k).startswith("cr_chk_")]:
        ss.pop(k, None)
    ss["_tr_cache"] = {}
    # the effects the rules switched on go back to normal
    if was or full:
        ss["mute_original_audio"] = False
        ss.pop("ed_mute_orig", None)
        ss["music_replace_original"] = False
        ss["music_moment_mode"] = MUSIC_DEFAULTS["music_moment_mode"]
        ss["music_manual_start"] = MUSIC_DEFAULTS["music_manual_start"]
        _cr_set_music_widgets(replace=False, mode=MUSIC_DEFAULTS["music_moment_mode"], start=0.0)
    prev = ss.pop("_cr_prev_len", None)
    if prev:
        ss["desired_clip_seconds"], ss["auto_clip_seconds"] = prev
    return None


# ---- translation (OpenAI if a key exists, else deep-translator if installed, else left as is) ----
def _translate_batch(texts: list[str], lang_name: str) -> list[str] | None:
    texts = [str(x or "") for x in texts]
    if not any(t.strip() for t in texts):
        return texts
    client = None
    try:
        client = get_openai_client()
    except Exception:
        client = None
    if client is not None:
        try:
            resp = client.chat.completions.create(
                model="gpt-4o-mini", temperature=0.2, response_format={"type": "json_object"},
                messages=[
                    {"role": "system", "content": f"Translate each string into natural {lang_name}. Keep hashtags, @handles, emojis and line breaks. "
                                                  'Reply with JSON {"t": [..]} with exactly the same number of items, same order.'},
                    {"role": "user", "content": json.dumps({"t": texts}, ensure_ascii=False)},
                ])
            data = json.loads(resp.choices[0].message.content)
            out = data.get("t")
            if isinstance(out, list) and len(out) == len(texts):
                return [str(x) for x in out]
        except Exception:
            pass
    try:
        from deep_translator import GoogleTranslator  # optional
        code = CR_LANGS.get(lang_name, "es")
        tr = GoogleTranslator(source="auto", target=code)
        return [tr.translate(t) if t.strip() else t for t in texts]
    except Exception:
        return None


def cr_translate(texts: list[str]) -> list[str]:
    """Translate into the rule language (cached). On failure returns the originals and remembers a warning."""
    ss = st.session_state
    code, lang = cr_lang_code(), str(ss.get("cr_lang") or "")
    if not code:
        return list(texts)
    cache = ss.setdefault("_tr_cache", {})
    todo = [t for t in dict.fromkeys(str(x or "") for x in texts) if t.strip() and (code, t) not in cache]
    if todo:
        got = _translate_batch(todo, lang)
        if got is None:
            ss["_cr_tr_failed"] = True
        else:
            for a, b in zip(todo, got):
                cache[(code, a)] = b
                cache.setdefault((code, b), b)   # already-translated text is not translated twice
    return [cache.get((code, str(x or "")), str(x or "")) for x in texts]


def rules_begin_clip() -> None:
    st.session_state["_cr_tr_failed"] = False


def rules_translation_failed() -> bool:
    return bool(st.session_state.get("_cr_tr_failed")) and bool(cr_lang_code())


def rules_localize_hook(hook: str) -> str:
    if not cr_lang_code() or not str(hook or "").strip():
        return hook
    return normalize_english_subtitle_text(cr_translate([hook])[0])


def rules_localize_cues(cues, max_chars: int = 26):
    if not cr_lang_code() or not cues:
        return cues
    flat = [(" ".join(c[2]) if isinstance(c[2], (list, tuple)) else str(c[2]).replace("\n", " ")) for c in cues]
    new = cr_translate(flat)
    out = []
    for c, txt in zip(cues, new):
        lines = wrap_text_lines(txt, max_chars=max_chars, max_lines=3)
        out.append((c[0], c[1], "\n".join(lines) if isinstance(c[2], str) else lines))
    return out


def rules_finish_copy(pack: dict) -> dict:
    """Translate the social captions and make sure the required hashtags are in each one."""
    if not cr_on() or not isinstance(pack, dict):
        return pack
    pack = dict(pack)
    fields = [k for k in ("youtube", "instagram", "facebook", "caption", "description") if isinstance(pack.get(k), str) and pack.get(k).strip()]
    if cr_lang_code() and fields:
        new = cr_translate([pack[k] for k in fields])
        for k, v in zip(fields, new):
            pack[k] = v
    tags = cr_tag_list()
    if tags:
        for k in ("youtube", "instagram", "facebook", "caption"):
            v = str(pack.get(k) or "")
            miss = [h for h in tags if h.lower() not in v.lower()]
            if miss:
                pack[k] = (v.rstrip() + ("\n\n" if v.strip() else "") + " ".join(miss)).strip()
    return pack


def rules_snapshot(rec_or_meta: dict, actual_seconds: float | None = None) -> dict:
    ss = st.session_state
    return {
        "active": cr_on(), "mute": bool(ss.get("cr_mute") or ss.get("cr_supplied_only")),
        "supplied_only": bool(ss.get("cr_supplied_only")), "lang": str(ss.get("cr_lang") or ""),
        "tags": cr_tag_list(), "min_s": float(ss.get("cr_min_s") or 0), "max_s": float(ss.get("cr_max_s") or 0),
        "translation_failed": rules_translation_failed(),
        "track_used": bool(ss.get("cr_supplied_only") and music_ready()),
    } if cr_on() else {"active": False}


def cr_length_warning(seconds: float, label: str) -> str | None:
    if not cr_on():
        return None
    lo, hi = float(st.session_state.get("cr_min_s") or 0), float(st.session_state.get("cr_max_s") or 0)
    if lo and seconds + 0.25 < lo:
        return f"{label}: only {seconds:.1f}s, the rules want at least {lo:.0f}s (the source had less to give)."
    if hi and seconds - 0.25 > hi:
        return f"{label}: {seconds:.1f}s is over the {hi:.0f}s limit in the rules."
    return None


def cr_qa_lines(cl: dict) -> list[tuple[str, str]]:
    ss = st.session_state
    meta = cl.get("meta") or {}
    r = meta.get("rules") or {}
    out: list[tuple[str, str]] = []
    if not (r.get("active")):
        return out
    secs = None
    try:
        secs = float(meta.get("actual_seconds") or 0) or float(probe_video(cl["path"]).get("duration") or 0)
    except Exception:
        secs = None
    if secs and (r.get("min_s") or r.get("max_s")):
        lo, hi = float(r.get("min_s") or 0), float(r.get("max_s") or 0)
        ok = (not lo or secs + 0.25 >= lo) and (not hi or secs - 0.25 <= hi)
        out.append(("ok" if ok else "warn", f"Rule · length {secs:.1f}s " + ("meets the rule." if ok else "does NOT meet the rule (" + (f"min {lo:.0f}s" if lo else "") + (f" max {hi:.0f}s" if hi else "") + ").")))
    if r.get("mute"):
        if r.get("supplied_only"):
            ok = bool(meta.get("music_applied")) and bool(meta.get("muted"))
            out.append(("ok" if ok else "warn", "Rule · original sound muted, only the supplied track plays." if ok
                        else "Rule · supplied-audio-only is NOT applied on this clip. Upload the track and use Stage 7 to add it."))
        else:
            out.append(("ok" if meta.get("muted") else "warn", "Rule · original sound muted." if meta.get("muted")
                        else "Rule · original sound is still on this clip. Re-render with mute on."))
    if r.get("lang") and r.get("lang") != CR_LANG_OFF:
        if r.get("translation_failed"):
            out.append(("warn", f"Rule · {r['lang']}: translation was not possible (add an OpenAI key or install deep-translator). Text is still in the original language."))
        else:
            out.append(("ok", f"Rule · hook, subtitles and captions were made in {r['lang']}."))
    if r.get("tags"):
        for plat in ("youtube", "instagram", "facebook", "caption"):
            v = str(cl.get(plat) or "")
            miss = [h for h in r["tags"] if h.lower() not in v.lower()]
            if v and miss:
                out.append(("warn", f"Rule · {plat.title()} text is missing {' '.join(miss)}."))
        if not any(w[0] == "warn" and "missing" in w[1] for w in out):
            out.append(("ok", "Rule · required hashtags " + " ".join(r["tags"]) + " are in the captions."))
    for i, item in enumerate(ss.get("cr_checklist") or []):
        done = item in (ss.get("cr_checked") or [])
        out.append(("ok" if done else "info", ("Checked · " if done else "Before you post · ") + item))
    return out


def _cr_cb_read() -> None:
    ss = st.session_state
    src = str(ss.get("cr_paste") or "").strip() or str(ss.get("brief") or "")
    if not src.strip():
        ss["cr_msgs"] = ["Paste the rules (or write your brief above) first."]
        return
    paste = ss.get("cr_paste", "")
    res = parse_campaign_rules(src)
    for k, v in res.items():
        ss[k] = v
    ss["cr_paste"] = paste
    for k in ("cr_w_mute", "cr_w_sup", "cr_w_lang", "cr_w_tags", "cr_w_min", "cr_w_max", "cr_w_hs", "cr_w_url"):
        ss.pop(k, None)
    for k in [k for k in list(ss.keys()) if str(k).startswith("cr_chk_")]:
        ss.pop(k, None)
    ss["cr_msgs"] = ["Rules read. Check them below, then press Apply." if res["cr_active"] else "No clear rules found in that text. You can still set them by hand below."]
    ss["cr_active"] = False


def _cr_cb_apply() -> None:
    ss = st.session_state
    ss["cr_mute"] = bool(ss.get("cr_w_mute", ss.get("cr_mute")))
    ss["cr_supplied_only"] = bool(ss.get("cr_w_sup", ss.get("cr_supplied_only")))
    ss["cr_lang"] = ss.get("cr_w_lang", ss.get("cr_lang")) or CR_LANG_OFF
    ss["cr_tags"] = str(ss.get("cr_w_tags", ss.get("cr_tags")) or "").strip()
    ss["cr_min_s"] = float(ss.get("cr_w_min", ss.get("cr_min_s")) or 0)
    ss["cr_max_s"] = float(ss.get("cr_w_max", ss.get("cr_max_s")) or 0)
    ss["cr_hook_start"] = float(ss.get("cr_w_hs", ss.get("cr_hook_start")) or 0)
    ss["cr_audio_url"] = str(ss.get("cr_w_url", ss.get("cr_audio_url")) or "").strip()
    if ss["cr_supplied_only"]:
        ss["cr_mute"] = True
    ss["cr_active"] = True
    ss["cr_checked"] = [it for i, it in enumerate(ss.get("cr_checklist") or []) if ss.get(f"cr_chk_{i}")]
    ss["cr_msgs"] = ["Rules applied: " + " ".join(cr_apply_effects())]
    try:
        save_workspace_state(checkpoint_label="campaign_rules")
    except Exception:
        pass


def _cr_cb_clear() -> None:
    cr_clear_effects()
    st.session_state["cr_msgs"] = ["Campaign rules cleared. Nothing from them is left on."]


CR_EXAMPLE = (
    "Key rules to keep eligible:\n"
    "* Audio: mute all original audio and use only the supplied audio, with the hook clearly audible.\n"
    "* Language and caption: all on-screen text and your caption must be in Spanish only and include #YourTag.\n"
    "* Length and visibility: must be 15 seconds or longer, keep likes and comments visible, and do not repost the same clip across platforms."
)


def _cr_cb_example() -> None:
    st.session_state["cr_paste"] = CR_EXAMPLE
    st.session_state["cr_w_paste"] = CR_EXAMPLE


def render_campaign_rules_panel() -> None:
    ss = st.session_state
    for m in ss.pop("cr_msgs", []) or []:
        st.info(m)
    badge = " · ACTIVE" if cr_on() else ""
    with st.expander(f"📜 Campaign rules (mute · language · hashtags · length){badge}", expanded=cr_on()):
        st.caption("Paste the 'rules to keep eligible' part of any campaign. ClipStream reads it and turns the rules into real effects on your next clips. "
                   "These rules belong to this job only: **Start new job** wipes them, and Re-clip Fresh wipes them unless you untick it.")
        st.text_area("Rules text (optional, otherwise your brief above is read)", key="cr_paste", height=110)
        b1, b2, b3 = st.columns([1.2, 1, 1])
        with b1:
            st.button("🔎 Read the rules", key="cr_read_btn", on_click=_cr_cb_read, width="stretch")
        with b2:
            st.button("Fill a generic example", key="cr_example_btn", on_click=_cr_cb_example, width="stretch")
        with b3:
            st.button("🧹 Clear campaign rules", key="cr_clear_btn", on_click=_cr_cb_clear, width="stretch")
        c1, c2 = st.columns(2)
        with c1:
            st.checkbox("Mute the original sound", value=bool(ss.get("cr_mute")), key="cr_w_mute")
            st.checkbox("Use ONLY the supplied track (hook audible)", value=bool(ss.get("cr_supplied_only")), key="cr_w_sup")
            st.selectbox("All on-screen text and captions in", CR_LANG_CHOICES,
                         index=CR_LANG_CHOICES.index(ss.get("cr_lang")) if ss.get("cr_lang") in CR_LANG_CHOICES else 0, key="cr_w_lang")
            st.text_input("Required hashtags (space separated)", value=str(ss.get("cr_tags") or ""), key="cr_w_tags")
        with c2:
            st.number_input("Clip must be at least (seconds, 0 = no rule)", 0.0, 600.0, float(ss.get("cr_min_s") or 0), 1.0, key="cr_w_min")
            st.number_input("Clip must be at most (seconds, 0 = no rule)", 0.0, 600.0, float(ss.get("cr_max_s") or 0), 1.0, key="cr_w_max")
            st.number_input("Hook starts at this second of the supplied track", 0.0, 600.0, float(ss.get("cr_hook_start") or 0), 1.0, key="cr_w_hs",
                            help="0 = let the app pick the best moment of the track.")
            st.text_input("Link to the supplied sound (a note only)", value=str(ss.get("cr_audio_url") or ""), key="cr_w_url")
        if (ss.get("cr_w_sup") or ss.get("cr_supplied_only")) and not music_ready():
            st.warning("The supplied sound must be uploaded as a file under **Background Track** (the app cannot download it from Instagram or TikTok). "
                       "Until then new clips will have no sound.")
        if ss.get("cr_checklist"):
            st.markdown("**Before you post** (tick each as you check it)")
            for i, item in enumerate(ss["cr_checklist"]):
                st.checkbox(item, value=item in (ss.get("cr_checked") or []), key=f"cr_chk_{i}")
        if (ss.get("cr_w_lang") or ss.get("cr_lang")) not in (None, CR_LANG_OFF) and not _has_translator():
            st.warning("No translator found. Add an OpenAI key (OPENAI_API_KEY) or install `deep-translator` so hook, subtitles and captions can be translated. "
                       "Without one the text stays in its original language and QA will say so.")
        st.button("✅ Apply these rules", type="primary", key="cr_apply_btn", on_click=_cr_cb_apply, width="stretch")
        if cr_on():
            st.success("Active: " + " · ".join(filter(None, [
                "muted" if (ss.get("cr_mute") or ss.get("cr_supplied_only")) else "",
                "supplied track only" if ss.get("cr_supplied_only") else "",
                str(ss.get("cr_lang")) if cr_lang_code() else "",
                str(ss.get("cr_tags") or ""),
                f"min {float(ss.get('cr_min_s')):.0f}s" if ss.get("cr_min_s") else "",
                f"max {float(ss.get('cr_max_s')):.0f}s" if ss.get("cr_max_s") else "",
            ])) or "rules saved")


def _has_translator() -> bool:
    try:
        if get_openai_client() is not None:
            return True
    except Exception:
        pass
    try:
        import deep_translator  # noqa: F401
        return True
    except Exception:
        return False



def init_state():
    defaults = {
        "workspace_key": _browser_ws_key() or ("session_" + uuid.uuid4().hex[:12]),
        "workspace_code_input": "",
        "workspace_loaded_once": False,
        "last_saved_at": None,
        "allow_overlap_windows": False,
        "smart_cuts": True,
        "ledger_ignored_clips": [],
        "plan_report": None,
        "plan_exhausted_for": None,
        "mix_all_videos": True,
        "confirm_wipe_ws": False,
        "brief": "",
        "brief_analysis": None,
        "campaign_feedback": None,
        "go_ahead_clips": False,
        "target_platform_choice": "YouTube + IG + Facebook",
        "auto_clip_count": 2,
        "desired_clip_seconds": 30.0,
        "auto_clip_seconds": 30.0,
        "used_clip_windows": [],
        "offered_clip_windows": [],
        "mix_used_windows": {},
        "mix_offered_windows": {},
        "mix_signatures": [],
        "moments_per_clip": 0,
        "moment_order": MOMENT_ORDERS[0],
        "hook_mode_choice": "Standard Clip Length (Exact Minutes)",
        "hook_banner_scope": "8-Second Top Banner (0–8s)",
        "pending_hook_banner_scope": None,
        "custom_hook_fallback": "",
        "force_custom_hook": False,
        "burn_subtitles_chk_v2": False,
        "opt_hook_on": True,
        "opt_subs_on": False,
        "opt_copy_on": True,
        "subtitle_language": "English (Default)",
        "onscreen_caption_size": 32,
        "subtitle_accent_colour": "Creator Yellow",
        "vertical_fit_mode": AUTO_ZOOM,
        "logo_watermark_mode": "Standard Corner (Subtle)",
        "logo_position": LOGO_POSITIONS[0],
        "logo_size_pct": 12.0,
        "logo_opacity": 90,
        "caption_look": CAPTION_LOOKS[0],
        "mute_original_audio": False,
        "voiceover_source_mode": "Uploaded Voice Track",
        "voiceover_script_text": "",
        "voiceover_audio_path": None,
        "voiceover_audio_name": None,
        "source_videos": [],
        "active_video_idx": 0,
        "source_video": None,
        "video_name": None,
        "video_info": None,
        "broken_parts": [],
        "breaker_part_count": 3,
        "transcript": None,
        "full_srt_path": None,
        "full_srt_name": None,
        "full_srt_cues": [],
        "auto_candidates": [],
        "clips": [],
        "logo_path": None,
        "logo_name": None,
        "project_name": "My campaign",
        "brand_name": "",
        "brand_colour": "#FFFFFF",
        "caption_instructions": "",
        "custom_looks": {},
    }
    for k, v in STYLE_DEFAULTS.items():
        defaults.setdefault(k, v)
    for k, v in MUSIC_DEFAULTS.items():
        defaults.setdefault(k, v)
    for k, v in PRESET_DEFAULTS.items():
        defaults.setdefault(k, v)
    for k, v in SRC_HOOK_DEFAULTS.items():
        defaults.setdefault(k, v)
    for k, v in CR_DEFAULTS.items():
        defaults.setdefault(k, list(v) if isinstance(v, list) else v)
    for k, v in REFRAME_DEFAULTS.items():
        defaults.setdefault(k, v)
    for k, v in STUDIO_STATE_KEYS.items():
        defaults.setdefault(k, json.loads(json.dumps(v)))
    for k, v in CM_DEFAULTS.items():
        defaults.setdefault(k, json.loads(json.dumps(v)))
    for k, v in defaults.items():
        if k not in st.session_state:
            st.session_state[k] = v

    if st.session_state.get("vertical_fit_mode") not in FIT_MODES:
        st.session_state["vertical_fit_mode"] = SMART_CROP
    if st.session_state.get("logo_watermark_mode") not in LOGO_WATERMARK_MODES:
        st.session_state["logo_watermark_mode"] = "Standard Corner (Subtle)"
    if st.session_state.get("moment_order") not in MOMENT_ORDERS:
        st.session_state["moment_order"] = MOMENT_ORDERS[0]
    st.session_state["desired_clip_seconds"] = _clamp_secs(st.session_state.get("desired_clip_seconds"), 30.0)
    st.session_state["auto_clip_seconds"] = _clamp_secs(st.session_state.get("auto_clip_seconds"), 30.0)

    if not st.session_state.get("workspace_loaded_once"):
        st.session_state["workspace_loaded_once"] = True
        qp_ws = ""
        try:
            qp_ws = str(st.query_params.get("ws", "") or "")
        except Exception:
            qp_ws = ""
        if not qp_ws:
            qp_ws = _browser_ws_key()
        if qp_ws and not st.session_state.get("source_videos") and not st.session_state.get("clips"):
            try:
                load_workspace_by_code(qp_ws)
            except Exception:
                pass
        sync_active_video_to_legacy_keys()


def stamp_logo_onto_existing_clip(
    clip_rec: dict,
    logo_file_path: str,
    watermark_mode: str = "Standard Corner (Subtle)",
) -> tuple[dict, str]:
    """Stamp the brand logo onto a finished clip using the Look Studio size / opacity / position."""
    src_p = clip_rec.get("path") or ""
    if not src_p or not Path(src_p).exists():
        return clip_rec, "Skipped (clip video file not found)."
    if not logo_file_path or not Path(logo_file_path).exists():
        return clip_rec, "Skipped (logo file not found)."
    if clip_has_logo(clip_rec):
        return clip_rec, "Skipped (this clip already has a logo)."
    if not ffmpeg_ready():
        return clip_rec, "Skipped (FFmpeg not available)."
    try:
        info = probe_video(src_p)
        clip_dur = max(0.5, float(info.get("duration") or 10.0))
        w_px = int(info.get("width") or 720)
    except Exception:
        clip_dur, w_px = 10.0, 720
    pos = st.session_state.get("logo_position", LOGO_POSITIONS[0])
    ws_dir = workspace_dir(st.session_state.get("workspace_key", "default"))
    out_mp4 = ws_dir / f"{safe_name(Path(src_p).stem)}_logo_{next(tempfile._get_candidate_names())}.mp4"
    graph = ";".join(logo_filter_parts("0:v", 1, "vout", w_px, watermark_mode, clip_dur))
    ok, err = encode_filtered_clip(src_p, out_mp4, graph=graph, extra_inputs=(logo_file_path,))
    if not ok:
        return clip_rec, (err or "Logo stamp failed.")
    updated = dict(clip_rec)
    meta = dict(clip_rec.get("meta") or {})
    updated["path"] = str(out_mp4)
    meta["logo_applied_post_render"] = True
    meta["logo_watermark_mode"] = watermark_mode
    updated["meta"] = meta
    gc.collect()
    return updated, f"Stamped logo ({pos}) onto clip."


def render_srt_and_logo_beside(key_prefix: str = "beside", title: str = "SRT & Logo (Side-by-Side)"):
    st.markdown(f"#### {title}")
    st.caption("Upload your `.SRT` subtitles and brand logo side-by-side—before clipping or right after finishing a clip.")
    col_srt, col_logo = st.columns(2, gap="medium")

    with col_srt:
        srt_file = st.file_uploader("Upload `.SRT` subtitles", type=["srt"], key=f"{key_prefix}_srt_up")
        if srt_file and st.button("Apply SRT", key=f"{key_prefix}_apply_srt_btn", width="stretch"):
            try:
                srt_saved = save_upload(srt_file, suffix=".srt")
                parsed = parse_srt_file(srt_saved)
                vi_now = st.session_state.get("video_info") or {}
                video_duration = float(vi_now.get("duration") or 0)
                if video_duration > 0:
                    valid = [(a, b, t) for a, b, t in parsed if a < video_duration and b > 0]
                    if not valid:
                        raise ValueError("SRT timestamps do not overlap the active video.")
                else:
                    valid = parsed
                st.session_state["full_srt_path"] = str(srt_saved)
                st.session_state["full_srt_name"] = srt_file.name
                st.session_state["full_srt_cues"] = valid
                sync_legacy_keys_to_active_video()
                save_workspace_state(checkpoint_label="srt_loaded_beside")
                st.success(f"Loaded {len(valid)} SRT cues ({srt_file.name}).")
            except Exception as exc:
                st.error(f"SRT error: {exc}")
        if st.session_state.get("full_srt_cues"):
            st.caption(f"✅ SRT active: **{st.session_state.get('full_srt_name') or 'Uploaded SRT'}** ({len(st.session_state['full_srt_cues'])} cues)")

    with col_logo:
        logo_file = st.file_uploader("Upload logo (PNG/JPG/WEBP)", type=["png", "jpg", "jpeg", "webp"], key=f"{key_prefix}_logo_up")
        if logo_file and st.button("Save Logo", key=f"{key_prefix}_save_logo_btn", width="stretch"):
            try:
                saved_logo = save_upload(logo_file)
                st.session_state["logo_path"] = str(saved_logo)
                st.session_state["logo_name"] = logo_file.name
                save_workspace_state(checkpoint_label="logo_saved_beside")
                st.success(f"Logo saved ({logo_file.name}).")
            except Exception as exc:
                st.error(f"Logo error: {exc}")
        if st.session_state.get("logo_path") and Path(st.session_state["logo_path"]).exists():
            st.image(st.session_state["logo_path"], caption=st.session_state.get("logo_name") or "Brand Logo", width=120)
            st.button("🗑️ Remove logo", key=f"{key_prefix}_rm_logo_btn", width="stretch", on_click=_cb_remove_logo,
                      help="Takes the logo out so it is not put on the next clips.")


def render_look_preview(source: str, at: float = 1.0) -> Path | None:
    """One still frame showing the exact fit, logo, hook and caption look a render will use."""
    if not source or not Path(source).exists() or not ffmpeg_ready():
        return None
    ss = st.session_state
    try:
        info = probe_video(source)
    except Exception:
        return None
    aspect = default_aspect_for_platform(ss.get("target_platform_choice", ""))
    out_w, out_h = resolve_target_dimensions(aspect, "720p HD", int(info.get("width") or 1280), int(info.get("height") or 720))
    fit = ss.get("vertical_fit_mode", SMART_FIT)
    t = max(0.0, min(float(at), max(0.0, float(info.get("duration") or 1.0) - 0.3)))
    _stage, _cinfo = build_clean_frame_stage("0:v", "vstage", out_w, out_h, aspect, fit, source, t, t + 3.0,
                                             int(info.get("width") or 1280), int(info.get("height") or 720))
    graph = [_stage]
    inputs = ["-ss", f"{t:.2f}", "-i", source]
    logo = ss.get("logo_path")
    logo_idx = None
    if logo and Path(logo).exists():
        logo_idx = 1
        inputs += ["-i", str(logo)]
    tmp: list[Path] = []
    out_jpg = workspace_dir(ss.get("workspace_key", "default")) / f"lookprev_{next(tempfile._get_candidate_names())}.jpg"
    hook_demo = normalize_english_subtitle_text(str(ss.get("custom_hook_fallback") or "")) or "Your hook banner"
    try:
        cur, _ = append_overlays_and_subs(
            graph=graph, current_label="vstage", clip_duration=5.0, out_w=out_w, out_h=out_h,
            logo=logo, logo_input_idx=logo_idx,
            cues=[(0.0, 5.0, "Your caption looks like this")],
            hook_banner_text=hook_demo, hook_banner_duration=5.0,
            caption_font_size=int(ss.get("onscreen_caption_size", 32)), srt_output_path=None,
            temp_text_files=tmp, use_ass=True,
            subtitle_accent_colour=ss.get("subtitle_accent_colour", "Creator Yellow"),
            logo_watermark_mode="Standard Corner (Subtle)" if ss.get("logo_watermark_mode") == "Standard Corner (First 8s)" else ss.get("logo_watermark_mode", "Standard Corner (Subtle)"),
            hook_fade=False,  # a still frame at t=0 would be invisible with fade-in
        )
        res = run_cmd(["ffmpeg", "-y", *inputs, "-filter_complex", ";".join(graph), "-map", f"[{cur}]",
                       "-frames:v", "1", "-q:v", "3", str(out_jpg)], timeout=90)
        if res.returncode == 0 and out_jpg.exists() and out_jpg.stat().st_size > 0:
            return out_jpg
    except Exception:
        pass
    finally:
        for tf in tmp:
            tf.unlink(missing_ok=True)
    return None


def _ls_pull() -> None:
    """Copy the saved look into the Look Studio widgets, but only when the saved value changed
    from somewhere else (a preset, a loaded workspace, another page). Keeps the user's live edits."""
    ss = st.session_state
    last = ss.get("_ls_sync") or {}
    for canon, wk in LS_KEYS.items():
        cur = ss.get(canon)
        if cur is None:
            cur = BASE_LOOK.get(canon)
        if cur is None:
            continue
        if wk not in ss or last.get(canon) != cur:
            ss[wk] = cur
    for wk in LS_HEX_KEYS:
        ss[wk] = _hex_clean(ss.get(wk))
    if ss.get("ls_logo_pos") not in LOGO_POSITIONS:
        ss["ls_logo_pos"] = LOGO_POSITIONS[0]
    if ss.get("ls_caption_look") not in CAPTION_LOOKS:
        ss["ls_caption_look"] = CAPTION_LOOKS[0]
    if ss.get("ls_hook_pos") not in HOOK_POSITIONS:
        ss["ls_hook_pos"] = HOOK_POSITIONS[0]
    if ss.get("ls_cap_pos") not in CAPTION_POSITIONS:
        ss["ls_cap_pos"] = CAPTION_POSITIONS[0]


@ui_fragment
def render_look_studio(prefix: str = "ls"):
    """Logo, hook banner and caption editors (size, position, colours) with a live preview frame.
    Hook and caption each keep their own bold / colour / box / position settings."""
    ss = st.session_state
    _ls_pull()

    st.markdown("#### 🎨 Look Studio")
    st.caption("Logo, hook banner and captions each have their own size, position, bold and colours. Change them, then preview before you render.")

    looks = all_looks()
    look_names = list(looks.keys())
    sel_key = f"{prefix}_preset_sel"
    if ss.get(sel_key) not in look_names:
        ss[sel_key] = look_names[0]
    pr_a, pr_b, pr_c = st.columns([2.2, 1.0, 1.0])
    with pr_a:
        st.selectbox("Look preset", look_names, key=sel_key)
    with pr_b:
        st.write("")
        st.button("⚡ Apply preset", key=f"{prefix}_preset", width="stretch",
                  on_click=_cb_apply_look, args=(sel_key,))
    with pr_c:
        st.write("")
        st.button("↺ Reset look", key=f"{prefix}_reset_look", width="stretch", on_click=_cb_reset_look)

    left, right = st.columns([1.35, 1.0], gap="large")
    with left:
        tab_logo, tab_hook, tab_cap = st.tabs(["🏷️ Logo", "🪝 Hook banner", "💬 Captions"])
        with tab_logo:
            st.slider("Logo size (% of video width)", 3.0, 45.0, step=0.5, key="ls_logo_size",
                      help="Bigger number = bigger logo in the finished clip.")
            st.slider("Logo opacity (%)", 10, 100, step=5, key="ls_logo_opacity")
            st.selectbox("Logo position", LOGO_POSITIONS, key="ls_logo_pos")
            if not (ss.get("logo_path") and Path(ss["logo_path"]).exists()):
                st.warning("Upload a logo (SRT & Logo section) to see it in the preview.")
        with tab_hook:
            st.caption("The hook is the headline banner at the start of the clip. It has its own look, separate from captions.")
            h1, h2 = st.columns(2)
            with h1:
                st.slider("Hook text size", 18, 56, step=1, key="ls_hook_size")
                st.selectbox("Hook position", HOOK_POSITIONS, key="ls_hook_pos")
                st.checkbox("Bold hook text", key="ls_hook_bold")
                st.checkbox("ALL CAPS hook", key="ls_hook_upper")
                st.checkbox("Fade hook in and out", key="ls_hook_fade")
            with h2:
                st.color_picker("Hook text colour", key="ls_hook_text")
                st.color_picker("Hook box colour", key="ls_hook_box")
                st.slider("Hook box opacity (%)", 0, 100, step=5, key="ls_hook_box_op",
                          help="0 = no box, just text.")
        with tab_cap:
            st.caption("Captions are the spoken words. Black-box look uses the text and box colours; karaoke look uses text, highlight colour and outline.")
            st.selectbox("Caption look", CAPTION_LOOKS, key="ls_caption_look")
            c1, c2 = st.columns(2)
            with c1:
                st.slider("Caption size", 20, 48, step=1, key="ls_cap_size")
                st.selectbox("Caption position", CAPTION_POSITIONS, key="ls_cap_pos")
                st.checkbox("Bold caption text", key="ls_cap_bold")
                st.checkbox("ALL CAPS captions", key="ls_cap_upper")
                st.slider("Karaoke outline thickness", 0.0, 8.0, step=0.2, key="ls_cap_outline",
                          help="Only used by the Creator Karaoke look.")
            with c2:
                st.color_picker("Caption text colour", key="ls_cap_text")
                st.color_picker("Caption box colour (black-box look)", key="ls_cap_box")
                st.slider("Caption box opacity (%)", 0, 100, step=5, key="ls_cap_box_op")
                st.color_picker("Highlight colour (karaoke look)", key="ls_cap_hl")

        with st.expander("💾 My own looks (save / delete)", expanded=False):
            name_in = st.text_input("Name for this look", key=f"{prefix}_new_look_name", placeholder="e.g. Brand A shorts")
            sv_a, sv_b = st.columns(2)
            with sv_a:
                if st.button("💾 Save current look", key=f"{prefix}_save_look_btn", width="stretch"):
                    nm = re.sub(r"\s+", " ", str(name_in or "")).strip()[:40]
                    if not nm:
                        st.warning("Type a name first.")
                    else:
                        # capture what is on screen right now (widgets are the source of truth)
                        snap = {}
                        for canon in LOOK_CAPTURE_KEYS:
                            wk = LS_KEYS.get(canon)
                            snap[canon] = ss.get(wk) if (wk and wk in ss) else ss.get(canon)
                        custom = dict(ss.get("custom_looks") or {})
                        custom[nm] = snap
                        ss["custom_looks"] = custom
                        save_workspace_state(checkpoint_label="custom_look_saved")
                        st.success(f"Saved look “{nm}”. Pick it in *Look preset* (shown with ★).")
            with sv_b:
                st.button("🗑️ Delete selected ★ look", key=f"{prefix}_del_look_btn", width="stretch",
                          on_click=_cb_delete_look, args=(sel_key,),
                          disabled=not str(ss.get(sel_key) or "").startswith("★ "))

    # Widgets are the live values; mirror them into the settings the renderer reads.
    for canon, wk in LS_KEYS.items():
        if wk in ss:
            ss[canon] = ss[wk]
    ss["logo_size_pct"] = float(ss["logo_size_pct"])
    ss["logo_opacity"] = int(ss["logo_opacity"])
    ss["caption_outline"] = float(ss["caption_outline"])
    ss["_ls_sync"] = {canon: ss.get(canon) for canon in LS_KEYS}

    style_sig = json.dumps(
        {k: ss.get(k) for k in list(LS_KEYS) + ["logo_path", "vertical_fit_mode", "custom_hook_fallback"]},
        sort_keys=True, default=str,
    )
    prev_saved = ss.get("look_saved_sig")
    ss["look_saved_sig"] = style_sig
    if prev_saved is not None and prev_saved != style_sig:
        save_workspace_state(checkpoint_label="look_changed")

    with right:
        t_max = max(1.0, float((ss.get("video_info") or {}).get("duration") or 10.0) - 0.5)
        t_at = st.slider("Preview at (seconds into the active video)", 0.0, t_max, min(1.0, t_max), 0.5, key=f"{prefix}_prev_t")
        auto_prev = st.checkbox("Auto-refresh preview when I change something", value=True, key=f"{prefix}_auto_prev")
        go = st.button("👁️ Preview this look", type="primary", key=f"{prefix}_prev_btn", width="stretch")
        prev_sig = f"{style_sig}|{t_at:.1f}"
        has_video = bool(ss.get("source_video") and Path(ss["source_video"]).exists())
        want_auto = bool(auto_prev and ss.get("look_prev_sig") and ss.get("look_prev_sig") != prev_sig)
        if go and not has_video:
            st.info("Load a video first to preview.")
        elif (go or want_auto) and has_video:
            with st.spinner("Rendering preview..."):
                ss["look_preview_path"] = str(render_look_preview(ss["source_video"], t_at) or "")
            ss["look_prev_sig"] = prev_sig
        pp = ss.get("look_preview_path")
        if pp and Path(pp).exists():
            st.image(pp, caption="Preview (what your clips will look like)", width=300)
        else:
            st.caption("Press **Preview this look** to see a frame here.")


# ======================= BACKGROUND TRACK (MUSIC) =======================
# Paste this whole block into your app file, just ABOVE the line:   def sync_auto_clip_count(source_key: str):
# (The numbered edits that connect it are listed in the reply / README.)
#
# What it does
#  * You upload ONE track (any length). Before clipping: it is added automatically to every new clip.
#    After clipping: Stage 7 adds / replaces / removes it on clips you already extracted.
#  * Track longer than the clip  -> it picks the strongest steady moment of the track that fits the clip length.
#    Track shorter than the clip -> it loops and fades out at the end.
#  * Sound check: it measures loudness (LUFS) of the original sound and of the chosen moment, then sets the track
#    that many dB BELOW the original, ducks it automatically while someone talks, fades in/out, and limits peaks.
#  * Quality: the VIDEO stream is copied bit-for-bit (-c:v copy). Container / extension / resolution / fps never change.
#    Only the audio is re-encoded (AAC 256k, same sample rate as the clip).

MUSIC_DEFAULTS = {
    "music_path": None,
    "music_name": None,
    "music_under_db": 14.0,          # how far BELOW the original sound the track sits
    "music_duck": True,              # lower the track automatically while the original sound is loud (speech)
    "music_fade_s": 1.0,
    "music_moment_mode": "Auto (best moment)",
    "music_manual_start": 0.0,
    "music_auto_apply": True,        # add the track automatically to every newly rendered clip
    "music_replace_original": False, # True = drop the original sound, track only
    "music_normalize_voice": False,  # level the voice first so dialogue sits clearly (peaks about -3 dB)
    "music_mix_preset": "Balanced · music 14 dB under the original",
}
MUSIC_MIX_PRESETS = [
    ("Balanced · music 14 dB under the original", 14.0, False),
    ("Podcast clarity · voice normalised, music about 22 dB under", 22.0, True),
    ("Custom (use the sliders)", None, None),
]
MUSIC_MOMENT_MODES = ["Auto (best moment)", "Manual start"]
MUSIC_STATE_KEYS = list(MUSIC_DEFAULTS.keys())
MUSIC_EXTS = ["mp3", "wav", "m4a", "aac", "ogg", "flac", "opus"]
STATE_FIELDS += MUSIC_STATE_KEYS


def music_ready() -> bool:
    p = st.session_state.get("music_path")
    return bool(p and Path(p).exists())


def _audio_sample_rate(path: str, default: int = 44100) -> int:
    try:
        p = run_cmd([
            "ffprobe", "-v", "error", "-select_streams", "a:0",
            "-show_entries", "stream=sample_rate", "-of", "default=nw=1:nk=1", str(path),
        ], timeout=30)
        v = int((p.stdout or "").strip().splitlines()[0])
        return v if 8000 <= v <= 96000 else default
    except Exception:
        return default


def measure_lufs(path: str, start: float = 0.0, dur: float | None = None) -> float | None:
    """Integrated loudness (LUFS) of a file/section. None if there is no usable audio."""
    cmd = ["ffmpeg", "-hide_banner", "-nostats", "-ss", f"{max(0.0, float(start)):.2f}"]
    if dur:
        cmd += ["-t", f"{max(0.5, float(dur)):.2f}"]
    cmd += ["-i", str(path), "-vn", "-af", "loudnorm=I=-16:TP=-1.5:LRA=11:print_format=json", "-f", "null", "-"]
    try:
        p = run_cmd(cmd, timeout=240)
    except Exception:
        return None
    m = re.search(r'\{[^{}]*"input_i"[^{}]*\}', p.stderr or "", re.S)
    if not m:
        return None
    try:
        v = float(json.loads(m.group(0))["input_i"])
    except Exception:
        return None
    return v if (v == v and v > -70.0) else None


def pick_music_start(track_path: str, track_dur: float, clip_dur: float,
                     mode: str = "Auto (best moment)", manual_start: float = 0.0) -> tuple[float, bool]:
    """(start second inside the track, needs_loop). Longer track -> best moment; shorter -> loop from 0."""
    clip_dur = max(0.5, float(clip_dur))
    track_dur = max(0.5, float(track_dur))
    if track_dur < clip_dur - 0.3:
        return 0.0, True
    max_s = max(0.0, track_dur - clip_dur)
    if max_s <= 0.3:
        return 0.0, False
    if str(mode).startswith("Manual"):
        return round(max(0.0, min(max_s, float(manual_start or 0.0))), 1), False

    prof = None
    try:
        prof = compute_energy_profile(track_path, track_dur, True)
    except Exception:
        prof = None
    lo = min(max_s, track_dur * 0.05)                        # skip the very start (intro)
    hi = max(lo, min(max_s, track_dur * 0.95 - clip_dur))    # and the very end (outro)
    if not prof or len(prof) < 3:
        return round(min(max_s, max(lo, track_dur * 0.25)), 1), False

    n = len(prof)
    arr = [float(x) for x in prof] + [float(prof[-1])] * 2
    pre = [0.0]
    pre2 = [0.0]
    for v in arr:
        pre.append(pre[-1] + v)
        pre2.append(pre2[-1] + v * v)
    w = max(1, int(round(clip_dur)))
    best_s, best_sc = float(math.ceil(lo)), -1e9
    s = float(math.ceil(lo))
    while s <= hi + 1e-6:
        i0 = int(s)
        i1 = min(len(arr), i0 + w)
        span = max(1, i1 - i0)
        mean = (pre[i1] - pre[i0]) / span
        var = max(0.0, (pre2[i1] - pre2[i0]) / span - mean * mean)
        # strong AND steady (no long silent gaps / no sudden spikes); a tiny bias to later-than-intro
        sc = mean - 0.35 * math.sqrt(var) + 0.02 * (s / max(1.0, track_dur))
        if sc > best_sc:
            best_sc, best_s = sc, s
        s += 1.0
    return round(max(0.0, min(max_s, best_s)), 1), False


def _clamp(v: float, a: float, b: float) -> float:
    return max(a, min(b, v))


def mix_music_into_file(base: str, out_path: str, music: str, start: float, clip_dur: float, loop: bool,
                        gain_db: float, duck: bool, fade_s: float, replace_original: bool,
                        has_orig_audio: bool, normalize_voice: bool = False) -> tuple[bool, str]:
    """Video stream is COPIED. Only audio is rebuilt. Same container as the input."""
    sr = _audio_sample_rate(base) if has_orig_audio else 44100
    fmt = f"aformat=sample_fmts=fltp:sample_rates={sr}:channel_layouts=stereo"
    D = max(0.5, float(clip_dur))
    fi = _clamp(float(fade_s), 0.0, D / 4.0)
    fo = _clamp(float(fade_s) * 1.5, 0.0, D / 3.0)
    fades = ""
    if fi > 0.05:
        fades += f",afade=t=in:st=0:d={fi:.2f}"
    if fo > 0.05:
        fades += f",afade=t=out:st={max(0.0, D - fo):.2f}:d={fo:.2f}"
    music_chain = f"[1:a]{fmt},atrim=0:{D:.2f},asetpts=PTS-STARTPTS,volume={gain_db:.2f}dB{fades}[m]"

    use_orig = bool(has_orig_audio and not replace_original)
    vn = "loudnorm=I=-16:TP=-3:LRA=9,aresample=48000," if (normalize_voice and use_orig) else ""   # voice peaks stay under -3 dB
    if use_orig and duck:
        graph = (
            f"[0:a]{vn}{fmt},apad=whole_dur={D:.2f},asplit=2[o1][o2];{music_chain};"
            f"[m][o2]sidechaincompress=threshold=0.035:ratio=6:attack=15:release=400[md];"
            f"[o1][md]amix=inputs=2:duration=first:dropout_transition=0,volume=2,alimiter=limit=0.95[aout]"
        )
    elif use_orig:
        graph = (
            f"[0:a]{vn}{fmt},apad=whole_dur={D:.2f}[o1];{music_chain};"
            f"[o1][m]amix=inputs=2:duration=first:dropout_transition=0,volume=2,alimiter=limit=0.95[aout]"
        )
    else:
        graph = f"{music_chain};[m]alimiter=limit=0.95[aout]"

    ext = Path(out_path).suffix.lower()
    if ext == ".webm":
        acodec = ["-c:a", "libopus", "-b:a", "192k"]
    else:
        acodec = ["-c:a", "aac", "-b:a", "256k"]
    cmd = ["ffmpeg", "-y", "-i", str(base)]
    if loop:
        cmd += ["-stream_loop", "-1"]
    cmd += ["-ss", f"{max(0.0, start):.2f}", "-t", f"{D:.2f}", "-i", str(music),
            "-filter_complex", graph, "-map", "0:v:0", "-map", "[aout]",
            "-c:v", "copy", *acodec, "-ar", str(sr), "-t", f"{D:.2f}"]
    if ext in {".mp4", ".mov", ".m4v"}:
        cmd += ["-movflags", "+faststart"]
    cmd += [str(out_path)]
    res = run_cmd(cmd, timeout=900)
    if res.returncode != 0 or not Path(out_path).exists() or Path(out_path).stat().st_size == 0:
        Path(out_path).unlink(missing_ok=True)
        return False, (res.stderr or "")[-1500:] or "FFmpeg could not add the track."
    return True, "ok"


def apply_music_to_clip(clip_rec: dict) -> tuple[dict, str]:
    """Add / replace the background track on one finished clip. Returns (updated clip record, message)."""
    ss = st.session_state
    if not music_ready():
        return clip_rec, "Skipped (upload a background track first)."
    cur = clip_rec.get("path") or ""
    if not cur or not Path(cur).exists():
        return clip_rec, "Skipped (clip file not found)."
    if not ffmpeg_ready():
        return clip_rec, "Skipped (FFmpeg not available)."

    meta = dict(clip_rec.get("meta") or {})
    last_out = meta.get("music_out_path")
    pre = meta.get("pre_music_path")
    note = ""
    if last_out and cur == last_out and pre and Path(pre).exists():
        base = pre                                  # re-apply from the clean (no-music) version
    else:
        base = cur                                  # fresh clip (or edited after music: mix on top of what is there)
        if meta.get("music_applied") and last_out and cur != last_out:
            note = " (clip was edited after the first track; the new track was mixed on top)"

    try:
        binfo = probe_video(base)
        clip_dur = max(0.5, float(binfo.get("duration") or 0.5))
        has_audio = bool(binfo.get("has_audio", True))
        music = str(ss["music_path"])
        track_dur = float(probe_video(music).get("duration") or 0.0)
        if track_dur < 1.0:
            return clip_rec, "Skipped (the track looks empty or unreadable)."

        replace = bool(ss.get("music_replace_original", False))
        start, loop = pick_music_start(music, track_dur, clip_dur,
                                       str(ss.get("music_moment_mode", MUSIC_MOMENT_MODES[0])),
                                       float(ss.get("music_manual_start", 0.0) or 0.0))
        sec_len = clip_dur if loop else min(clip_dur, max(0.5, track_dur - start))
        m_lufs = measure_lufs(music, start, sec_len)
        norm_voice = bool(ss.get("music_normalize_voice", False)) and has_audio and not replace
        o_lufs = measure_lufs(base) if (has_audio and not replace) else None
        if norm_voice:
            o_lufs = -16.0                                   # voice is levelled to about -16 LUFS first
        under = float(ss.get("music_under_db", 14.0))
        target = (o_lufs - under) if o_lufs is not None else -16.0   # no original sound -> normal streaming level
        gain_db = _clamp(target - m_lufs, -35.0, 15.0) if m_lufs is not None else -6.0

        ws_dir = workspace_dir(ss.get("workspace_key", "default"))
        ext = Path(base).suffix or ".mp4"
        out_p = ws_dir / f"{safe_name(Path(base).stem)}_music_{next(tempfile._get_candidate_names())}{ext}"
        ok, err = mix_music_into_file(
            base, str(out_p), music, start, clip_dur, loop, gain_db,
            bool(ss.get("music_duck", True)), float(ss.get("music_fade_s", 1.0)),
            replace, has_audio, norm_voice,
        )
        if not ok:
            return clip_rec, f"Track not added (your clip was kept safe): {err}"
        if last_out and last_out != str(out_p) and last_out != pre and Path(last_out).exists() and last_out != base:
            Path(last_out).unlink(missing_ok=True)     # drop the previous music version, keep the clean one

        meta.update({
            "music_applied": True,
            "music_name": ss.get("music_name") or Path(music).name,
            "music_start": start,
            "music_looped": bool(loop),
            "music_gain_db": round(gain_db, 1),
            "music_under_db": under if (o_lufs is not None) else None,
            "voice_normalized": bool(norm_voice),
            "music_out_path": str(out_p),
            "pre_music_path": pre if (last_out and cur == last_out and pre) else base,
        })
        updated = dict(clip_rec)
        updated["path"] = str(out_p)
        updated["meta"] = meta
        how = "looped (track shorter than clip)" if loop else f"moment {start:.1f}s–{start + clip_dur:.1f}s of the track"
        lvl = f"{gain_db:+.1f} dB" + (f", {under:.0f} dB under the original" if o_lufs is not None else ", standard level")
        gc.collect()
        return updated, f"Track added: {how}, level {lvl}{note}."
    except Exception as exc:
        return clip_rec, f"Track not added (your clip was kept safe): {exc}"


def remove_music_from_clip(clip_rec: dict) -> tuple[dict, str]:
    meta = dict(clip_rec.get("meta") or {})
    pre, out = meta.get("pre_music_path"), meta.get("music_out_path")
    if not meta.get("music_applied"):
        return clip_rec, "No track on this clip."
    if not (pre and Path(pre).exists() and out and clip_rec.get("path") == out):
        return clip_rec, "Cannot remove cleanly (the clip was edited after the track was added)."
    Path(out).unlink(missing_ok=True)
    updated = dict(clip_rec)
    updated["path"] = pre
    for k in ("music_applied", "music_out_path", "pre_music_path", "music_start", "music_looped", "music_gain_db", "music_name", "music_under_db", "voice_normalized"):
        meta.pop(k, None)
    updated["meta"] = meta
    return updated, "Track removed (original sound restored)."


def maybe_apply_music(clip_rec: dict) -> tuple[dict, str]:
    """Call right after a clip is rendered. Does nothing unless a track is loaded and auto-add is on."""
    if st.session_state.get("music_auto_apply", True) and music_ready():
        return apply_music_to_clip(clip_rec)
    return clip_rec, ""


def _cb_music_preset(prefix: str) -> None:
    ss = st.session_state
    name = ss.get(f"{prefix}_mixpreset")
    ss["music_mix_preset"] = name
    p = next((x for x in MUSIC_MIX_PRESETS if x[0] == name), None)
    if p and p[1] is not None:
        ss["music_under_db"], ss["music_normalize_voice"], ss["music_duck"] = p[1], p[2], True
        ss[f"{prefix}_under"], ss[f"{prefix}_norm"], ss[f"{prefix}_duck"] = p[1], p[2], True


@ui_fragment
def render_music_panel(prefix: str = "mus", clip_len: float | None = None) -> None:
    """Upload + settings. Values are stored in session_state (music_*), so every page shares them."""
    ss = st.session_state
    st.markdown("#### 🎵 Background Track")
    st.caption(
        "Add one track under the video sound. If the track is longer than the clip, the best steady moment is chosen "
        "automatically; the sound is levelled under the original and ducks when someone speaks. "
        "The picture is never re-encoded, so video quality, size and format stay exactly the same."
    )
    up = st.file_uploader("Upload track (MP3, WAV, M4A, AAC, OGG, FLAC)", type=MUSIC_EXTS, key=f"{prefix}_music_up")
    if up and st.button("💾 Use this track", key=f"{prefix}_music_save", width="stretch"):
        try:
            p = save_upload(up)
            inf = probe_video(str(p))
            if not inf.get("has_audio") or float(inf.get("duration") or 0) < 1.0:
                p.unlink(missing_ok=True)
                raise ValueError("That file has no readable audio.")
            ss["music_path"] = str(p)
            ss["music_name"] = up.name
            save_workspace_state(checkpoint_label="music_saved")
            st.success(f"Track saved: {up.name} ({fmt_time(inf['duration'])}).")
        except Exception as exc:
            st.error(f"Track error: {exc}")

    if not music_ready():
        st.info("No track yet. Upload one to enable it before clipping or on clips you already extracted.")
        return

    track_dur = 0.0
    try:
        track_dur = float(probe_video(ss["music_path"]).get("duration") or 0)
    except Exception:
        pass
    h1, h2 = st.columns([3, 1])
    with h1:
        st.caption(f"Active track: **{ss.get('music_name') or Path(ss['music_path']).name}** · {fmt_time(track_dur)}")
    with h2:
        if st.button("✖ Remove track", key=f"{prefix}_music_clear", width="stretch"):
            ss["music_path"] = None
            ss["music_name"] = None
            save_workspace_state(checkpoint_label="music_cleared")
            st.rerun()
    st.audio(ss["music_path"])

    names_mp = [p[0] for p in MUSIC_MIX_PRESETS]
    cur_mp = ss.get("music_mix_preset") if ss.get("music_mix_preset") in names_mp else names_mp[0]
    st.selectbox("Mix preset", names_mp, index=names_mp.index(cur_mp), key=f"{prefix}_mixpreset",
                 on_change=_cb_music_preset, args=(prefix,),
                 help="Podcast clarity: the voice is levelled first and the track sits far under it.")
    c1, c2 = st.columns(2)
    with c1:
        ss["music_under_db"] = float(st.slider(
            "Track level under the original sound (dB)", 0.0, 30.0, float(ss.get("music_under_db", 14.0)), 1.0,
            key=f"{prefix}_under", help="Bigger = quieter track. 12–18 dB is a normal background level.",
        ))
        ss["music_fade_s"] = float(st.slider(
            "Fade in / out (seconds)", 0.0, 4.0, float(ss.get("music_fade_s", 1.0)), 0.5, key=f"{prefix}_fade",
        ))
        ss["music_duck"] = bool(st.checkbox(
            "Auto-lower track while the original sound is loud (speech)",
            value=bool(ss.get("music_duck", True)), key=f"{prefix}_duck",
        ))
        ss["music_normalize_voice"] = bool(st.checkbox(
            "Normalise the voice first (clear dialogue)",
            value=bool(ss.get("music_normalize_voice", False)), key=f"{prefix}_norm",
        ))
    with c2:
        mode = st.radio("Which part of a long track?", MUSIC_MOMENT_MODES,
                        index=MUSIC_MOMENT_MODES.index(ss.get("music_moment_mode", MUSIC_MOMENT_MODES[0]))
                        if ss.get("music_moment_mode") in MUSIC_MOMENT_MODES else 0,
                        key=f"{prefix}_mode")
        ss["music_moment_mode"] = mode
        if mode.startswith("Manual"):
            ss["music_manual_start"] = float(st.number_input(
                "Start at (seconds in the track)", 0.0, max(0.0, track_dur - 1.0),
                float(min(ss.get("music_manual_start", 0.0), max(0.0, track_dur - 1.0))), 1.0, key=f"{prefix}_manual",
            ))
        ss["music_replace_original"] = bool(st.checkbox(
            "Replace the original sound (track only)",
            value=bool(ss.get("music_replace_original", False)), key=f"{prefix}_replace",
        ))
        ss["music_auto_apply"] = bool(st.checkbox(
            "Add automatically to every NEW clip I render",
            value=bool(ss.get("music_auto_apply", True)), key=f"{prefix}_auto",
        ))

    if clip_len and track_dur > 0:
        s, loop = pick_music_start(ss["music_path"], track_dur, float(clip_len),
                                   ss["music_moment_mode"], float(ss.get("music_manual_start", 0.0)))
        if loop:
            st.caption(f"Track is shorter than a {float(clip_len):.0f}s clip → it will loop and fade out at the end.")
        else:
            st.caption(f"Moment that will be used for a {float(clip_len):.0f}s clip: **{s:.1f}s → {s + float(clip_len):.1f}s** of the track.")
        if st.button("▶ Preview that moment", key=f"{prefix}_prev"):
            try:
                pv = workspace_dir(ss.get("workspace_key", "default")) / f"musicprev_{next(tempfile._get_candidate_names())}.mp3"
                dd = float(clip_len) if not loop else min(float(clip_len), track_dur)
                r = run_cmd(["ffmpeg", "-y", "-ss", f"{s:.2f}", "-t", f"{dd:.2f}", "-i", ss["music_path"],
                             "-vn", "-c:a", "libmp3lame", "-q:a", "4", str(pv)], timeout=120)
                if r.returncode == 0 and pv.exists():
                    ss["music_preview_path"] = str(pv)
            except Exception:
                pass
        pvp = ss.get("music_preview_path")
        if pvp and Path(pvp).exists():
            st.audio(pvp)


def render_stage7_music() -> None:
    """Stage 7: add / replace / remove the track on clips that are already extracted."""
    ss = st.session_state
    st.subheader("Stage 7 · Add a Track to Clips You Already Extracted")
    for m in ss.pop("music_msgs", []) or []:
        st.success(m)
    clips = ss.get("clips") or []
    first_len = None
    if clips and Path(clips[0].get("path", "")).exists():
        try:
            first_len = float(probe_video(clips[0]["path"]).get("duration") or 0) or None
        except Exception:
            first_len = None
    render_music_panel("s7", clip_len=first_len)
    if not clips:
        st.info("Extract at least one clip first, then add your track here.")
        return
    if not music_ready():
        return
    opts = ["All extracted clips"] + [f"Clip {i + 1}: {c['name']}" for i, c in enumerate(clips)]
    pick = st.selectbox("Apply to", opts, key="s7_target")
    idxs = list(range(len(clips))) if pick == opts[0] else [opts.index(pick) - 1]
    for i in idxs:
        meta = clips[i].get("meta") or {}
        if meta.get("music_applied"):
            st.caption(f"Clip {i + 1}: has a track ({meta.get('music_name')}, from {float(meta.get('music_start', 0)):.1f}s, "
                       f"{meta.get('music_gain_db')} dB)")
    b1, b2 = st.columns(2)
    msgs: list[str] = []
    with b1:
        if st.button("🎵 Add / replace track on selected", type="primary", width="stretch", key="s7_add_btn"):
            run_clip_batch(idxs, lambda c, _i: apply_music_to_clip(c), "Adding track", "music_added")
            st.rerun()
    with b2:
        if st.button("↩ Remove track from selected", width="stretch", key="s7_rm_btn"):
            run_clip_batch(idxs, lambda c, _i: remove_music_from_clip(c), "Removing track", "music_removed")
            st.rerun()
# ===================== END BACKGROUND TRACK (MUSIC) =====================


# ======================= IMPORT DOWNLOADED CLIPS =======================
IMPORT_VIDEO_EXTS = ["mp4", "mov", "mkv", "webm", "m4v"]


def build_imported_clip_record(video_path: str, display_name: str, srt_path: str | None = None) -> dict:
    """Turn a downloaded clip file into the same kind of clip record the app makes itself."""
    info = probe_video(str(video_path))
    dur = float(info.get("duration") or 0)
    w, h = int(info.get("width") or 0), int(info.get("height") or 0)
    if dur <= 0.1 or w <= 0 or h <= 0:
        raise ValueError("this file has no readable video.")
    if h > w:
        aspect = "9:16 Vertical" if abs(w / h - 9 / 16) < 0.06 else "4:5 Portrait"
    elif h == w:
        aspect = "1:1 Square"
    else:
        aspect = "16:9 Landscape"
    stem = Path(display_name).stem or "Imported clip"
    excerpt = ""
    cues = []
    if srt_path and Path(srt_path).exists():
        try:
            cues = parse_srt_file(srt_path)
            excerpt = normalize_english_subtitle_text(" ".join(c[2] for c in cues))[:600]
        except Exception:
            cues = []
    rec = {
        "name": f"{stem} ({aspect})",
        "path": str(video_path),
        "srt_path": str(srt_path) if (srt_path and cues) else None,
        "start": 0.0,
        "end": round(dur, 1),
        "aspect": aspect,
        "resolution": f"{w}x{h}",
        "meta": {
            "mode": "Imported Clip",
            "title": stem,
            "source_video_name": display_name,
            "hook": "",
            "transcript_excerpt": excerpt,
            "subtitles_burned_en": False,
            "actual_seconds": round(dur, 1),
        },
        "caption_style": "Hook / Viral",
        "youtube": "", "instagram": "", "facebook": "", "caption": "", "description": "",
    }
    if srt_path and cues:
        rec["external_srt_path"] = str(srt_path)
        rec["external_srt_name"] = Path(srt_path).name
    return rec


def render_import_clips_panel() -> None:
    """Put back clips you downloaded earlier (e.g. after losing the workspace) so you can still add a track,
    logo, subtitles and captions to them."""
    ss = st.session_state
    for m in ss.pop("imp_msgs", []) or []:
        st.success(m)
    ctr = int(ss.get("imp_ctr", 0))
    with st.expander("📥 Import clips you already downloaded (lost your workspace? start here)",
                     expanded=not bool(ss.get("clips"))):
        st.caption(
            "Upload the clip file(s) you downloaded before. They join **Videos Extracted** like normal clips, so you can "
            "add a background track (Stage 7), stamp a logo, burn subtitles and write captions. "
            "Nothing is re-encoded just by importing."
        )
        vids = st.file_uploader("Downloaded clip(s)", type=IMPORT_VIDEO_EXTS, accept_multiple_files=True,
                                key=f"imp_clips_up_{ctr}")
        srts = st.file_uploader("Optional: matching subtitle file(s) (.SRT), same name as the clip",
                                type=["srt"], accept_multiple_files=True, key=f"imp_clips_srt_{ctr}")
        if vids and st.button(f"📥 Import {len(vids)} clip(s) into this workspace", type="primary",
                              width="stretch", key=f"imp_clips_btn_{ctr}"):
            srt_by_stem = {Path(s.name).stem.lower(): s for s in (srts or [])}
            msgs: list[str] = []
            added = 0
            with st.spinner("Importing clips..."):
                for f in vids:
                    try:
                        if getattr(f, "size", 0) > MAX_UPLOAD_MB * 1024 * 1024:
                            raise ValueError(f"over the {MAX_UPLOAD_MB} MB limit.")
                        vp = save_upload(f)
                        srt_file = srt_by_stem.get(Path(f.name).stem.lower())
                        if srt_file is None and len(vids) == 1 and len(srts or []) == 1:
                            srt_file = srts[0]
                        sp = save_upload(srt_file, suffix=".srt") if srt_file else None
                        try:
                            rec = build_imported_clip_record(str(vp), f.name, str(sp) if sp else None)
                        except Exception:
                            Path(vp).unlink(missing_ok=True)
                            if sp:
                                Path(sp).unlink(missing_ok=True)
                            raise
                        ss["clips"].append(rec)
                        added += 1
                        msgs.append(f"Imported {f.name} ({rec['aspect']}, {fmt_time(rec['end'])})"
                                    + (" with subtitles" if rec.get("external_srt_path") else "") + ".")
                    except Exception as exc:
                        st.error(f"{f.name}: {exc}")
            if added:
                save_workspace_state(checkpoint_label="clips_imported")
                ss["imp_msgs"] = msgs
                ss["imp_ctr"] = ctr + 1      # fresh uploaders, so a second click can't import the same files twice
                st.rerun()
# ===================== END IMPORT DOWNLOADED CLIPS =====================


# ======================= CAMPAIGN PRESETS (hooks · captions · text watermark · safe text · QA) =======================
HOOK_TEMPLATES = [
    # (menu name, on-screen label, opening line, audience)
    ("Fitness & Discipline (SFW)", "🦐⭐ Fitness", "Her daily routine is stricter than most pro athletes.", "SFW"),
    ("Behind the Scenes (SFW)", "👀🎬 Behind The Scenes", "What nobody sees before the cameras even roll.", "SFW"),
    ("Mindset & Hustle (SFW)", "⚡🧠 Real Talk", "The rule that changed how she handles pressure.", "SFW"),
    ("Bold Confession / Spicier (X · Unfiltered)", "🔥👀 No Filter", "She said the quiet part out loud on camera.", "X"),
    ("Story / Twist (Both)", "🚨🤯 Wait For It", "It started normal, then took a sharp turn.", "Both"),
]
HOOK_CUSTOM = "✍️ Custom (type my own)"
HOOK_USE_MODES = ["On-screen label", "Opening line"]

CAPTION_TEMPLATES = [
    ("1 · Fitness / Routine angle",
     "{guest} has a CRAZY fitness routine 👀🔥 Full episode on {show}. Tap {ig} for more.",
     "{guest} has a CRAZY fitness routine 👀🔥 Full conversation on {show} via {x}"),
    ("2 · Curiosity / Story angle",
     "{guest} didn't hold back about what goes on behind the scenes 👀✨ Catch more on {show} — {ig} for more.",
     "{guest} didn't hold back about what goes on behind the scenes 👀🔥 Watch the full episode of {show} via {x}"),
    ("3 · Punchy / Bold angle",
     "{guest} brings serious energy on {show} 🔥⚡ More moments with {ig} for more.",
     "{guest} brings serious energy on {show} 🔥⚡ Full episode via {x}"),
    ("4 · Mindset / Lesson angle",
     "{guest} shares a mindset shift you won't forget 🧠🔥 Hear the rest on {show} — {ig} for more.",
     "{guest} shares a mindset shift you won't forget 🧠🔥 Tune in to {show} via {x}"),
    ("5 · Spicier / Unfiltered angle (IG stays SFW)",
     "{guest} gets real about the industry on {show} 👀🔥 More clips from {ig} for more.",
     "{guest} goes unfiltered on the industry on {show} 🔥👀 Full clip via {x}"),
]
CAPTION_CUSTOM = "✍️ Custom (write my own)"

WM_TEXT_POSITIONS = ["Bottom centre (clears app buttons)", "Bottom left", "Bottom right", "Top centre"]
EDIT_VERSIONS = ["Instagram · SFW (censor explicit words on screen)", "X · Full (no censoring)"]

PRESET_DEFAULTS = {
    "auto_clean_bars": True,
    "wm_text_enabled": False,
    "wm_text": "",
    "wm_text_opacity": 35,
    "wm_text_size": 22,
    "wm_text_pos": WM_TEXT_POSITIONS[0],
    "wm_text_strip_at": True,
    "edit_version": EDIT_VERSIONS[1],
    "sfw_censor": False,
    "sfw_extra_words": "",
    "cp_guest": "",
    "cp_show": "",
    "cp_ig_handle": "",
    "cp_x_handle": "",
}
PRESET_STATE_KEYS = list(PRESET_DEFAULTS.keys())
STATE_FIELDS += PRESET_STATE_KEYS


# ======================= REMOVE ORIGINAL HOOKS (used while extracting) =======================
# Videos downloaded from different places usually carry THEIR OWN hook (banner / opening line).
# While extracting, this feature (1) never picks footage from the opening seconds of any source video,
# (2) can blur or black-out the area where the old banner sits, and (3) makes the hook banner on every
# clip YOUR hook (the one typed in "Your custom hook"), so the final clip only shows your hook.
SRC_HOOK_DEFAULTS = {
    "src_hook_remove": True,
    "src_hook_skip_s": 8.0,
    "src_hook_cover": False,
    "src_hook_cover_pos": "Top",
    "src_hook_cover_pct": 22,
    "src_hook_cover_style": "Blur",
}
SRC_HOOK_COVER_POSITIONS = ["Top", "Upper third", "Center", "Bottom"]
SRC_HOOK_COVER_STYLES = ["Blur", "Solid black"]
SRC_HOOK_KEYS = list(SRC_HOOK_DEFAULTS.keys())
STATE_FIELDS += SRC_HOOK_KEYS


def src_hook_skip_seconds(duration: float) -> float:
    """Seconds at the start of a source video that are never used (the original hook lives there)."""
    ss = st.session_state
    if not ss.get("src_hook_remove", True):
        return 0.0
    try:
        want = float(ss.get("src_hook_skip_s", 8.0) or 0.0)
    except (TypeError, ValueError):
        want = 8.0
    want = max(0.0, min(60.0, want))
    dur = max(0.0, float(duration or 0.0))
    cap = max(0.0, min(dur * 0.4, dur - 3.0))   # short videos: always keep enough footage to work with
    return round(min(want, cap), 1)


def src_hook_cover_filter(in_label: str, out_label: str, src_w: int, src_h: int) -> str | None:
    """Filter chunk that blurs / blacks out the band where the source's old hook banner sits."""
    ss = st.session_state
    if not (ss.get("src_hook_remove", True) and ss.get("src_hook_cover", False)):
        return None
    try:
        pct = max(8, min(45, int(ss.get("src_hook_cover_pct", 22))))
    except (TypeError, ValueError):
        pct = 22
    h = max(2, int(src_h or 720))
    band_h = max(8, (int(h * pct / 100.0) // 2) * 2)
    pos = str(ss.get("src_hook_cover_pos") or "Top")
    if pos.startswith("Upper"):
        y = (int(h * 0.12) // 2) * 2
    elif pos.startswith("Center"):
        y = ((h - band_h) // 4) * 2
    elif pos.startswith("Bottom"):
        y = h - band_h
    else:
        y = 0
    y = max(0, min(h - band_h, y))
    if str(ss.get("src_hook_cover_style") or "Blur").startswith("Solid"):
        return f"[{in_label}]drawbox=x=0:y={y}:w=iw:h={band_h}:color=black@1:t=fill[{out_label}]"
    return (
        f"[{in_label}]split[{out_label}_a][{out_label}_b];"
        f"[{out_label}_b]crop=iw:{band_h}:0:{y},gblur=sigma=28:steps=2,eq=brightness=-0.10[{out_label}_c];"
        f"[{out_label}_a][{out_label}_c]overlay=0:{y}[{out_label}]"
    )


def own_hook_text() -> str:
    """YOUR hook (from 'Your custom hook') when the remove-original-hooks feature is on, else ''."""
    ss = st.session_state
    if not ss.get("src_hook_remove", True):
        return ""
    return normalize_english_subtitle_text(str(ss.get("custom_hook_fallback") or ""))[:64]


def cand_hook_key(cand: dict, idx: int) -> str:
    """Per-clip hook box key. It changes when YOUR hook text changes, so the boxes pick up the new hook."""
    own = own_hook_text()
    tag = (re.sub(r"[^a-z0-9]", "", own.lower())[:24] + str(len(own))) if own else "auto"
    return f"sec3_cand_hook_{cand.get('cid', idx)}_{tag}"


def render_src_hook_panel(prefix: str = "sh", slots: list[dict] | None = None) -> None:
    ss = st.session_state
    for k, v in SRC_HOOK_DEFAULTS.items():
        if ss.get(k) is None:
            ss[k] = v
    ss["src_hook_skip_s"] = float(ss["src_hook_skip_s"])
    ss["src_hook_cover_pct"] = int(ss["src_hook_cover_pct"])
    if ss.get("src_hook_cover_pos") not in SRC_HOOK_COVER_POSITIONS:
        ss["src_hook_cover_pos"] = SRC_HOOK_COVER_POSITIONS[0]
    if ss.get("src_hook_cover_style") not in SRC_HOOK_COVER_STYLES:
        ss["src_hook_cover_style"] = SRC_HOOK_COVER_STYLES[0]

    with st.expander("🧹 Remove the hooks already in my videos · use ONLY my hook", expanded=bool(ss.get("src_hook_remove"))):
        st.caption(
            "Videos from different places each come with their own hook. Turn this on and the extractor skips that opening part "
            "of every video, can hide the old banner, and puts YOUR hook on every clip."
        )
        st.checkbox("Remove original hooks while extracting", key="src_hook_remove")
        if not ss.get("src_hook_remove"):
            return
        st.slider(
            "Original hook length (seconds cut from the start of EVERY source video)",
            0.0, 30.0, step=0.5, key="src_hook_skip_s",
            help="Clips are never taken from this opening part. Set it a little longer than the hook in your videos.",
        )
        st.checkbox(
            "Also hide the old hook banner (only if it stays on screen after the opening)",
            key="src_hook_cover",
            help="Blurs or blacks out one band of every source frame, for the whole clip.",
        )
        if ss.get("src_hook_cover"):
            c1, c2, c3 = st.columns(3)
            with c1:
                st.selectbox("Where is the old banner?", SRC_HOOK_COVER_POSITIONS, key="src_hook_cover_pos")
            with c2:
                st.slider("Band height (% of video height)", 8, 45, key="src_hook_cover_pct")
            with c3:
                st.selectbox("Hide it with", SRC_HOOK_COVER_STYLES, key="src_hook_cover_style")
        for sl in slots or []:
            d = float((sl.get("info") or {}).get("duration") or 0.0)
            if d <= 0:
                continue
            sk = src_hook_skip_seconds(d)
            note = f"first **{sk:.1f}s** skipped"
            if sk + 0.05 < float(ss.get("src_hook_skip_s", 8.0)):
                note += " (shortened so this short video keeps enough footage)"
            st.caption(f"• {str(sl.get('name') or 'video')[:34]} · {fmt_time(d)} · {note}")
        mine = own_hook_text()
        if mine:
            st.success(f"Every clip will carry YOUR hook: “{mine}”. You can still edit it per clip below.")
        else:
            st.info(
                "No custom hook typed yet. Each clip gets its own new hook written from its own moments (never the old one). "
                "To put the SAME hook of yours on every clip, type it in **Your custom hook** at the top."
            )
# ===================== END REMOVE ORIGINAL HOOKS =====================

SFW_STEMS = ["fuck", "shit", "bitch", "dick", "cock", "pussy", "porn", "sex", "nude", "naked", "tits", "boob",
             "slut", "whore", "orgasm", "blowjob", "horny", "nsfw", "bastard"]
SFW_EXACT = ["cum", "anal", "ass", "tit"]
IG_BANNED = ["follow", "link", "visit", "bio", "onlyfans"]


def sfw_censor_text(text: str, extra: str = "") -> str:
    """f*** / s*x style masking so Instagram's on-screen text scanner does not flag the clip."""
    pats = [r"\b(?:" + "|".join(SFW_STEMS) + r")\w*", r"\b(?:" + "|".join(SFW_EXACT) + r")\b"]
    extras = [re.escape(w.strip()) for w in re.split(r"[,\n]+", extra or "") if w.strip()]
    if extras:
        pats.append(r"\b(?:" + "|".join(extras) + r")\b")
    rx = re.compile("|".join(pats), re.I)

    def _mask(m):
        w = m.group(0)
        n = len(w)
        if n <= 2:
            return w[0] + "*" * (n - 1)
        if n == 3:
            return w[0] + "*" + w[-1]
        return w[0] + "*" * (n - 1)

    return rx.sub(_mask, str(text or ""))


def sfw_text(text: str) -> str:
    ss = st.session_state
    if ss.get("sfw_censor"):
        return sfw_censor_text(text, str(ss.get("sfw_extra_words") or ""))
    return text


def hook_banner_seconds(scope: str | None) -> float:
    s = str(scope or "")
    if s.startswith("3-Second"):
        return 3.0
    if s.startswith("8-Second"):
        return 8.0
    return 9999.0


def _wm_clean_text() -> str:
    ss = st.session_state
    txt = normalize_english_subtitle_text(str(ss.get("wm_text") or ""), ascii_only=True)
    if ss.get("wm_text_strip_at", True):
        txt = txt.replace("@", "")
    return txt.strip()


def wm_active() -> bool:
    """True when the text watermark is switched on AND has text."""
    return bool(st.session_state.get("wm_text_enabled") and _wm_clean_text())


def hook_wanted() -> bool:
    return bool(st.session_state.get("opt_hook_on", True))


def subs_wanted() -> bool:
    return bool(st.session_state.get("opt_subs_on", False))


def copy_wanted() -> bool:
    return bool(st.session_state.get("opt_copy_on", True))


def empty_copy_pack(style: str = "Hook / Viral") -> dict:
    return {"caption_style": style, "youtube": "", "instagram": "", "facebook": "", "caption": "", "description": ""}


def _cb_opt_sync(canon: str, wkey: str) -> None:
    st.session_state[canon] = bool(st.session_state.get(wkey))


def _opt_checkbox(label: str, canon: str, default: bool, help_txt: str) -> None:
    """Checkbox whose value lives in a normal session key, so it survives moving between pages."""
    ss = st.session_state
    wkey = f"w_{canon}"
    ss[wkey] = bool(ss.get(canon, default))
    st.checkbox(label, key=wkey, help=help_txt, on_change=_cb_opt_sync, args=(canon, wkey))


def render_overlay_options(prefix: str = "oo", show: tuple = ("hook", "subs", "wm", "copy")) -> None:
    """One switchboard for everything that is written on a video. Each item is optional."""
    ss = st.session_state
    with st.expander("🎚️ What goes on the video · every item is optional", expanded=True):
        st.caption("Not every video needs a hook, subtitles or text on screen. Untick what you do not want; it is left off new clips. "
                   "You can still switch it on or off for one single clip, before extracting and after.")
        cols = st.columns(len(show))
        i = 0
        if "hook" in show:
            with cols[i]:
                _opt_checkbox("🪝 Hook banner", "opt_hook_on", True, "The headline banner at the start of the clip.")
            i += 1
        if "subs" in show:
            with cols[i]:
                _opt_checkbox("💬 Subtitles / on-screen captions", "opt_subs_on", False,
                              "Burns the spoken words (or your uploaded SRT) into the picture.")
            i += 1
        if "wm" in show:
            with cols[i]:
                _opt_checkbox("💧 Text watermark", "wm_text_enabled", False,
                              "The small brand text. Type it in Quick presets → Text watermark.")
            i += 1
        if "copy" in show:
            with cols[i]:
                _opt_checkbox("✍️ Write social captions", "opt_copy_on", True,
                              "Writes the YouTube / Instagram / Facebook text for each clip. Off = left empty.")
            i += 1
        notes = []
        if "hook" in show and not ss.get("opt_hook_on", True):
            notes.append("Hook banner is **off**: new clips get no hook.")
        if "subs" in show:
            if not ss.get("opt_subs_on", False):
                notes.append("Subtitles are **off**." + (" An SRT is loaded; tick Subtitles to burn it in." if ss.get("full_srt_cues") else ""))
            elif not ss.get("full_srt_cues") and not any((s.get("transcript") for s in (ss.get("source_videos") or []))):
                notes.append("Subtitles are on. With no SRT and no speech transcript they are built from the clip text.")
        if "wm" in show:
            if ss.get("wm_text_enabled") and not _wm_clean_text():
                notes.append("Text watermark is on but empty. Type the text in Quick presets → Text watermark.")
            elif not ss.get("wm_text_enabled"):
                notes.append("Text watermark is **off**.")
        for n in notes:
            st.caption("• " + n)


def text_watermark_filter(out_w: int, out_h: int, temp_files: list) -> str | None:
    """drawtext filter for the plain-text watermark (e.g. mumwhisperer, no @, 35% opacity, small, near the bottom)."""
    ss = st.session_state
    if not ss.get("wm_text_enabled"):
        return None
    txt = _wm_clean_text()
    if not txt:
        return None
    scale = max(0.75, min(2.0, float(out_h) / 1280.0))
    px = max(12, min(80, int(round(float(ss.get("wm_text_size", 22)) * scale))))
    op = max(0.05, min(1.0, float(ss.get("wm_text_opacity", 35)) / 100.0))
    margin = int(round(140 * scale))                 # clears the short-form app buttons / caption area
    pos = str(ss.get("wm_text_pos") or WM_TEXT_POSITIONS[0])
    if pos.startswith("Bottom left"):
        x, y = "w*0.05", f"h-th-{margin}"
    elif pos.startswith("Bottom right"):
        x, y = "w-text_w-w*0.05", f"h-th-{margin}"
    elif pos.startswith("Top"):
        x, y = "(w-text_w)/2", f"h*0.05"
    else:
        x, y = "(w-text_w)/2", f"h-th-{margin}"
    tp = WORK_DIR / f"wm_{next(tempfile._get_candidate_names())}.txt"
    tp.write_text(txt, encoding="utf-8")
    temp_files.append(tp)
    font = find_system_font(bold=False)
    font_opt = f":fontfile='{font}'" if font else ""
    return (
        f"drawtext=textfile='{escape_ffmpeg_path(tp)}'{font_opt}:fontcolor=white@{op:.2f}:fontsize={px}:"
        f"x={x}:y={y}:shadowcolor=black@{op * 0.6:.2f}:shadowx=1:shadowy=1"
    )


def stamp_text_watermark_onto_clip(clip_rec: dict) -> tuple[dict, str]:
    """Add the text watermark to a clip that already exists (video is re-encoded once at very high quality)."""
    ss = st.session_state
    src = clip_rec.get("path") or ""
    if not src or not Path(src).exists():
        return clip_rec, "Skipped (clip file not found)."
    meta = dict(clip_rec.get("meta") or {})
    cur_txt = _wm_clean_text() if ss.get("wm_text_enabled") else ""
    if not cur_txt:
        return clip_rec, "Skipped (turn on the text watermark and type the text first)."
    if meta.get("wm_text") == cur_txt:
        return clip_rec, "Already has this text watermark."
    try:
        info = probe_video(src)
        w, h = int(info.get("width") or 720), int(info.get("height") or 1280)
    except Exception:
        w, h = 720, 1280
    tmp: list = []
    out = workspace_dir(ss.get("workspace_key", "default")) / f"{safe_name(Path(src).stem)}_wm_{next(tempfile._get_candidate_names())}{Path(src).suffix or '.mp4'}"
    try:
        vf = text_watermark_filter(w, h, tmp)
        ok, err = encode_filtered_clip(src, out, vf=vf, crf=16, preset="medium")
        if not ok:
            return clip_rec, "Watermark failed (clip kept safe): " + err[-600:]
    finally:
        for t in tmp:
            Path(t).unlink(missing_ok=True)
    updated = dict(clip_rec)
    updated["path"] = str(out)
    meta["wm_text"] = cur_txt
    meta["wm_opacity"] = int(ss.get("wm_text_opacity", 35))
    updated["meta"] = meta
    return updated, f"Text watermark “{cur_txt}” added."


def snapshot_preset_meta() -> dict:
    """Remember which look settings a clip was rendered with (used by the QA checklist)."""
    ss = st.session_state
    return {
        "wm_text": _wm_clean_text() if ss.get("wm_text_enabled") else "",
        "wm_opacity": int(ss.get("wm_text_opacity", 35)),
        "sfw_censor": bool(ss.get("sfw_censor")),
        "edit_version": ss.get("edit_version"),
        "hook_seconds": hook_banner_seconds(ss.get("hook_banner_scope")),
        "src_hook_removed": bool(ss.get("src_hook_remove", True)),
        "src_hook_skip_s": float(ss.get("src_hook_skip_s", 8.0) or 0.0) if ss.get("src_hook_remove", True) else 0.0,
        "src_hook_covered": bool(ss.get("src_hook_remove", True) and ss.get("src_hook_cover", False)),
    }


# ---- hook templates ----
def _fit_hook(text: str, limit: int = 64) -> str:
    t = normalize_english_subtitle_text(text)
    if len(t) <= limit:
        return t.rstrip(" .,;:-")
    cut = t[:limit].rsplit(" ", 1)[0]
    return cut.rstrip(" .,;:-")


def _cb_apply_hook(prefix: str) -> None:
    ss = st.session_state
    choice = ss.get(f"{prefix}_hook_sel")
    if choice == HOOK_CUSTOM:
        text = _fit_hook(str(ss.get(f"{prefix}_hook_custom") or ""))
    else:
        tpl = next((t for t in HOOK_TEMPLATES if t[0] == choice), HOOK_TEMPLATES[0])
        use = ss.get(f"{prefix}_hook_use", HOOK_USE_MODES[0])
        text = _fit_hook(tpl[1] if use == HOOK_USE_MODES[0] else tpl[2])
    if not text:
        return
    ss["custom_hook_fallback"] = text
    ss["force_custom_hook"] = True
    if ss.get(f"{prefix}_hook_3s", True):
        ss["hook_banner_scope"] = "3-Second Hook Banner (0–3s)"
    ss["preset_hook_msg"] = f"Hook set to “{text}” for every new clip."


def _cb_edit_version(prefix: str) -> None:
    ss = st.session_state
    v = ss.get(f"{prefix}_edit_version", EDIT_VERSIONS[1])
    ss["edit_version"] = v
    ss["sfw_censor"] = str(v).startswith("Instagram")


def _cb_podcast_mix() -> None:
    ss = st.session_state
    ss["music_mix_preset"] = MUSIC_MIX_PRESETS[1][0]
    ss["music_under_db"] = MUSIC_MIX_PRESETS[1][1]
    ss["music_normalize_voice"] = MUSIC_MIX_PRESETS[1][2]
    ss["music_duck"] = True
    for k in [k for k in list(ss.keys()) if str(k).endswith(("_under", "_norm", "_mixpreset", "_duck"))]:
        ss.pop(k, None)


def render_presets_studio(prefix: str = "ps") -> None:
    """Ready-made campaign choices. Every one can be replaced by your own text."""
    ss = st.session_state
    st.markdown("#### 🧩 Quick Presets")
    st.caption("Pick a ready-made example whenever you need one, or choose **Custom** and type your own.")
    msg = ss.pop("preset_hook_msg", None)
    if msg:
        st.success(msg)
    t_hook, t_wm, t_safe, t_names = st.tabs(["🪝 Hooks (first 3 seconds)", "💧 Text watermark", "🛡️ Instagram-safe text", "🏷️ Names & handles"])

    with t_hook:
        names = [t[0] for t in HOOK_TEMPLATES] + [HOOK_CUSTOM]
        st.selectbox("Hook idea", names, key=f"{prefix}_hook_sel")
        sel = ss.get(f"{prefix}_hook_sel", names[0])
        if sel == HOOK_CUSTOM:
            st.text_input("Your own hook text", key=f"{prefix}_hook_custom", max_chars=64,
                          placeholder="e.g. Her 5 AM rule is WILD")
            preview = _fit_hook(str(ss.get(f"{prefix}_hook_custom") or ""))
        else:
            tpl = next(t for t in HOOK_TEMPLATES if t[0] == sel)
            st.radio("Use as the on-screen hook", HOOK_USE_MODES, horizontal=True, key=f"{prefix}_hook_use")
            st.caption(f"Audience: **{tpl[3]}** · Label: `{tpl[1]}` · Opening line (say / cut to this): “{tpl[2]}”")
            use = ss.get(f"{prefix}_hook_use", HOOK_USE_MODES[0])
            preview = _fit_hook(tpl[1] if use == HOOK_USE_MODES[0] else tpl[2])
        st.checkbox("Show the hook only in the first 3 seconds", value=True, key=f"{prefix}_hook_3s")
        st.caption(f"On screen it will read: **{preview or '—'}**  (emoji cannot be drawn by the video font, so only the words are shown)")
        st.button("✅ Use this hook for new clips", key=f"{prefix}_hook_apply", type="primary",
                  on_click=_cb_apply_hook, args=(prefix,), disabled=not preview, width="stretch")
        st.caption("Tip: keep the hook banner clean and punchy for the first 3–8 seconds. Colours, size and opacity: Look Studio.")

    with t_wm:
        if not ss.get("wm_text_enabled"):
            st.info("The text watermark is OFF. Tick **💧 Text watermark** in *What goes on the video* to use it.")
        ss["wm_text"] = st.text_input("Watermark text", value=str(ss.get("wm_text") or ""), key=f"{prefix}_wm_text",
                                      placeholder="your brand text", max_chars=40)
        ss["wm_text_strip_at"] = bool(st.checkbox("Remove any @ from the text (Instagram flags @ watermarks)",
                                                  value=bool(ss.get("wm_text_strip_at", True)), key=f"{prefix}_wm_at"))
        w1, w2 = st.columns(2)
        with w1:
            ss["wm_text_opacity"] = int(st.slider("Opacity (%)", 5, 100, int(ss.get("wm_text_opacity", 35)), 5, key=f"{prefix}_wm_op"))
            ss["wm_text_size"] = int(st.slider("Size", 12, 48, int(ss.get("wm_text_size", 22)), 1, key=f"{prefix}_wm_size"))
        with w2:
            cur = ss.get("wm_text_pos") if ss.get("wm_text_pos") in WM_TEXT_POSITIONS else WM_TEXT_POSITIONS[0]
            ss["wm_text_pos"] = st.selectbox("Position", WM_TEXT_POSITIONS, index=WM_TEXT_POSITIONS.index(cur), key=f"{prefix}_wm_pos")
        shown = _wm_clean_text()
        st.caption(f"Will read: **{shown or '—'}** · {ss['wm_text_opacity']}% opacity · small · near the bottom (above the caption area).")
        if "@" in str(ss.get("wm_text") or "") and not ss.get("wm_text_strip_at", True):
            st.warning("Your watermark contains @. Instagram can treat that as a reposted/unoriginal-content signal.")

    with t_safe:
        st.radio("Edit version", EDIT_VERSIONS,
                 index=EDIT_VERSIONS.index(ss.get("edit_version")) if ss.get("edit_version") in EDIT_VERSIONS else 1,
                 key=f"{prefix}_edit_version", on_change=_cb_edit_version, args=(prefix,))
        ss["sfw_extra_words"] = st.text_input("Extra words to mask (comma separated, optional)",
                                              value=str(ss.get("sfw_extra_words") or ""), key=f"{prefix}_sfw_extra")
        sample = sfw_censor_text("what the fuck, sex and porn", ss["sfw_extra_words"])
        st.caption(f"Masking is {'ON' if ss.get('sfw_censor') else 'OFF'} for on-screen captions and the hook. Example: “{sample}”.")
        st.caption("The spoken audio is not changed. Re-render clips after switching versions: SFW master for Instagram, full cut for X.")

    with t_names:
        n1, n2 = st.columns(2)
        with n1:
            ss["cp_guest"] = st.text_input("Guest name", value=str(ss.get("cp_guest") or ""), key=f"{prefix}_guest", placeholder="e.g. Sarah Arabic")
            ss["cp_show"] = st.text_input("Show name", value=str(ss.get("cp_show") or ""), key=f"{prefix}_show")
        with n2:
            ss["cp_ig_handle"] = st.text_input("Instagram tag (captions)", value=str(ss.get("cp_ig_handle") or ""), key=f"{prefix}_ig")
            ss["cp_x_handle"] = st.text_input("X (Twitter) tag (captions)", value=str(ss.get("cp_x_handle") or ""), key=f"{prefix}_xh")
        st.caption("Used by the caption options and the QA checklist on **Videos Extracted**.")

    b1, b2 = st.columns([1, 1])
    with b1:
        st.button("🎚️ Use podcast mix (voice normalised, music far under)", key=f"{prefix}_podmix",
                  on_click=_cb_podcast_mix, width="stretch")
    with b2:
        st.caption("Sets the background-track level for talk content. Fine-tune in the 🎵 panel.")


# ---- caption options (Instagram + X) ----
def caption_banned_hits(text: str) -> list[str]:
    hits = re.findall(r"\b(" + "|".join(IG_BANNED) + r")\w*", str(text or ""), flags=re.I)
    explicit = re.findall(r"\b(?:" + "|".join(SFW_STEMS) + r")\w*", str(text or ""), flags=re.I)
    return sorted({h.lower() for h in hits} | {e.lower() for e in explicit})


def fill_caption(tpl: str) -> str:
    ss = st.session_state
    guest = str(ss.get("cp_guest") or "").strip() or "[Guest Name]"
    return (tpl.replace("{guest}", guest).replace("{show}", str(ss.get("cp_show") or "the show"))
               .replace("{ig}", str(ss.get("cp_ig_handle") or "")).replace("{x}", str(ss.get("cp_x_handle") or "")))


def render_caption_options_panel() -> None:
    ss = st.session_state
    clips = ss.get("clips") or []
    with st.expander("✍️ Caption options for Instagram & X (5 ready-made angles or your own)", expanded=False):
        for m in ss.pop("cap_opt_msgs", []) or []:
            st.success(m)
        st.caption("Instagram copy avoids follow / link / visit / bio and tags only the Instagram account; "
                   "X copy tags only the X account. Pick an angle, or choose Custom and write your own.")
        st.caption(
            f"Guest: **{ss.get('cp_guest') or '— not set —'}** · Show: **{ss.get('cp_show') or '—'}** · "
            f"IG tag: **{ss.get('cp_ig_handle') or '—'}** · X tag: **{ss.get('cp_x_handle') or '—'}** "
            "(change them in Quick Presets → Names & handles)"
        )
        names = [t[0] for t in CAPTION_TEMPLATES] + [CAPTION_CUSTOM]
        pick = st.selectbox("Caption option", names, key="capopt_pick")
        if pick == CAPTION_CUSTOM:
            ig_default, x_default = "", ""
        else:
            tpl = next(t for t in CAPTION_TEMPLATES if t[0] == pick)
            ig_default, x_default = fill_caption(tpl[1]), fill_caption(tpl[2])
        sig = f"{pick}|{ss.get('cp_guest')}|{ss.get('cp_show')}|{ss.get('cp_ig_handle')}|{ss.get('cp_x_handle')}"
        sig = re.sub(r"[^A-Za-z0-9]", "", sig)[:80] + str(abs(hash(sig)) % 100000)
        ig_txt = st.text_area("Instagram caption (you can edit it)", value=ig_default, height=100, key=f"capopt_ig_{sig}")
        x_txt = st.text_area("X (Twitter) caption (you can edit it)", value=x_default, height=100, key=f"capopt_x_{sig}")
        bad = caption_banned_hits(ig_txt)
        if bad:
            st.warning("Instagram caption contains risky word(s): " + ", ".join(bad))
        if str(ss.get("cp_x_handle") or "").strip() and str(ss["cp_x_handle"]).lower() in ig_txt.lower():
            st.warning("Do not put the X account tag on Instagram.")
        if "[Guest Name]" in ig_txt or "[Guest Name]" in x_txt:
            st.info("Type the guest name above to replace [Guest Name].")
        if not clips:
            st.caption("Extract or import a clip first, then apply the captions to it.")
            return
        opts = ["All extracted clips"] + [f"Clip {i + 1}: {c['name']}" for i, c in enumerate(clips)]
        tgt = st.selectbox("Apply to", opts, key="capopt_target")
        idxs = list(range(len(clips))) if tgt == opts[0] else [opts.index(tgt) - 1]
        if st.button("📌 Apply to Instagram + X tabs", type="primary", width="stretch", key="capopt_apply",
                     disabled=not (ig_txt.strip() or x_txt.strip())):
            for i in idxs:
                if ig_txt.strip():
                    ss["clips"][i]["instagram"] = ig_txt.strip()
                    ss["clips"][i]["caption"] = ig_txt.strip()
                    ss.pop(f"ig_area_{i}", None)
                if x_txt.strip():
                    ss["clips"][i]["x"] = x_txt.strip()
                    ss.pop(f"x_area_{i}", None)
            save_workspace_state(checkpoint_label="caption_option_applied")
            ss["cap_opt_msgs"] = [f"Applied to {len(idxs)} clip(s). Check the Instagram and X tabs."]
            st.rerun()


# ---- pre-upload QA ----
def qa_for_clip(cl: dict, platform: str) -> list[tuple[str, str]]:
    """[(status, text)]  status: ok / warn / info"""
    ss = st.session_state
    meta = cl.get("meta") or {}
    out: list[tuple[str, str]] = []
    secs = meta.get("hook_seconds")
    if meta.get("hook"):
        if secs is None:
            out.append(("info", f"Hook text on screen: “{meta.get('hook')}”."))
        elif float(secs) <= 8.0:
            out.append(("ok", f"Hook text “{meta.get('hook')}” shows in the first {float(secs):.0f}s."))
        else:
            out.append(("warn", f"Hook text “{meta.get('hook')}” stays on the whole clip; the brief wants a short opening hook."))
    elif meta.get("hook_enabled") is False or meta.get("hook_removed"):
        out.append(("info", "No hook on this clip (turned off by choice)."))
    else:
        out.append(("warn", "No hook text recorded for this clip (imported or manual clip without a hook)."))
    wm = meta.get("wm_text")
    if wm:
        ok = "@" not in wm and 25 <= int(meta.get("wm_opacity", 0)) <= 45
        out.append(("ok" if ok else "warn", f"Watermark text “{wm}” at {meta.get('wm_opacity')}% opacity" + ("" if ok else " (aim: no @, about 35%)") + "."))
    elif meta.get("wm_enabled") is False:
        out.append(("info", "No text watermark on this clip (turned off by choice)."))
    else:
        out.append(("warn", "No text watermark on this clip. Turn it on in Quick Presets and re-render, or stamp it below."))
    if meta.get("music_applied"):
        under = meta.get("music_under_db")
        if under is None:
            out.append(("info", "Background track added."))
        elif 18 <= float(under) <= 26:
            out.append(("ok", f"Music sits about {float(under):.0f} dB under the dialogue" + (" with the voice normalised." if meta.get("voice_normalized") else ".")))
        else:
            out.append(("warn", f"Music is {float(under):.0f} dB under the dialogue; for talk content about 20–25 dB keeps the voice clear."))
    else:
        out.append(("info", "No background track on this clip (fine if the brief does not need one)."))
    guest = str(ss.get("cp_guest") or "").strip()
    show = str(ss.get("cp_show") or "").strip()
    ig_h = str(ss.get("cp_ig_handle") or "").strip()
    x_h = str(ss.get("cp_x_handle") or "").strip()
    if platform == "Instagram":
        t = str(cl.get("instagram") or "")
        miss = [n for n, v in (("guest name", guest), ("show name", show), ("Instagram tag", ig_h)) if not v or v.lower() not in t.lower()]
        bad = caption_banned_hits(t)
        out.append(("ok" if (t and not miss) else "warn", "Instagram caption has guest, show and Instagram tag." if (t and not miss) else
                    "Instagram caption is missing: " + (", ".join(miss) if t else "it is empty")))
        out.append(("ok" if not bad else "warn", "No banned words in the Instagram caption." if not bad else "Banned / risky words: " + ", ".join(bad)))
        if x_h and x_h.lower() in t.lower():
            out.append(("warn", "X tag found on Instagram. Remove it."))
        if meta.get("sfw_censor") is True:
            out.append(("ok", "Explicit words are masked on screen (SFW version)."))
        elif meta.get("sfw_censor") is False:
            out.append(("warn", "On-screen text is not censored. Use the Instagram · SFW version for Reels."))
    else:
        t = str(cl.get("x") or "")
        miss = [n for n, v in (("guest name", guest), ("show name", show), ("X tag", x_h)) if not v or v.lower() not in t.lower()]
        out.append(("ok" if (t and not miss) else "warn", "X caption has guest, show and X tag." if (t and not miss) else
                    "X caption is missing: " + (", ".join(miss) if t else "it is empty")))
    out.extend(cr_qa_lines(cl))
    return out


def render_qa_panel() -> None:
    ss = st.session_state
    clips = ss.get("clips") or []
    if not clips:
        return
    with st.expander("✅ Pre-upload QA checklist (checked automatically)", expanded=False):
        for m in ss.pop("wm_stamp_msgs", []) or []:
            st.success(m)
        plat = st.radio("Check for", ["Instagram", "X (Twitter)"], horizontal=True, key="qa_platform")
        st.caption("Audio quality itself still needs one listen: voice clear, music under it.")
        if st.button("💧 Stamp the text watermark on all clips that do not have it", key="qa_stamp_wm", width="stretch"):
            run_clip_batch(range(len(ss["clips"])), lambda c, _i: stamp_text_watermark_onto_clip(c),
                           "Text watermark", "text_watermark_stamped")
            st.rerun()
        icon = {"ok": "✅", "warn": "⚠️", "info": "ℹ️"}
        for i, cl in enumerate(clips):
            st.markdown(f"**Clip {i + 1}: {cl.get('name', '')}**")
            for status, text in qa_for_clip(cl, "Instagram" if plat == "Instagram" else "X"):
                st.markdown(f"- {icon[status]} {text}")
# ===================== END CAMPAIGN PRESETS =====================


# ----------------------------- BROWSER MEMORY + AUTOSAVE ---------------
def _browser_ws_key() -> str:
    """Workspace id remembered by this browser (cookie). Empty when unavailable."""
    try:
        ck = st.context.cookies  # Streamlit >= 1.37
        return normalize_workspace_code(str(ck.get("cs_ws", "") or ""))
    except Exception:
        return ""


def persist_browser_workspace(key: str) -> None:
    """Remember this workspace in the browser (cookie + localStorage) so a refresh,
    a closed tab or a new visit reopens the same project without typing a code."""
    safe_key = re.sub(r"[^a-zA-Z0-9_-]", "", str(key or ""))
    if not safe_key:
        return
    components.html(
        f"""<script>
(function(){{
  try {{
    var KEY = "{safe_key}";
    var p = window.parent;
    var url = new URL(p.location.href);
    var has = url.searchParams.get("ws");
    var saved = p.localStorage.getItem("cs_ws");
    if (!has && saved && saved !== KEY && !p.sessionStorage.getItem("cs_redirected")) {{
      p.sessionStorage.setItem("cs_redirected", "1");
      url.searchParams.set("ws", saved);
      p.location.replace(url.toString());
      return;
    }}
    p.localStorage.setItem("cs_ws", KEY);
    p.document.cookie = "cs_ws=" + encodeURIComponent(KEY) + "; max-age=31536000; path=/; SameSite=Lax";
  }} catch (e) {{}}
}})();
</script>""",
        height=0,
    )


def autosave_workspace(min_gap: float = 2.0) -> None:
    """Silently save the whole project at the end of every run (throttled, only when something changed)."""
    import hashlib
    ss = st.session_state
    if not (ss.get("source_videos") or ss.get("clips") or str(ss.get("brief") or "").strip()):
        return
    now = time.time()
    if now - float(ss.get("_autosave_ts", 0.0) or 0.0) < min_gap:
        return
    ss["_autosave_ts"] = now
    try:
        payload = _collect_state_payload("autosave")
        payload.pop("saved_at", None)
        payload.pop("checkpoint_label", None)
        sig = hashlib.md5(json.dumps(payload, sort_keys=True, default=str).encode("utf-8")).hexdigest()
        if sig == ss.get("_autosave_sig"):
            return
        ss["_autosave_sig"] = sig
        save_workspace_state(checkpoint_label="autosave")
    except Exception:
        pass


# ----------------------------- PRO EDITOR (CapCut-style polish) --------
PRO_LOOKS = {
    "None": "",
    "Vivid pop": "eq=saturation=1.35:contrast=1.08",
    "Warm sunset": "colorbalance=rs=.10:gs=.02:bs=-.10:rm=.05:bm=-.05",
    "Cool blue": "colorbalance=rs=-.08:bs=.10:rm=-.04:bm=.06",
    "Cinematic": "curves=preset=medium_contrast,colorbalance=rs=.05:bs=-.03:rh=.06:bh=-.04,eq=saturation=0.92",
    "Moody dark": "curves=preset=darker,eq=contrast=1.12:saturation=0.9",
    "Bright & clean": "curves=preset=lighter,eq=saturation=1.08",
    "Vintage film": "curves=preset=vintage",
    "Black & white": "hue=s=0,curves=preset=strong_contrast",
}

PRO_DEFAULT_OPTS = {
    "trim_start": 0.0, "trim_end": 0.0, "speed": 1.0, "reverse": False,
    "look": "None", "brightness": 0.0, "contrast": 1.0, "saturation": 1.0, "temperature": 0.0,
    "sharpen": 0.0, "denoise": False, "vignette": False, "grain": False, "mirror": False,
    "zoom_pct": 0, "fade_in": 0.0, "fade_out": 0.0,
    "a_volume": 1.0, "a_loudnorm": False, "a_denoise": False, "a_bass": 0, "mute": False,
}

PRO_POLISH_OPTS = {
    **PRO_DEFAULT_OPTS,
    "contrast": 1.06, "saturation": 1.12, "sharpen": 0.7, "denoise": True,
    "fade_in": 0.25, "fade_out": 0.35, "a_loudnorm": True, "a_denoise": True,
}


def _atempo_chain(speed: float) -> str:
    parts: list[str] = []
    s = max(0.25, min(4.0, float(speed)))
    while s > 2.0:
        parts.append("atempo=2.0")
        s /= 2.0
    while s < 0.5:
        parts.append("atempo=0.5")
        s *= 2.0
    parts.append(f"atempo={s:.4f}")
    return ",".join(parts)


def pro_effect_filters(o: dict, w: int, h: int, out_dur: float, include_time: bool = True) -> list[str]:
    """Video filters for colour, effects, zoom and fades (everything except trim / speed / reverse)."""
    vf: list[str] = []
    zoom = max(0, min(40, int(o.get("zoom_pct") or 0)))
    if include_time and zoom > 0 and out_dur > 0.3:
        z = zoom / 100.0
        vf.append(
            f"scale=w='ceil(iw*(1+{z:.3f}*t/{out_dur:.2f})/2)*2':h='ceil(ih*(1+{z:.3f}*t/{out_dur:.2f})/2)*2':eval=frame,"
            f"crop={int(w)}:{int(h)}"
        )
    look = PRO_LOOKS.get(str(o.get("look") or "None"), "")
    if look:
        vf.append(look)
    b, c, s = float(o.get("brightness") or 0.0), float(o.get("contrast") or 1.0), float(o.get("saturation") or 1.0)
    if abs(b) > 0.005 or abs(c - 1.0) > 0.005 or abs(s - 1.0) > 0.005:
        vf.append(f"eq=brightness={b:.3f}:contrast={c:.3f}:saturation={s:.3f}")
    t = float(o.get("temperature") or 0.0)
    if abs(t) > 0.01:
        vf.append(f"colorbalance=rs={t * 0.15:.3f}:rm={t * 0.08:.3f}:bs={-t * 0.15:.3f}:bm={-t * 0.08:.3f}")
    if o.get("denoise"):
        vf.append("hqdn3d=3:2:4:3")
    sh = float(o.get("sharpen") or 0.0)
    if sh > 0.01:
        vf.append(f"unsharp=5:5:{min(2.0, sh * 1.5):.2f}:5:5:0")
    if o.get("vignette"):
        vf.append("vignette=PI/5")
    if o.get("grain"):
        vf.append("noise=alls=10:allf=t")
    if o.get("mirror"):
        vf.append("hflip")
    if include_time:
        fi, fo = float(o.get("fade_in") or 0.0), float(o.get("fade_out") or 0.0)
        if fi > 0.01:
            vf.append(f"fade=t=in:st=0:d={min(fi, out_dur / 2):.2f}")
        if fo > 0.01 and out_dur > 0.6:
            d = min(fo, out_dur / 2)
            vf.append(f"fade=t=out:st={max(0.0, out_dur - d):.2f}:d={d:.2f}")
    return vf


def _pro_finish_record(clip_rec: dict, out_path: Path, out_dur: float, label: str) -> dict:
    upd = dict(clip_rec)
    meta = dict(clip_rec.get("meta") or {})
    if "pro_orig_path" not in upd:
        upd["pro_orig_path"] = clip_rec.get("path")
        upd["pro_orig_span"] = [clip_rec.get("start", 0.0), clip_rec.get("end", 0.0)]
    meta["pro_edits"] = list(meta.get("pro_edits") or []) + [label]
    upd["meta"] = meta
    upd["path"] = str(out_path)
    upd["end"] = round(float(clip_rec.get("start", 0.0) or 0.0) + max(0.1, out_dur), 2)
    return upd


def pro_edit_clip(clip_rec: dict, opts: dict) -> tuple[dict, str]:
    """One-pass CapCut-style edit: trim, speed, reverse, colour, effects, fades and audio polish."""
    o = {**PRO_DEFAULT_OPTS, **(opts or {})}
    src = clip_rec.get("path") or ""
    if not src or not Path(src).exists():
        return clip_rec, "Skipped (clip file not found)."
    if not ffmpeg_ready():
        return clip_rec, "Skipped (FFmpeg not available)."
    try:
        info = probe_video(src)
    except Exception as exc:
        return clip_rec, f"Could not read clip: {exc}"
    dur = max(0.6, float(info.get("duration") or 1.0))
    w, h = max(2, int(info.get("width") or 720)), max(2, int(info.get("height") or 1280))
    has_audio = bool(info.get("has_audio", True))
    ts = max(0.0, min(float(o["trim_start"]), dur - 0.5))
    te = float(o["trim_end"]) if float(o["trim_end"]) > 0 else dur
    te = max(ts + 0.5, min(te, dur))
    seg = te - ts
    speed = max(0.25, min(4.0, float(o["speed"])))
    out_dur = seg / speed

    vf: list[str] = []
    af: list[str] = []
    if o["reverse"]:
        vf.append("reverse")
        af.append("areverse")
    if abs(speed - 1.0) > 0.01:
        vf.append(f"setpts=PTS/{speed:.4f}")
        af.append(_atempo_chain(speed))
    vf += pro_effect_filters(o, w, h, out_dur, include_time=True)
    vf.append("format=yuv420p")

    use_audio = has_audio and not o["mute"]
    if use_audio:
        if o["a_denoise"]:
            af.append("highpass=f=70,afftdn=nf=-28")
        if int(o["a_bass"]) != 0:
            af.append(f"equalizer=f=110:t=q:w=1:g={int(o['a_bass'])}")
        if abs(float(o["a_volume"]) - 1.0) > 0.02:
            af.append(f"volume={float(o['a_volume']):.2f}")
        if o["a_loudnorm"]:
            af.append("loudnorm=I=-14:TP=-1.5:LRA=11")
        fi, fo = float(o["fade_in"]), float(o["fade_out"])
        if fi > 0.01:
            af.append(f"afade=t=in:st=0:d={min(fi, out_dur / 2):.2f}")
        if fo > 0.01 and out_dur > 0.6:
            d = min(fo, out_dur / 2)
            af.append(f"afade=t=out:st={max(0.0, out_dur - d):.2f}:d={d:.2f}")

    ws_dir = workspace_dir(st.session_state.get("workspace_key", "default"))
    out_mp4 = ws_dir / f"{safe_name(Path(src).stem)}_pro_{next(tempfile._get_candidate_names())}.mp4"
    cmd = ["ffmpeg", "-y", "-ss", f"{ts:.2f}", "-t", f"{seg:.2f}", "-i", src, "-vf", ",".join(vf)]
    if use_audio:
        if af:
            cmd += ["-af", ",".join(af)]
        cmd += ["-c:a", "aac", "-b:a", "160k"]
    else:
        cmd += ["-an"]
    cmd += ["-c:v", "libx264", "-preset", "veryfast", "-crf", "19", "-movflags", "+faststart", str(out_mp4)]
    res = run_cmd(cmd, timeout=900)
    if res.returncode != 0 or not out_mp4.exists() or out_mp4.stat().st_size == 0:
        out_mp4.unlink(missing_ok=True)
        return clip_rec, (res.stderr[-900:] or "Pro edit failed.")
    gc.collect()
    bits = []
    if abs(speed - 1.0) > 0.01:
        bits.append(f"{speed:g}x speed")
    if o["look"] != "None":
        bits.append(o["look"])
    if o["reverse"]:
        bits.append("reverse")
    label = ", ".join(bits) or "polish"
    return _pro_finish_record(clip_rec, out_mp4, out_dur, label), f"Edited ({label}) · new length {out_dur:.1f}s."


def detect_keep_segments(path: str, noise_db: float = -35.0, min_silence: float = 0.45, pad: float = 0.07) -> tuple[list[tuple[float, float]], float]:
    """Spoken/active parts of a clip (silence removed). Returns (segments, total_duration)."""
    info = probe_video(path)
    dur = float(info.get("duration") or 0.0)
    res = run_cmd(["ffmpeg", "-hide_banner", "-i", path, "-af",
                   f"silencedetect=noise={noise_db}dB:d={min_silence}", "-f", "null", "-"], timeout=300)
    starts = [float(x) for x in re.findall(r"silence_start:\s*([0-9.]+)", res.stderr or "")]
    ends = [float(x) for x in re.findall(r"silence_end:\s*([0-9.]+)", res.stderr or "")]
    sil: list[tuple[float, float]] = []
    for i, s in enumerate(starts):
        e = ends[i] if i < len(ends) else dur
        sil.append((s, e))
    keep: list[tuple[float, float]] = []
    cur = 0.0
    for s, e in sil:
        if s - cur > 0.25:
            keep.append((max(0.0, cur - pad), min(dur, s + pad)))
        cur = e
    if dur - cur > 0.25:
        keep.append((max(0.0, cur - pad), dur))
    return keep[:60], dur


def pro_remove_silence(clip_rec: dict, noise_db: float = -35.0, min_silence: float = 0.45) -> tuple[dict, str]:
    src = clip_rec.get("path") or ""
    if not src or not Path(src).exists() or not ffmpeg_ready():
        return clip_rec, "Skipped (clip file or FFmpeg missing)."
    try:
        info = probe_video(src)
        if not info.get("has_audio", True):
            return clip_rec, "This clip has no audio, so there is no silence to cut."
        keep, dur = detect_keep_segments(src, noise_db, min_silence)
    except Exception as exc:
        return clip_rec, f"Silence scan failed: {exc}"
    kept = sum(e - s for s, e in keep)
    if not keep or kept >= dur - 0.4:
        return clip_rec, "No silent gaps found to remove (try a higher sensitivity)."
    parts, labels = [], []
    for i, (s, e) in enumerate(keep):
        parts.append(f"[0:v]trim=start={s:.3f}:end={e:.3f},setpts=PTS-STARTPTS[v{i}]")
        parts.append(f"[0:a]atrim=start={s:.3f}:end={e:.3f},asetpts=PTS-STARTPTS[a{i}]")
        labels.append(f"[v{i}][a{i}]")
    parts.append(f"{''.join(labels)}concat=n={len(keep)}:v=1:a=1[v][a]")
    ws_dir = workspace_dir(st.session_state.get("workspace_key", "default"))
    out_mp4 = ws_dir / f"{safe_name(Path(src).stem)}_nosil_{next(tempfile._get_candidate_names())}.mp4"
    res = run_cmd(["ffmpeg", "-y", "-i", src, "-filter_complex", ";".join(parts), "-map", "[v]", "-map", "[a]",
                   "-c:v", "libx264", "-preset", "veryfast", "-crf", "19", "-pix_fmt", "yuv420p",
                   "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", str(out_mp4)], timeout=900)
    if res.returncode != 0 or not out_mp4.exists() or out_mp4.stat().st_size == 0:
        out_mp4.unlink(missing_ok=True)
        return clip_rec, (res.stderr[-900:] or "Silence removal failed.")
    return _pro_finish_record(clip_rec, out_mp4, kept, "silence removed"), f"Cut {dur - kept:.1f}s of silence · new length {kept:.1f}s."


def pro_revert_clip(clip_rec: dict) -> tuple[dict, str]:
    orig = clip_rec.get("pro_orig_path")
    if not orig or not Path(orig).exists():
        return clip_rec, "Nothing to revert."
    upd = dict(clip_rec)
    cur = upd.get("path")
    upd["path"] = orig
    span = upd.pop("pro_orig_span", None)
    if span:
        upd["start"], upd["end"] = span[0], span[1]
    upd.pop("pro_orig_path", None)
    meta = dict(upd.get("meta") or {})
    meta.pop("pro_edits", None)
    upd["meta"] = meta
    if cur and cur != orig and Path(cur).exists():
        Path(cur).unlink(missing_ok=True)
    return upd, "Reverted to the original clip."


def pro_preview_frame(clip_rec: dict, opts: dict, at: float) -> Path | None:
    src = clip_rec.get("path") or ""
    if not src or not Path(src).exists():
        return None
    o = {**PRO_DEFAULT_OPTS, **opts}
    try:
        info = probe_video(src)
    except Exception:
        return None
    w, h = int(info.get("width") or 720), int(info.get("height") or 1280)
    vf = pro_effect_filters(o, w, h, 1.0, include_time=False)
    out = workspace_dir(st.session_state.get("workspace_key", "default")) / f"proprev_{next(tempfile._get_candidate_names())}.jpg"
    cmd = ["ffmpeg", "-y", "-ss", f"{max(0.0, min(at, float(info.get('duration') or 1.0) - 0.2)):.2f}", "-i", src]
    if vf:
        cmd += ["-vf", ",".join(vf)]
    cmd += ["-frames:v", "1", "-q:v", "3", str(out)]
    res = run_cmd(cmd, timeout=60)
    return out if (res.returncode == 0 and out.exists() and out.stat().st_size > 0) else None


@ui_fragment
def render_pro_editor() -> None:
    ss = st.session_state
    st.subheader("Stage 8 · Pro Editor (CapCut-style polish)")
    clips = ss.get("clips") or []
    if not clips:
        st.caption("Render or import a clip first, then trim, change speed, colour-grade and polish audio here.")
        return
    idx = st.selectbox("Clip to edit", list(range(len(clips))),
                       format_func=lambda i: f"Clip {i + 1}: {clips[i].get('name', 'Clip')}", key="pro_clip_idx")
    cl = clips[int(idx)]
    if not (cl.get("path") and Path(cl["path"]).exists()):
        st.warning("This clip's file is missing.")
        return
    try:
        info = probe_video(cl["path"])
    except Exception:
        info = {"duration": float(cl.get("end", 10)) - float(cl.get("start", 0)), "has_audio": True}
    dur = max(1.0, float(info.get("duration") or 10.0))
    edits = (cl.get("meta") or {}).get("pro_edits") or []
    st.caption(f"Length **{dur:.1f}s**" + (f" · edits so far: {', '.join(edits)}" if edits else ""))
    kk = f"{idx}_{int(dur * 10)}"

    q1, q2, q3 = st.columns(3)
    with q1:
        if st.button("✨ One-click Pro Polish", type="primary", width="stretch", key=f"pro_polish_{kk}"):
            with st.spinner("Polishing: sharpen, denoise, colour pop, loudness, fades..."):
                rec, msg = pro_edit_clip(cl, PRO_POLISH_OPTS)
            ss["clips"][int(idx)] = rec
            save_workspace_state(checkpoint_label="pro_polish")
            st.success(msg)
            st.rerun()
    with q2:
        sens = st.select_slider("Silence cutter sensitivity", ["Gentle", "Normal", "Tight"], value="Normal", key=f"pro_sil_s_{kk}")
        if st.button("🔇 Remove silences (jump-cut)", width="stretch", key=f"pro_sil_{kk}"):
            nd, ms = {"Gentle": (-40.0, 0.8), "Normal": (-35.0, 0.45), "Tight": (-30.0, 0.3)}[sens]
            with st.spinner("Finding and cutting silent gaps..."):
                rec, msg = pro_remove_silence(cl, nd, ms)
            ss["clips"][int(idx)] = rec
            save_workspace_state(checkpoint_label="pro_silence")
            st.info(msg)
            st.rerun()
    with q3:
        if st.button("↩ Revert to original", width="stretch", key=f"pro_rev_{kk}", disabled=not cl.get("pro_orig_path")):
            rec, msg = pro_revert_clip(cl)
            ss["clips"][int(idx)] = rec
            save_workspace_state(checkpoint_label="pro_revert")
            st.info(msg)
            st.rerun()

    o = dict(PRO_DEFAULT_OPTS)
    t_trim, t_col, t_fx, t_aud = st.tabs(["✂️ Trim & Speed", "🎨 Colour", "✨ Effects", "🔊 Audio"])
    with t_trim:
        a, b = st.slider("Keep this part of the clip (seconds)", 0.0, float(dur), (0.0, float(dur)), 0.1, key=f"pro_trim_{kk}")
        o["trim_start"], o["trim_end"] = a, (b if b < dur - 0.05 else 0.0)
        o["speed"] = st.select_slider("Speed", [0.25, 0.5, 0.75, 1.0, 1.25, 1.5, 2.0, 3.0, 4.0], value=1.0,
                                      format_func=lambda v: f"{v:g}x", key=f"pro_speed_{kk}")
        o["reverse"] = st.checkbox("Play in reverse", key=f"pro_rev_opt_{kk}")
        c1, c2 = st.columns(2)
        with c1:
            o["fade_in"] = st.slider("Fade in (s)", 0.0, 2.0, 0.0, 0.05, key=f"pro_fi_{kk}")
        with c2:
            o["fade_out"] = st.slider("Fade out (s)", 0.0, 2.0, 0.0, 0.05, key=f"pro_fo_{kk}")
    with t_col:
        o["look"] = st.selectbox("Colour look", list(PRO_LOOKS.keys()), key=f"pro_look_{kk}")
        c1, c2 = st.columns(2)
        with c1:
            o["brightness"] = st.slider("Brightness", -0.3, 0.3, 0.0, 0.01, key=f"pro_br_{kk}")
            o["saturation"] = st.slider("Saturation", 0.0, 2.0, 1.0, 0.05, key=f"pro_sat_{kk}")
        with c2:
            o["contrast"] = st.slider("Contrast", 0.5, 1.8, 1.0, 0.02, key=f"pro_con_{kk}")
            o["temperature"] = st.slider("Warm ⟷ Cool", -1.0, 1.0, 0.0, 0.05, key=f"pro_temp_{kk}",
                                         help="Negative = cooler / blue, positive = warmer / orange.")
    with t_fx:
        c1, c2 = st.columns(2)
        with c1:
            o["sharpen"] = st.slider("Sharpen", 0.0, 1.0, 0.0, 0.05, key=f"pro_sh_{kk}")
            o["zoom_pct"] = st.slider("Slow zoom-in (% by the end)", 0, 40, 0, 1, key=f"pro_zoom_{kk}")
            o["denoise"] = st.checkbox("Clean up video noise", key=f"pro_dn_{kk}")
        with c2:
            o["vignette"] = st.checkbox("Vignette", key=f"pro_vig_{kk}")
            o["grain"] = st.checkbox("Film grain", key=f"pro_gr_{kk}")
            o["mirror"] = st.checkbox("Mirror (flip left-right)", key=f"pro_mir_{kk}")
    with t_aud:
        o["mute"] = st.checkbox("Mute this clip", key=f"pro_mute_{kk}")
        c1, c2 = st.columns(2)
        with c1:
            o["a_volume"] = st.slider("Volume", 0.0, 2.5, 1.0, 0.05, key=f"pro_vol_{kk}")
            o["a_bass"] = st.slider("Bass boost (dB)", -6, 10, 0, 1, key=f"pro_bass_{kk}")
        with c2:
            o["a_loudnorm"] = st.checkbox("Even out loudness (social-media level)", key=f"pro_ln_{kk}")
            o["a_denoise"] = st.checkbox("Reduce background noise", key=f"pro_adn_{kk}")

    p1, p2 = st.columns([1.0, 1.0])
    with p1:
        at = st.slider("Preview frame at (s)", 0.0, float(dur), min(1.0, float(dur)), 0.5, key=f"pro_prev_t_{kk}")
        if st.button("👁️ Preview colour & effects", width="stretch", key=f"pro_prev_btn_{kk}"):
            ss["pro_preview_path"] = str(pro_preview_frame(cl, o, at) or "")
    with p2:
        pp = ss.get("pro_preview_path")
        if pp and Path(pp).exists():
            st.image(pp, caption="Preview of colour & effects (speed, trim, fades and zoom apply on export)", width=260)
    all_clips = st.checkbox("Apply to ALL clips (same settings)", key=f"pro_all_{kk}")
    if st.button("✅ Apply edits", type="primary", width="stretch", key=f"pro_apply_{kk}"):
        targets = list(range(len(clips))) if all_clips else [int(idx)]
        def edit(clip, _i):
            oo = dict(o)
            if all_clips:
                oo["trim_start"], oo["trim_end"] = 0.0, 0.0
            return pro_edit_clip(clip, oo)

        run_clip_batch(targets, edit, "Pro edits", "pro_edit")
        st.rerun()


# ----------------------------- POST-EXTRACTION SOUND + SOCIAL-READY DOWNLOAD ------------
# 1) Mute / unmute a finished clip at any time (video is copied, so it is fast and loses no quality).
# 2) A download area that sits ABOVE the heavy preview player and never triggers a page rerun,
#    so you can download straight away without waiting for the player to load.
# 3) Every download is checked (and fixed if needed) so it plays and uploads on Android, iPhone/iPad,
#    Windows and Mac, and is accepted by TikTok, Instagram, YouTube, Facebook, X and WhatsApp.
SOCIAL_AUDIO_RATES = {44100, 48000}
SOCIAL_OK_PROFILES = {"baseline", "constrained baseline", "main", "high"}
SOCIAL_LAZY_ABOVE_MB = 0  # bigger files are read only when the download is clicked


@st.cache_data(show_spinner=False, max_entries=64)
def _probe_cached(path: str, mtime: float, size: int) -> dict:
    try:
        return probe_video(path)
    except Exception:
        return {"duration": 0.0, "has_audio": True, "width": 0, "height": 0}


def _mp4_moov_first(path: str) -> bool:
    """True when the MP4 index ('moov') is at the front, so phones and social apps can start reading at once."""
    try:
        total = os.path.getsize(path)
        pos = 0
        with open(path, "rb") as fh:
            for _ in range(64):
                fh.seek(pos)
                head = fh.read(16)
                if len(head) < 8:
                    return False
                size = int.from_bytes(head[:4], "big")
                kind = head[4:8]
                if size == 1 and len(head) >= 16:
                    size = int.from_bytes(head[8:16], "big")
                elif size == 0:
                    size = total - pos
                if kind == b"moov":
                    return True
                if kind == b"mdat":
                    return False
                if size < 8:
                    return False
                pos += size
                if pos >= total:
                    return False
    except Exception:
        return False
    return False


def _fps_value(raw: str) -> float:
    try:
        a, _, b = str(raw).partition("/")
        return float(a) / float(b) if b and float(b) else float(a)
    except Exception:
        return 0.0


def _social_report(path: str) -> tuple[bool, list[str]]:
    """(is_compatible, problems). Compatible = H.264 + yuv420p + AAC in an MP4 with the index up front."""
    problems: list[str] = []
    try:
        p = run_cmd([
            "ffprobe", "-v", "error",
            "-show_entries", "stream=codec_type,codec_name,profile,pix_fmt,width,height,r_frame_rate,sample_rate,channels",
            "-of", "json", path,
        ], timeout=60)
        streams = json.loads(p.stdout or "{}").get("streams", [])
    except Exception:
        return False, ["Could not read the file"]
    v = next((s for s in streams if s.get("codec_type") == "video"), None)
    a = next((s for s in streams if s.get("codec_type") == "audio"), None)
    if not v:
        return False, ["No video found"]
    if str(v.get("codec_name")) != "h264":
        problems.append(f"video is {v.get('codec_name')}, not H.264")
    if str(v.get("pix_fmt")) != "yuv420p":
        problems.append(f"colour format is {v.get('pix_fmt')}, not yuv420p")
    if str(v.get("profile", "")).lower() not in SOCIAL_OK_PROFILES:
        problems.append(f"H.264 profile '{v.get('profile')}' is not phone-safe")
    w, h = int(v.get("width") or 0), int(v.get("height") or 0)
    if w % 2 or h % 2:
        problems.append("width or height is an odd number")
    fps = _fps_value(v.get("r_frame_rate", "0"))
    if fps <= 0 or fps > 60.5:
        problems.append("frame rate is outside 1–60 fps")
    if a is None:
        problems.append("no audio track (silent track will be added)")
    else:
        if str(a.get("codec_name")) != "aac":
            problems.append(f"audio is {a.get('codec_name')}, not AAC")
        if int(a.get("sample_rate") or 0) not in SOCIAL_AUDIO_RATES:
            problems.append("audio sample rate is unusual")
        if int(a.get("channels") or 2) > 2:
            problems.append("more than 2 audio channels")
    if Path(path).suffix.lower() != ".mp4":
        problems.append("file is not an .mp4")
    elif not _mp4_moov_first(path):
        problems.append("MP4 is not set for fast start")
    return (not problems), problems


@st.cache_data(show_spinner=False, max_entries=64)
def _social_report_cached(path: str, mtime: float, size: int) -> tuple[bool, list[str]]:
    return _social_report(path)


def make_social_ready(src: str, out_path: Path) -> tuple[bool, str]:
    """Re-encode into the format every phone, computer and social app accepts."""
    if not ffmpeg_ready():
        return False, "FFmpeg is not available."
    info = _probe_cached(src, Path(src).stat().st_mtime, Path(src).stat().st_size)
    dur = max(0.5, float(info.get("duration") or 1.0))
    w, h = int(info.get("width") or 0), int(info.get("height") or 0)
    fps = _fps_value(str(info.get("fps") or "0"))
    vf = "scale=trunc(iw/2)*2:trunc(ih/2)*2,format=yuv420p"
    cmd = ["ffmpeg", "-y", "-i", src]
    if not info.get("has_audio", True):
        cmd += ["-f", "lavfi", "-t", f"{dur:.3f}", "-i", "anullsrc=channel_layout=stereo:sample_rate=48000"]
        cmd += ["-map", "0:v:0", "-map", "1:a:0", "-shortest"]
    else:
        cmd += ["-map", "0:v:0", "-map", "0:a:0"]
    cmd += ["-vf", vf, "-c:v", "libx264", "-profile:v", "high", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p"]
    if max(w, h) <= 1920:
        cmd += ["-level:v", "4.2"]
    if fps <= 0 or fps > 60.5:
        cmd += ["-r", "30"]
    cmd += ["-c:a", "aac", "-b:a", "160k", "-ar", "48000", "-ac", "2", "-movflags", "+faststart", str(out_path)]
    try:
        res = run_cmd(cmd, timeout=1800)
    except Exception as exc:
        out_path.unlink(missing_ok=True)
        return False, str(exc)
    if res.returncode != 0 or not out_path.exists() or out_path.stat().st_size == 0:
        out_path.unlink(missing_ok=True)
        return False, (res.stderr or "Conversion failed.")[-600:]
    return True, "Ready"


def social_ready_path(cl: dict) -> Path | None:
    """The social-ready copy of this clip if one is already made and still matches the clip file."""
    src = cl.get("path") or ""
    rec = cl.get("social") or {}
    if not src or not Path(src).exists() or rec.get("src") != src:
        return None
    try:
        stt = Path(src).stat()
        if abs(float(rec.get("mtime", 0)) - stt.st_mtime) > 0.01 or int(rec.get("size", -1)) != stt.st_size:
            return None
    except Exception:
        return None
    out = Path(rec.get("path") or "")
    return out if out.exists() and out.stat().st_size > 0 else None


def clip_download_path(cl: dict) -> str:
    """Best file to hand out: the clip itself if it is already compatible, else its social-ready copy."""
    src = cl.get("path") or ""
    if not src or not Path(src).exists():
        return src
    stt = Path(src).stat()
    ok, _ = _social_report_cached(src, stt.st_mtime, stt.st_size)
    if ok:
        return src
    alt = social_ready_path(cl)
    return str(alt) if alt else src


def prepare_social_copy(cl: dict) -> tuple[dict, str]:
    src = cl.get("path") or ""
    if not src or not Path(src).exists():
        return cl, "Clip file not found."
    ws_dir = workspace_dir(st.session_state.get("workspace_key", "default"))
    out = ws_dir / f"{safe_name(Path(src).stem)}_social_{uuid.uuid4().hex[:6]}.mp4"
    ok, msg = make_social_ready(src, out)
    if not ok:
        return cl, msg
    stt = Path(src).stat()
    upd = dict(cl)
    upd["social"] = {"src": src, "mtime": stt.st_mtime, "size": stt.st_size, "path": str(out)}
    return upd, "Ready"


def _safe_download_button(label: str, path: str, file_name: str, mime: str, key: str, **kw):
    """Download button that never reruns the page (so the preview player does not reload after a click).
    Falls back to simpler forms on older Streamlit versions."""
    p = Path(path)
    big = p.exists() and p.stat().st_size > SOCIAL_LAZY_ABOVE_MB * 1048576
    forms = (["lazy"] if big else []) + ["ignore", "plain"]
    data_cache: dict = {}

    def _bytes() -> bytes:
        if "b" not in data_cache:
            data_cache["b"] = p.read_bytes() if p.exists() else b""
        return data_cache["b"]

    last_exc: Exception | None = None
    for i, form in enumerate(forms):
        try:
            if form == "lazy":
                return st.download_button(label, data=lambda: p.read_bytes(), file_name=file_name, mime=mime,
                                          key=key, on_click="ignore", **kw)
            if form == "ignore":
                return st.download_button(label, data=_bytes(), file_name=file_name, mime=mime,
                                          key=key, on_click="ignore", **kw)
            return st.download_button(label, data=_bytes(), file_name=file_name, mime=mime, key=key, **kw)
        except Exception as exc:  # older Streamlit: fall through to the next, simpler form
            last_exc = exc
    if last_exc:
        raise last_exc


def _lazy_zip_button(label: str, items: list, file_name: str, key: str, manifest_text: str | None = None, **kw):
    try:
        return st.download_button(label, data=lambda: build_zip_bytes(items, manifest_text=manifest_text),
                                  file_name=file_name, mime="application/zip", key=key, on_click="ignore", **kw)
    except Exception:  # older Streamlit
        return st.download_button(label, build_zip_bytes(items, manifest_text=manifest_text),
                                  file_name=file_name, mime="application/zip", key=key, **kw)


def _clip_download_name(cl: dict, idx: int) -> str:
    base = safe_name(str(st.session_state.get("project_name") or "clip"))
    return f"{base}_clip_{idx + 1}.mp4"


# ---------- sound: mute / unmute after extraction ----------
def clip_sound_state(cl: dict) -> str:
    """'on' | 'muted' (can be switched back on) | 'muted_locked' (muted earlier, no backup) | 'none' (no sound at all)."""
    meta = cl.get("meta") or {}
    backup = cl.get("sound_backup") or ""
    if meta.get("muted_post") and backup and Path(backup).exists():
        return "muted"
    if meta.get("muted"):
        return "muted_locked"
    p = cl.get("path") or ""
    if p and Path(p).exists():
        stt = Path(p).stat()
        if not _probe_cached(p, stt.st_mtime, stt.st_size).get("has_audio", True):
            return "none"
    return "on"


def mute_clip_audio(cl: dict) -> tuple[dict, str]:
    """Silence a finished clip. The video is copied (instant, no quality loss); the old sound is kept so it can be restored."""
    src = cl.get("path") or ""
    if not src or not Path(src).exists():
        return cl, "Clip file not found."
    if not ffmpeg_ready():
        return cl, "FFmpeg is not available."
    stt = Path(src).stat()
    info = _probe_cached(src, stt.st_mtime, stt.st_size)
    dur = max(0.5, float(info.get("duration") or 1.0))
    ws_dir = workspace_dir(st.session_state.get("workspace_key", "default"))
    tag = uuid.uuid4().hex[:6]
    stem = safe_name(Path(src).stem)
    backup = ""
    if info.get("has_audio", True):
        b_path = ws_dir / f"{stem}_sound_{tag}.m4a"
        r0 = run_cmd(["ffmpeg", "-y", "-i", src, "-vn", "-map", "0:a:0", "-c:a", "aac", "-b:a", "192k", str(b_path)], timeout=600)
        if r0.returncode == 0 and b_path.exists() and b_path.stat().st_size > 0:
            backup = str(b_path)
        else:
            b_path.unlink(missing_ok=True)
    out = ws_dir / f"{stem}_muted_{tag}.mp4"
    cmd = ["ffmpeg", "-y", "-i", src, "-f", "lavfi", "-t", f"{dur:.3f}", "-i", "anullsrc=channel_layout=stereo:sample_rate=48000",
           "-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy", "-c:a", "aac", "-b:a", "32k", "-shortest",
           "-movflags", "+faststart", str(out)]
    res = run_cmd(cmd, timeout=600)
    if res.returncode != 0 or not out.exists() or out.stat().st_size == 0:
        out.unlink(missing_ok=True)
        return cl, (res.stderr or "Could not mute this clip.")[-500:]
    upd = dict(cl)
    meta = dict(cl.get("meta") or {})
    meta["muted"] = True
    meta["muted_post"] = True
    upd["meta"] = meta
    upd["path"] = str(out)
    if backup:
        upd["sound_backup"] = backup
    return upd, "Muted. The clip is now silent on every platform." + ("" if backup else " (The old sound could not be kept, so it cannot be switched back on.)")


def unmute_clip_audio(cl: dict) -> tuple[dict, str]:
    """Put the clip's original sound back (works while the clip length is unchanged)."""
    src = cl.get("path") or ""
    backup = cl.get("sound_backup") or ""
    if not src or not Path(src).exists():
        return cl, "Clip file not found."
    if not backup or not Path(backup).exists():
        return cl, "The original sound is no longer stored for this clip."
    stt = Path(src).stat()
    vdur = float(_probe_cached(src, stt.st_mtime, stt.st_size).get("duration") or 0.0)
    bst = Path(backup).stat()
    adur = float(_probe_cached(backup, bst.st_mtime, bst.st_size).get("duration") or 0.0)
    if vdur and adur and abs(vdur - adur) > 0.4:
        return cl, (f"The clip was trimmed or sped up after muting ({vdur:.1f}s now vs {adur:.1f}s of sound), "
                    "so the old sound would be out of sync. Use Revert in the Pro Editor or re-extract.")
    ws_dir = workspace_dir(st.session_state.get("workspace_key", "default"))
    out = ws_dir / f"{safe_name(Path(src).stem)}_sound_on_{uuid.uuid4().hex[:6]}.mp4"
    cmd = ["ffmpeg", "-y", "-i", src, "-i", backup, "-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy",
           "-c:a", "aac", "-b:a", "160k", "-ar", "48000", "-ac", "2", "-shortest", "-movflags", "+faststart", str(out)]
    res = run_cmd(cmd, timeout=600)
    if res.returncode != 0 or not out.exists() or out.stat().st_size == 0:
        out.unlink(missing_ok=True)
        return cl, (res.stderr or "Could not restore the sound.")[-500:]
    upd = dict(cl)
    meta = dict(cl.get("meta") or {})
    meta["muted"] = False
    meta.pop("muted_post", None)
    upd["meta"] = meta
    upd["path"] = str(out)
    upd.pop("sound_backup", None)
    return upd, "Sound is back on."


def _cb_sound_change(idx: int, mute: bool, apply_all: bool) -> None:
    ss = st.session_state
    clips = ss.get("clips") or []
    targets = list(range(len(clips))) if apply_all else [idx]
    def change(clip, _i):
        state = clip_sound_state(clip)
        if (mute and state in ("muted", "muted_locked", "none")) or (not mute and state != "muted"):
            return clip, "Nothing to change."
        return (mute_clip_audio if mute else unmute_clip_audio)(clip)

    report = run_clip_batch(targets, change, "Sound", "post_mute" if mute else "post_unmute", show_progress=False)
    ss.pop("batch_report", None)
    ss["sound_note"] = " · ".join(report["failed"] + report["done"]) or "Nothing to change."


def render_clip_sound_controls(idx: int, key_prefix: str) -> None:
    ss = st.session_state
    clips = ss.get("clips") or []
    if not (0 <= idx < len(clips)):
        return
    cl = clips[idx]
    if not (cl.get("path") and Path(cl["path"]).exists()):
        return
    state = clip_sound_state(cl)
    c1, c2 = st.columns([1.3, 1.0])
    with c1:
        if state == "on":
            st.markdown("🔊 **Sound is on** in this clip.")
        elif state == "muted":
            st.markdown("🔇 **This clip is muted.** You can switch the sound back on.")
        elif state == "muted_locked":
            st.markdown("🔇 **This clip was muted when it was made**, so the original sound was not kept.")
        else:
            st.markdown("🔇 This clip has no sound track.")
    with c2:
        apply_all = bool(len(clips) > 1 and st.checkbox("All clips", key=f"{key_prefix}_snd_all_{idx}",
                                                          help="Apply the change to every extracted clip."))
        if state == "on":
            st.button("🔇 Mute this clip", key=f"{key_prefix}_mute_{idx}", width="stretch",
                      on_click=_cb_sound_change, args=(idx, True, apply_all),
                      help="Silences the finished clip. Fast, no quality loss, and you can undo it.")
        elif state == "muted":
            st.button("🔊 Turn sound back on", key=f"{key_prefix}_unmute_{idx}", width="stretch",
                      on_click=_cb_sound_change, args=(idx, False, apply_all))
        elif state == "muted_locked" and len(clips) > 1:
            st.button("🔇 Mute the other clips", key=f"{key_prefix}_mute_rest_{idx}", width="stretch",
                      on_click=_cb_sound_change, args=(idx, True, True))
    note = ss.pop("sound_note", "")
    if note:
        st.success(note)


# ---------- download center ----------
def _cb_prepare_social(idx: int, all_clips: bool) -> None:
    ss = st.session_state
    clips = ss.get("clips") or []
    targets = list(range(len(clips))) if all_clips else [idx]
    done, failed = 0, []
    for t in targets:
        if not (0 <= t < len(clips)) or not (clips[t].get("path") and Path(clips[t]["path"]).exists()):
            continue
        stt = Path(clips[t]["path"]).stat()
        ok, _ = _social_report_cached(clips[t]["path"], stt.st_mtime, stt.st_size)
        if ok or social_ready_path(clips[t]):
            continue
        rec, msg = prepare_social_copy(clips[t])
        if msg == "Ready":
            clips[t] = rec
            done += 1
        else:
            failed.append(f"Clip {t + 1}: {msg}")
    ss["social_note"] = (f"Made {done} clip(s) ready for social media." if done else "Nothing needed converting.") + \
        ((" Problems: " + " | ".join(failed)) if failed else "")
    try:
        save_workspace_state(checkpoint_label="social_ready")
    except Exception:
        pass


def render_download_center(idx: int, key_prefix: str) -> None:
    """Download area. Put it ABOVE any video player so it shows up first and never waits for the player."""
    ss = st.session_state
    clips = ss.get("clips") or []
    if not (0 <= idx < len(clips)):
        return
    cl = clips[idx]
    path = cl.get("path") or ""
    if not path or not Path(path).exists():
        return
    with st.container(border=True):
        st.markdown("#### ⬇ Download this clip")
        stt = Path(path).stat()
        ok, problems = _social_report_cached(path, stt.st_mtime, stt.st_size)
        alt = None if ok else social_ready_path(cl)
        file_path = path if ok else (str(alt) if alt else "")
        if ok or alt:
            st.caption("✅ Works on Android, iPhone/iPad, Windows and Mac, and uploads straight to TikTok, Instagram, "
                       "YouTube, Facebook, X and WhatsApp (MP4 · H.264 · AAC).")
        else:
            st.caption("⚠ This file needs one quick conversion first so every phone and app accepts it: "
                       + "; ".join(problems[:3]) + ".")
        d1, d2, d3 = st.columns([1.5, 1.0, 1.0])
        with d1:
            if file_path:
                mb = Path(file_path).stat().st_size / 1048576.0
                _safe_download_button(f"⬇ Download MP4 ({mb:.1f} MB)", file_path, _clip_download_name(cl, idx),
                                      "video/mp4", f"{key_prefix}_dl_{idx}", type="primary", width="stretch")
            else:
                multi = len([c for c in clips if c.get("path")]) > 1
                all_c = bool(multi and st.checkbox("Convert all clips", key=f"{key_prefix}_prep_all_{idx}"))
                st.button("⚙ Get it ready to download", key=f"{key_prefix}_prep_{idx}", type="primary", width="stretch",
                          on_click=_cb_prepare_social, args=(idx, all_c),
                          help="Re-encodes once (about as long as the clip) into the format all platforms accept.")
        with d2:
            srt_bytes = None
            if cl.get("srt_path") and Path(cl["srt_path"]).exists():
                srt_bytes = Path(cl["srt_path"]).read_bytes()
            if srt_bytes:
                try:
                    st.download_button("📄 Captions (.SRT)", srt_bytes, file_name=f"{_clip_download_name(cl, idx)[:-4]}.srt",
                                       mime="application/x-subrip", key=f"{key_prefix}_dlsrt_{idx}", width="stretch",
                                       on_click="ignore")
                except Exception:
                    st.download_button("📄 Captions (.SRT)", srt_bytes, file_name=f"{_clip_download_name(cl, idx)[:-4]}.srt",
                                       mime="application/x-subrip", key=f"{key_prefix}_dlsrt2_{idx}", width="stretch")
        with d3:
            if ok or alt:
                st.caption("Tip: on iPhone, tap Download then **Save to Files / Photos**. On Android it lands in Downloads.")
        note = ss.pop("social_note", "")
        if note:
            st.info(note)


# ----------------------------- NAVIGATION, LANDING & POLISH ------------
# ----------------------------- QUICK MODE: UPLOAD -> CLIP -> EXPORT ---------------
def clean_temp_files(min_age_s: int = 600) -> tuple[int, float]:
    """Delete leftover render scraps. Videos, clips, subtitles and saved work are never touched."""
    return purge_scratch(float(min_age_s))


def quick_make_clips(seconds: float, count: int, mute: bool) -> tuple[int, list[str]]:
    """Pick the strongest continuous moments of the loaded video(s) and render 9:16 720p clips."""
    ss = st.session_state
    keys = ("auto_clip_seconds", "auto_clip_count", "moments_per_clip")
    before = {k: ss.get(k) for k in keys}
    ss["auto_clip_seconds"], ss["auto_clip_count"], ss["moments_per_clip"] = float(seconds), int(count), 1
    try:
        cands = refresh_auto_candidates("pick_new")
    finally:
        for k, v in before.items():
            ss[k] = v
    notes_q: list[str] = []
    if len(cands) < int(count):
        notes_q.append(f"Only enough unused footage for {len(cands)} of the {int(count)} clip(s) you asked for. "
                       "Nothing was repeated. Add more video or shorten the clips.")
    ss["_quick_notes"] = notes_q

    ws_dir = workspace_dir(ss.get("workspace_key", "default"))
    infos = {v.get("path"): (v.get("info") or {}) for v in ss.get("source_videos") or []}
    typed_hook = normalize_english_subtitle_text(str(ss.get("custom_hook_fallback") or ""))[:64]
    wm_mode = ss.get("logo_watermark_mode", "Standard Corner (Subtle)")
    made, errors = 0, []
    bar = st.progress(0.0, text="Making clips...")
    for i, cand in enumerate(cands):
        moments = cand.get("moments") or []
        if not moments:
            continue
        number = len(ss.get("clips") or []) + 1
        source = moments[0]["source"]
        info = infos.get(source) or probe_video(source)
        seconds_planned = sum(max(0.1, float(m["end"]) - float(m["start"])) for m in moments)
        stem = f"quick_clip{number}_{uuid.uuid4().hex[:6]}"
        out = ws_dir / f"{stem}.mp4"
        clean = ws_dir / f"{stem}_clean.mp4"
        try:
            gate = verify_before_render(moments, seconds_planned)
            if not gate["moments"]:
                errors.append(f"Clip {number}: skipped, no unused footage left for it.")
                continue
            if gate["issues"]:
                moments = gate["moments"]
                cand["moments"] = moments
                refresh_candidate_fields(cand)
                seconds_planned = sum(max(0.1, float(m["end"]) - float(m["start"])) for m in moments)
                ss.setdefault("_quick_notes", []).extend(gate["issues"])
            source = moments[0]["source"]
            rules_begin_clip()
            hook = rules_localize_hook(typed_hook) if typed_hook else ""
            render_stitched_clip(
                source=source, output=str(out), clean_output_path=str(clean), moments=moments,
                aspect="9:16 Vertical", resolution="720p HD", crf=22, logo=ss.get("logo_path"),
                hook_banner_text=hook, hook_banner_duration=hook_banner_seconds(ss.get("hook_banner_scope")),
                src_w=int(info.get("width") or 1280), src_h=int(info.get("height") or 720),
                encode_preset="ultrafast", fit_mode=ss.get("vertical_fit_mode") or SMART_CROP, mute_original=mute, logo_watermark_mode=wm_mode,
            )
            start = float(moments[0]["start"])
            meta = {**cand, "mode": "Quick Mode", "moments": moments, "start": start,
                    "end": round(start + seconds_planned, 1), "aspect": "9:16 Vertical", "fit_mode": ss.get("vertical_fit_mode") or SMART_CROP,
                    "logo_watermark_mode": wm_mode, "muted": mute, "hook": hook, "hook_enabled": bool(hook),
                    "subtitles_burned_en": False,
                    "logo_burned": bool(ss.get("logo_path") and Path(ss["logo_path"]).exists())}
            pack = rules_finish_copy(empty_copy_pack())
            meta["rules"] = rules_snapshot(meta)
            rec = {"name": f"Quick clip {number} (9:16)", "path": str(out), "clean_path": str(clean),
                   "srt_path": None, "start": start, "end": meta["end"], "aspect": "9:16 Vertical",
                   "resolution": "720p HD", "meta": meta,
                   **{k: pack[k] for k in ("caption_style", "youtube", "instagram", "facebook", "caption", "description")}}
            rec, _ = maybe_apply_music(rec)
            rec.setdefault("meta", {}).update(snapshot_preset_meta())
            rec["meta"]["wm_enabled"] = wm_active()
            ss["clips"] = list(ss.get("clips") or []) + [rec]
            ledger_record(moments)
            made += 1
        except Exception as exc:
            out.unlink(missing_ok=True)
            clean.unlink(missing_ok=True)
            errors.append(f"Clip {number}: {str(exc)[-600:]}")
        bar.progress((i + 1) / max(1, len(cands)), text=f"Made {made} of {len(cands)}")
    ss.pop("_clean_notes", None)
    ss["auto_candidates"] = []
    sync_legacy_keys_to_active_video()
    if made:
        save_workspace_state(checkpoint_label="quick_rendered")
    return made, errors


def render_quick_mode() -> None:
    ss = st.session_state
    st.subheader("⚡ Quick Mode")

    st.markdown("**1 · Upload**")
    loaded = list(ss.get("source_videos") or [])
    if loaded:
        st.caption("Loaded: " + ", ".join(str(v.get("name")) for v in loaded))
    if len(loaded) < MAX_SOURCE_VIDEOS:
        # a new key after each load releases the uploaded bytes from memory
        up = st.file_uploader("Choose a video", type=["mp4", "mov", "m4v", "webm", "mkv"],
                              key=f"wf_video_upq_{ss.get('_quick_up_n', 0)}")
        if up is not None:
            if up.size > MAX_UPLOAD_MB * 1024 * 1024:
                st.error(f"That file is over the {MAX_UPLOAD_MB} MB limit.")
            else:
                try:
                    with st.spinner("Saving and checking your video..."):
                        add_source_video_slot(up.name, save_upload(up))
                    ss["_quick_up_n"] = ss.get("_quick_up_n", 0) + 1
                    st.rerun()
                except Exception as exc:
                    st.error(f"Video error: {exc}")

    st.markdown("**2 · Clip**")
    st.text_input("Your hook (optional)", key="custom_hook_fallback", max_chars=64,
                  placeholder="Leave blank for no hook")
    c1, c2 = st.columns(2)
    seconds = c1.number_input("Seconds per clip", float(MIN_CLIP_SECONDS), float(MAX_CLIP_SECONDS), 30.0, 1.0, key="quick_seconds")
    count = c2.number_input("Number of clips", 1, 6, 1, 1, key="quick_count")
    mute = st.checkbox("Mute original sound", key="quick_mute")
    render_category_picker("quick")
    if st.button("✂️ Make clips", type="primary", width="stretch", key="quick_go",
                 disabled=not (ss.get("source_videos") and ffmpeg_ready())):
        made, errors = quick_make_clips(seconds, int(count), mute)
        for note in ss.pop("_quick_notes", []) or []:
            st.warning(note)
        if made:
            st.success(f"Made {made} clip(s). Download below.")
        elif not errors:
            st.warning("No unused moments left. Try shorter clips, or use Re-clip fresh.")
        for msg in errors:
            st.error(msg)

    st.markdown("**3 · Export**")
    clips = [(i, c) for i, c in enumerate(ss.get("clips") or []) if c.get("path") and Path(c["path"]).exists()]
    if not clips:
        st.caption("Your finished clips will appear here.")
    for i, clip in reversed(clips):
        _safe_download_button(f"⬇ {clip.get('name', 'Clip')}", clip["path"], Path(clip["path"]).name,
                              "video/mp4", f"quick_dl_{i}")




# =====================================================================================
# STUDIO TOOLS: storage guard, 9:16 reframe lab, timeline, AI quality check, finishing, platform export
# =====================================================================================
PLATFORM_PRESETS = {
    "TikTok": {"w": 1080, "h": 1920, "fps": 30, "crf": 20, "maxrate": "10M", "abr": "128k", "ar": 44100, "lufs": -14, "max_s": 600,
               "note": "1080×1920 · 30 fps · H.264 · AAC 128k · ≤10 min"},
    "Instagram Reels": {"w": 1080, "h": 1920, "fps": 30, "crf": 21, "maxrate": "8M", "abr": "128k", "ar": 44100, "lufs": -14, "max_s": 90,
                        "note": "1080×1920 · 30 fps · H.264 · AAC 128k · ≤90 s"},
    "YouTube Shorts": {"w": 1080, "h": 1920, "fps": 30, "crf": 19, "maxrate": "12M", "abr": "192k", "ar": 48000, "lufs": -14, "max_s": 180,
                       "note": "1080×1920 · 30 fps · H.264 · AAC 192k · ≤3 min"},
}
TL_TRANSITIONS = {"None (hard cut)": "", "Crossfade": "fade", "Dip to black": "fadeblack", "Wipe left": "wipeleft",
                  "Slide left": "slideleft", "Zoom in": "zoomin"}
STUDIO_STATE_KEYS = {"timeline_state": {}, "export_results": []}
STATE_FIELDS += list(STUDIO_STATE_KEYS.keys())

# ----------------------------- storage guard -----------------------------
SCRATCH_PATTERNS = ("hook_*.txt", "caption*_*.txt", "captions_*.ass", "frame_*.jpg", "contact_*.jpg", "audio_*.mp3", "vo_raw_*.mp3",
                    "seg_*.mp4", "joined_*.mp4", "lookprev_*.jpg", "proprev_*.jpg", "rfprev_*.jpg", "tlthumb_*.jpg",
                    "tlprev_*.jpg", "afprev_*.mp3", "*.part", "*.tmp", "tlwork_*.mp4", "exp_*.part.mp4")


def _dir_size_mb(path: Path, budget_s: float = 2.5) -> float:
    total, t0 = 0, time.time()
    stack = [str(path)]
    while stack and time.time() - t0 < budget_s:
        cur = stack.pop()
        try:
            with os.scandir(cur) as it:
                for e in it:
                    try:
                        if e.is_dir(follow_symlinks=False):
                            stack.append(e.path)
                        else:
                            total += e.stat(follow_symlinks=False).st_size
                    except OSError:
                        pass
        except OSError:
            pass
    return round(total / 1048576, 1)


def _scratch_files(min_age_s: float = 0.0) -> list[Path]:
    ws = workspace_dir(st.session_state.get("workspace_key", "default"))
    prot, now, out = protected_paths(), time.time(), []
    for folder in {WORK_DIR, ws}:
        for pat in SCRATCH_PATTERNS:
            for f in Path(folder).glob(pat):
                try:
                    if str(f) in prot or now - f.stat().st_mtime < min_age_s:
                        continue
                    out.append(f)
                except OSError:
                    pass
    return out


def protected_paths() -> set:
    """Every file path the project still points at (clips, sources, logos, music...). Never deleted by clean-up."""
    ss, found = st.session_state, set()

    def walk(v, depth=0):
        if depth > 6:
            return
        if isinstance(v, str):
            if v.startswith("/") or ":\\" in v[:4]:
                found.add(v)
        elif isinstance(v, dict):
            for x in v.values():
                walk(x, depth + 1)
        elif isinstance(v, (list, tuple)):
            for x in v:
                walk(x, depth + 1)

    for k in ("clips", "source_videos", "logo_path", "music_path", "voiceover_audio_path", "full_srt_path", "broken_parts",
              "timeline_state", "export_results"):
        walk(ss.get(k))
    return found


def purge_scratch(min_age_s: float = 0.0) -> tuple[int, float]:
    n, freed = 0, 0
    for f in _scratch_files(min_age_s):
        try:
            sz = f.stat().st_size
            f.unlink()
            n, freed = n + 1, freed + sz
        except OSError:
            pass
    gc.collect()
    return n, round(freed / 1048576, 1)


def purge_orphans(older_than_h: float = 48.0) -> tuple[int, float]:
    """Old rendered files that no clip, saved project or checkpoint refers to any more."""
    ws = workspace_dir(st.session_state.get("workspace_key", "default"))
    prot, now = protected_paths(), time.time()
    texts = ""
    try:
        for jf in [ws / "workspace_state.json", *sorted((ws / "checkpoints").glob("*.json"))[-12:]]:
            if jf.exists():
                texts += jf.read_text(encoding="utf-8", errors="ignore")
    except Exception:
        pass
    n, freed = 0, 0
    for f in ws.glob("*.mp4"):
        try:
            if str(f) in prot or f.name in texts or now - f.stat().st_mtime < older_than_h * 3600:
                continue
            sz = f.stat().st_size
            f.unlink()
            n, freed = n + 1, freed + sz
        except OSError:
            pass
    return n, round(freed / 1048576, 1)


def maybe_auto_cleanup() -> None:
    """Quietly sweep render scraps at most every 3 minutes (and always keeps anything the project uses)."""
    ss = st.session_state
    if time.time() - float(ss.get("_auto_clean_ts", 0.0) or 0.0) < 180:
        return
    ss["_auto_clean_ts"] = time.time()
    try:
        n, mb = purge_scratch(min_age_s=300)
        if n:
            ss["_auto_clean_note"] = f"Auto-cleaned {n} leftover file(s), freed {mb} MB."
    except Exception:
        pass


def ensure_space(min_mb: float = 300.0) -> None:
    """Called before heavy renders: tries a scratch sweep first, then fails with a clear message instead of a half-written file."""
    free = free_disk_mb()
    if 0 <= free < min_mb:
        purge_scratch(0)
        free = free_disk_mb()
        if 0 <= free < min_mb:
            raise RuntimeError(f"Only {free:.0f} MB of disk is free (need about {min_mb:.0f} MB). Use Clear Temp Files or delete old clips.")


def streamlit_upload_limit_mb() -> int | None:
    try:
        v = st.get_option("server.maxUploadSize")
        return int(v) if v else None
    except Exception:
        return None


def write_streamlit_upload_config(max_mb: int) -> str:
    cfg = Path.cwd() / ".streamlit" / "config.toml"
    cfg.parent.mkdir(parents=True, exist_ok=True)
    text = cfg.read_text(encoding="utf-8") if cfg.exists() else ""
    line = f"maxUploadSize = {int(max_mb)}"
    if re.search(r"^\s*maxUploadSize\s*=", text, flags=re.M):
        text = re.sub(r"^\s*maxUploadSize\s*=.*$", line, text, flags=re.M)
    elif re.search(r"^\[server\]\s*$", text, flags=re.M):
        text = re.sub(r"^\[server\]\s*$", "[server]\n" + line, text, count=1, flags=re.M)
    else:
        text = (text.rstrip() + "\n\n" if text.strip() else "") + "[server]\n" + line + "\n"
    cfg.write_text(text, encoding="utf-8")
    return str(cfg)


def _storage_body() -> None:
    ws = workspace_dir(st.session_state.get("workspace_key", "default"))
    try:
        usage = shutil.disk_usage(WORK_DIR)
        used_frac = usage.used / max(1, usage.total)
        st.progress(min(1.0, used_frac), text=f"Disk {usage.used / 1073741824:.1f} / {usage.total / 1073741824:.1f} GB used · "
                                              f"{usage.free / 1073741824:.1f} GB free")
        if usage.free < 400 * 1048576:
            st.error("Almost out of disk. Clear temp files or delete old clips.")
    except Exception:
        st.caption("Disk usage unavailable here.")
    scratch = _scratch_files(0)
    scratch_mb = round(sum(f.stat().st_size for f in scratch if f.exists()) / 1048576, 1)
    c1, c2 = st.columns(2)
    c1.metric("This project", f"{_dir_size_mb(ws, 1.5):.0f} MB")
    c2.metric("Temp scraps", f"{scratch_mb:.0f} MB")
    if st.session_state.get("_auto_clean_note"):
        st.caption(st.session_state["_auto_clean_note"])


try:
    _storage_fragment = st.fragment(run_every=20)(_storage_body)
except Exception:
    _storage_fragment = _storage_body


def render_storage_panel() -> None:
    ss = st.session_state
    st.markdown("**💽 Storage**")
    _storage_fragment()
    if st.button("🧹 Clear Temp Files", width="stretch", key="sp_clear_temp",
                 help="Deletes render scraps, preview images and cached scans. Clips, uploads and saved work stay."):
        n, mb = purge_scratch(0)
        ss["_reframe_cache"] = {}
        ss.pop("_qc_cache", None)
        st.success(f"Removed {n} file(s), freed {mb} MB.")
    with st.expander("Upload limits & deep clean"):
        srv = streamlit_upload_limit_mb()
        st.caption(f"App limit per file: **{MAX_UPLOAD_MB} MB** (env `CLIPSTREAM_MAX_UPLOAD_MB`). "
                   f"Streamlit server limit: **{srv if srv else 'unknown'} MB**.")
        if srv and srv < MAX_UPLOAD_MB:
            st.warning(f"Streamlit only accepts files up to {srv} MB right now, so a 600 MB upload is rejected before the app sees it.")
        want = st.number_input("Raise server upload limit to (MB)", 200, 20480, int(min(MAX_UPLOAD_MB, 2048)), 100, key="sp_srv_limit")
        if st.button("Write .streamlit/config.toml", key="sp_write_cfg", width="stretch"):
            try:
                st.success(f"Saved `maxUploadSize = {int(want)}` to {write_streamlit_upload_config(int(want))}. Restart the app to apply.")
            except Exception as exc:
                st.error(f"Could not write the file: {exc}. Add it to your host's Streamlit config instead.")
        st.caption("Files are written to disk in 16 MB chunks and only their path is kept in memory.")
        if st.button("Remove old unused renders (2+ days)", key="sp_orphans", width="stretch"):
            n, mb = purge_orphans(48)
            st.success(f"Removed {n} unused render(s), freed {mb} MB.")


# ----------------------------- small ffmpeg helpers -----------------------------
def _ts(v) -> float:
    try:
        return float(v)
    except Exception:
        return 0.0


def _ws() -> Path:
    return workspace_dir(st.session_state.get("workspace_key", "default"))


def _new_out(stem: str, tag: str, ext: str = ".mp4") -> Path:
    return _ws() / f"{safe_name(Path(stem).stem).split('_' + tag)[0]}_{tag}_{next(tempfile._get_candidate_names())}{ext}"


def _pcm_mono(path: str, max_s: float = 1500.0, sr: int = 8000):
    """Mono 8 kHz audio as a numpy float array (streamed from FFmpeg, capped length)."""
    import numpy as np
    r = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-t", f"{max_s:.0f}", "-i", str(path), "-vn", "-ac", "1", "-ar", str(sr),
                        "-f", "s16le", "-"], capture_output=True)
    if r.returncode != 0 or not r.stdout:
        return np.zeros(0, dtype=np.float32), sr
    return np.frombuffer(r.stdout, dtype=np.int16).astype(np.float32) / 32768.0, sr


def _frame_db(x, sr: int, win_s: float = 0.05):
    import numpy as np
    n = max(1, int(sr * win_s))
    k = len(x) // n
    if k == 0:
        return np.zeros(0)
    fr = x[: k * n].reshape(k, n)
    rms = np.sqrt((fr ** 2).mean(axis=1) + 1e-12)
    return 20 * np.log10(rms + 1e-9)


def _runs(mask, min_len: int):
    import numpy as np
    out, i, n = [], 0, len(mask)
    while i < n:
        if mask[i]:
            j = i
            while j < n and mask[j]:
                j += 1
            if j - i >= min_len:
                out.append((i, j))
            i = j
        else:
            i += 1
    return out


# ----------------------------- AI quality check -----------------------------
def qc_analyze(clip: dict) -> dict:
    """Scan one clip. Every number comes from FFmpeg / audio samples, nothing is guessed. Returns issues + stats."""
    import numpy as np
    path = clip.get("path")
    info = probe_video(path)
    dur = float(info.get("duration") or 0.0)
    issues: list[dict] = []
    nid = [0]

    def add(kind, s, e, msg, fix, sev="warn"):
        nid[0] += 1
        issues.append({"id": f"{kind}{nid[0]}", "kind": kind, "start": round(max(0.0, s), 2), "end": round(min(dur, e), 2),
                       "msg": msg, "fix": fix, "sev": sev})

    # ---- video pass: black, frozen, scene cuts (low-res, 10 fps) ----
    vf = ("fps=10,scale=320:-2,blackdetect=d=0.25:pix_th=0.12,freezedetect=n=0.003:d=1.0,"
          "select=gt(scene\\,0.45),showinfo")
    r = subprocess.run(["ffmpeg", "-nostdin", "-hide_banner", "-i", str(path), "-an", "-vf", vf, "-f", "null", "-"],
                       capture_output=True, text=True, timeout=600)
    err = r.stderr or ""
    for m in re.finditer(r"black_start:([\d.]+)\s+black_end:([\d.]+)", err):
        s, e = float(m.group(1)), float(m.group(2))
        if e - s >= 0.25:
            add("black", s, e, f"Black screen {s:.1f}s–{e:.1f}s", "cut")
    fs = [float(x) for x in re.findall(r"freeze_start:\s*([\d.]+)", err)]
    fe = [float(x) for x in re.findall(r"freeze_end:\s*([\d.]+)", err)]
    for i, s in enumerate(fs):
        e = fe[i] if i < len(fe) else dur
        if e - s >= 1.0:
            add("frozen", s, e, f"Frozen picture {s:.1f}s–{e:.1f}s ({e - s:.1f}s)", "cut")
    cuts = sorted({round(float(x), 2) for x in re.findall(r"pts_time:([\d.]+)", err)})

    # ---- audio: dead air, level, clipping, noise, hard start/stop ----
    speech_mask = None
    db = np.zeros(0)
    if info.get("has_audio", True):
        x, sr = _pcm_mono(path)
        db = _frame_db(x, sr)
        if len(db):
            fr_s = 0.05
            active = db > -42
            speech_mask = active
            for a, b in _runs(~active, int(0.9 / fr_s)):
                s, e = a * fr_s, b * fr_s
                if s <= 0.05 and e < 1.0:
                    continue
                add("deadair", s + 0.15, e - 0.15, f"Dead air {s:.1f}s–{e:.1f}s ({e - s:.1f}s of near-silence)", "cut", "info")
            act = db[active]
            floor = float(np.percentile(db, 10))
            if len(act) and float(np.mean(act)) < -30:
                add("audio_low", 0, dur, f"Audio is quiet (average speech ≈ {float(np.mean(act)):.0f} dBFS)", "audio")
            if len(act) and float(np.mean(act)) > -9:
                add("audio_loud", 0, dur, f"Audio is very loud (≈ {float(np.mean(act)):.0f} dBFS)", "audio")
            if float((np.abs(x) > 0.985).sum()) > max(20, 0.0005 * len(x)):
                add("audio_clip", 0, dur, "Audio clipping (distortion) detected", "audio", "high")
            if floor > -52 and len(act):
                add("audio_noise", 0, dur, f"Constant background noise (floor ≈ {floor:.0f} dBFS)", "audio")
            if len(db) > 6 and float(db[:3].mean()) > -30:
                add("hard_start", 0, 0.15, "Clip starts abruptly in the middle of a sound", "fade", "info")
            if len(db) > 6 and float(db[-3:].mean()) > -30:
                add("hard_end", max(0, dur - 0.15), dur, "Clip ends abruptly in the middle of a sound", "fade", "info")
    elif dur > 0:
        add("no_audio", 0, dur, "This clip has no audio track", "none", "info")

    # ---- awkward cuts: flash shots + audio jumps across a cut ----
    bounds = [0.0] + cuts + [dur]
    for a, b in zip(bounds[:-1], bounds[1:]):
        if 0 < b - a < 0.5 and a > 0.2 and b < dur - 0.2:
            add("flash_cut", a, b, f"Flash shot of only {b - a:.2f}s at {a:.1f}s", "cut", "info")
    for c in cuts:
        i = int(c / 0.05)
        if len(db) > i + 3 and i >= 3:
            before, after = float(db[i - 3:i].mean()), float(db[i:i + 3].mean())
            if before > -40 and after > -40 and abs(after - before) > 16:
                add("audio_jump", c - 0.1, c + 0.1, f"Cut at {c:.1f}s lands mid-sound with a {abs(after - before):.0f} dB level jump", "fade", "info")

    # ---- repeated sections: 16×16 perceptual hashes at 2 fps ----
    try:
        cmd = ["ffmpeg", "-nostdin", "-v", "error", "-i", str(path), "-an", "-vf", "fps=2,scale=16:16,format=gray", "-f", "rawvideo", "-"]
        rr = subprocess.run(cmd, capture_output=True, timeout=300)
        arr = np.frombuffer(rr.stdout, dtype=np.uint8)
        nfr = len(arr) // 256
        if nfr >= 16:
            fr = arr[: nfr * 256].reshape(nfr, 256).astype(np.float32)
            bits = fr > np.median(fr, axis=1, keepdims=True)
            W = 6
            seen_rep = []
            for j in range(W + 2, nfr - W + 1):
                wj = bits[j:j + W]
                if float(fr[j:j + W].std(axis=0).mean()) < 4:      # static picture: that is "frozen", not "repeated"
                    continue
                best = max(range(0, j - W + 1), key=lambda i: float((bits[i:i + W] == wj).mean()))
                sim = float((bits[best:best + W] == wj).mean())
                if sim > 0.95:
                    seen_rep.append((j / 2.0, (j + W) / 2.0, best / 2.0))
            merged = []
            for s, e, src in seen_rep:
                if merged and s <= merged[-1][1] + 0.6:
                    merged[-1][1] = max(merged[-1][1], e)
                else:
                    merged.append([s, e, src])
            for s, e, src in merged:
                if e - s >= 2.5:
                    add("repeat", s, e, f"Repeated section {s:.1f}s–{e:.1f}s (looks the same as {src:.1f}s)", "cut")
    except Exception:
        pass

    # ---- caption sync: cross-correlate caption on-time with speech activity ----
    srt = clip.get("srt_path")
    if srt and Path(srt).exists() and speech_mask is not None and len(speech_mask) > 40:
        try:
            cues = parse_srt_file(srt)
            n = len(speech_mask)
            cap = np.zeros(n, dtype=np.float32)
            for s, e, _t in cues:
                cap[max(0, int(s / 0.05)):min(n, int(e / 0.05) + 1)] = 1.0
            sp = speech_mask.astype(np.float32)
            if cap.sum() > 20 and sp.sum() > 20:
                def score(lag):
                    k = int(round(lag / 0.05))
                    a = np.roll(cap, k)
                    if k > 0:
                        a[:k] = 0
                    elif k < 0:
                        a[k:] = 0
                    return float((a * sp).sum() / max(1.0, float(((a + sp) > 0).sum())))      # overlap ÷ union (IoU)
                lags = [x / 10.0 for x in range(-30, 31)]
                sc = {lg: score(lg) for lg in lags}
                best = max(sc, key=sc.get)
                if abs(best) >= 0.4 and sc[best] - sc[0.0] > 0.10:
                    word = "early" if best > 0 else "late"
                    add("caption_sync", 0, dur, f"Captions look about {abs(best):.1f}s {word} against the speech "
                                                f"(match {sc[0.0] * 100:.0f}% → {sc[best] * 100:.0f}% after shifting)", "captions")
                    issues[-1]["lag"] = best
        except Exception:
            pass

    return {"issues": issues, "duration": dur, "cuts": cuts, "has_audio": bool(info.get("has_audio", True)), "path": path,
            "stamp": Path(path).stat().st_mtime}


def _merge_ranges(rs: list[tuple[float, float]], gap: float = 0.1) -> list[tuple[float, float]]:
    rs = sorted((s, e) for s, e in rs if e > s)
    out: list[list[float]] = []
    for s, e in rs:
        if out and s <= out[-1][1] + gap:
            out[-1][1] = max(out[-1][1], e)
        else:
            out.append([s, e])
    return [(a, b) for a, b in out]


def _remap_cues(cues: list[tuple], removed: list[tuple[float, float]]) -> list[tuple]:
    out = []
    for s, e, t in cues:
        def shift(v):
            return v - sum(min(v, b) - a for a, b in removed if v > a)
        ns, ne = shift(s), shift(e)
        if ne - ns >= 0.15:
            out.append((round(ns, 2), round(ne, 2), t))
    return out


def qc_cut_ranges(clip: dict, ranges: list[tuple[float, float]], label: str) -> tuple[dict, str]:
    src = clip.get("path")
    info = probe_video(src)
    dur = float(info.get("duration") or 0.0)
    rem = [(max(0.0, s), min(dur, e)) for s, e in _merge_ranges(ranges)]
    keep, cur = [], 0.0
    for s, e in rem:
        if s - cur >= 0.25:
            keep.append((cur, s))
        cur = max(cur, e)
    if dur - cur >= 0.25:
        keep.append((cur, dur))
    if not keep:
        return clip, "Nothing would be left after the cut, so it was skipped."
    if len(keep) > 60:
        return clip, "Too many separate cuts (over 60). Trim the clip first."
    has_a = bool(info.get("has_audio", True))
    parts, labs = [], []
    for i, (s, e) in enumerate(keep):
        parts.append(f"[0:v]trim=start={s:.3f}:end={e:.3f},setpts=PTS-STARTPTS[v{i}]")
        if has_a:
            parts.append(f"[0:a]atrim=start={s:.3f}:end={e:.3f},asetpts=PTS-STARTPTS,afade=t=in:d=0.02,afade=t=out:st={max(0.0, e - s - 0.02):.3f}:d=0.02[a{i}]")
            labs.append(f"[v{i}][a{i}]")
        else:
            labs.append(f"[v{i}]")
    parts.append(f"{''.join(labs)}concat=n={len(keep)}:v=1:a={1 if has_a else 0}[v]" + ("[a]" if has_a else ""))
    ensure_space(300)
    out = _new_out(src, "qc")
    cmd = ["ffmpeg", "-y", "-i", src, "-filter_complex", ";".join(parts), "-map", "[v]"] + (["-map", "[a]"] if has_a else [])
    cmd += ["-c:v", "libx264", "-preset", "veryfast", "-crf", "19", "-pix_fmt", "yuv420p"]
    cmd += (["-c:a", "aac", "-b:a", "160k"] if has_a else ["-an"]) + ["-movflags", "+faststart", str(out)]
    res = run_cmd(cmd, timeout=1200)
    if res.returncode != 0 or not out.exists() or out.stat().st_size == 0:
        out.unlink(missing_ok=True)
        return clip, (res.stderr[-600:] or "The cut failed.")
    kept = sum(e - s for s, e in keep)
    upd = _pro_finish_record(clip, out, kept, label)
    if clip.get("srt_path") and Path(clip["srt_path"]).exists():
        try:
            new_cues = _remap_cues(parse_srt_file(clip["srt_path"]), rem)
            if new_cues:
                upd["srt_path"] = str(write_srt_file(new_cues, kept, out.with_suffix(".srt")))
        except Exception:
            pass
    return upd, f"Removed {dur - kept:.1f}s · new length {kept:.1f}s."


def qc_fix_audio(clip: dict, kinds: set, target_lufs: float = -14.0) -> tuple[dict, str]:
    src = clip.get("path")
    chain = ["highpass=f=70"]
    if "audio_noise" in kinds:
        chain += ["afftdn=nr=14:nf=-28:tn=1", "agate=threshold=0.012:ratio=2:attack=10:release=250"]
    if "audio_clip" in kinds:
        chain += ["volume=-4dB"]
    chain += [f"loudnorm=I={target_lufs}:TP=-1.5:LRA=11", "alimiter=limit=0.95"]
    ensure_space(300)
    out = _new_out(src, "afx")
    res = run_cmd(["ffmpeg", "-y", "-i", src, "-map", "0:v", "-map", "0:a", "-c:v", "copy", "-af", ",".join(chain),
                   "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", str(out)], timeout=900)
    if res.returncode != 0 or not out.exists() or out.stat().st_size == 0:
        out.unlink(missing_ok=True)
        return clip, (res.stderr[-500:] or "Audio fix failed.")
    return _pro_finish_record(clip, out, float(probe_video(str(out)).get("duration") or 1.0), "audio repaired"), \
        "Audio cleaned (rumble filter" + (", noise reduction" if "audio_noise" in kinds else "") + f", loudness {target_lufs:g} LUFS, limiter)."


def qc_fix_fades(clip: dict) -> tuple[dict, str]:
    src = clip.get("path")
    dur = float(probe_video(src).get("duration") or 1.0)
    out = _new_out(src, "fd")
    res = run_cmd(["ffmpeg", "-y", "-i", src, "-c:v", "copy", "-af", f"afade=t=in:d=0.08,afade=t=out:st={max(0.0, dur - 0.12):.2f}:d=0.12",
                   "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", str(out)], timeout=600)
    if res.returncode != 0 or not out.exists():
        out.unlink(missing_ok=True)
        return clip, (res.stderr[-400:] or "Fade failed.")
    return _pro_finish_record(clip, out, dur, "edge fades"), "Added a short audio fade at the start and end."


def qc_fix_captions(clip: dict, lag: float) -> tuple[dict, str]:
    """Shift the subtitle timing by `lag` (positive = captions are early, so move them later)."""
    srt = clip.get("srt_path")
    cues = [(max(0.0, s + lag), max(0.1, e + lag), t) for s, e, t in parse_srt_file(srt)]
    meta = clip.get("meta") or {}
    if meta.get("subtitles_burned_en") or meta.get("subtitles_burned"):
        hook = str(meta.get("hook") or "")
        new, msg = compose_clip_from_base(clip, hook, float(meta.get("hook_seconds") or 8.0), cues,
                                          bool(meta.get("logo_burned")), False)
        return new, ("Captions re-timed and re-burned. " + msg) if new is not clip else msg
    dur = float(probe_video(clip["path"]).get("duration") or 1.0)
    upd = dict(clip)
    upd["srt_path"] = str(write_srt_file(cues, dur, _new_out(srt, "sync", ".srt")))
    return upd, f"Subtitle file shifted by {lag:+.1f}s."


def qc_fix_all(clip: dict, rep: dict) -> tuple[dict, list[str]]:
    msgs, cur = [], clip
    cut = [(i["start"], i["end"]) for i in rep["issues"] if i["fix"] == "cut"]
    audio = {i["kind"] for i in rep["issues"] if i["fix"] == "audio"}
    lag = next((i.get("lag") for i in rep["issues"] if i["kind"] == "caption_sync"), None)
    if lag is not None:                                   # timing fix first: cue times still match the file
        cur, m = qc_fix_captions(cur, lag)
        msgs.append("Captions: " + m)
    if cut:
        cur, m = qc_cut_ranges(cur, cut, "AI clean-up")
        msgs.append("Cuts: " + m)
    if audio:
        cur, m = qc_fix_audio(cur, audio)
        msgs.append("Audio: " + m)
    elif any(i["fix"] == "fade" for i in rep["issues"]):
        cur, m = qc_fix_fades(cur)
        msgs.append("Edges: " + m)
    return cur, msgs


# ----------------------------- timeline -----------------------------
def _tl_key(clip: dict) -> str:
    return Path(clip.get("pro_orig_path") or clip.get("path") or "x").name


def _tl_init(clip: dict) -> dict:
    book = st.session_state.setdefault("timeline_state", {})
    k = _tl_key(clip)
    info = probe_video(clip["path"])
    sig = f"{clip['path']}"
    ent = book.get(k)
    if not ent or ent.get("sig") != sig:
        book[k] = ent = {"sig": sig, "segs": [{"id": uuid.uuid4().hex[:6], "path": clip["path"], "start": 0.0,
                                               "end": round(float(info.get("duration") or 1.0), 2), "speed": 1.0, "trans": "None (hard cut)",
                                               "tdur": 0.5, "label": "Main"}], "undo": [], "redo": [], "hist": [], "rhist": []}
    return ent


def _tl_push(ent: dict) -> None:
    ent["undo"].append(json.loads(json.dumps(ent["segs"])))
    ent["undo"] = ent["undo"][-40:]
    ent["redo"] = []


def _seg_out_len(s: dict) -> float:
    return max(0.05, (float(s["end"]) - float(s["start"])) / max(0.25, float(s["speed"])))


def _atempo(speed: float) -> str:
    try:
        return _atempo_chain(speed)
    except Exception:
        return f"atempo={speed:.3f}"


def tl_render(clip: dict, segs: list[dict]) -> tuple[dict, str]:
    if not segs:
        return clip, "Add at least one segment."
    base = probe_video(clip["path"])
    W, H = int(base.get("width") or 1080) // 2 * 2, int(base.get("height") or 1920) // 2 * 2
    inputs, g, durs = [], [], []
    for i, s in enumerate(segs):
        p = s.get("path") or clip["path"]
        if not Path(p).exists():
            return clip, f"Segment {i + 1}: source file is missing."
        info = probe_video(p)
        st_, en_ = max(0.0, float(s["start"])), min(float(info.get("duration") or 0.0), float(s["end"]))
        if en_ - st_ < 0.2:
            return clip, f"Segment {i + 1} is too short (needs at least 0.2s)."
        sp = max(0.25, min(4.0, float(s["speed"])))
        d_out = (en_ - st_) / sp
        durs.append(d_out)
        inputs += ["-ss", f"{st_:.3f}", "-t", f"{en_ - st_:.3f}", "-i", p]
        g.append(f"[{i}:v]setpts=(PTS-STARTPTS)/{sp:.4f},scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},setsar=1,fps=30,format=yuv420p[v{i}]")
        if info.get("has_audio", True):
            at = f",{_atempo(sp)}" if abs(sp - 1.0) > 0.01 else ""
            g.append(f"[{i}:a]aresample=44100,aformat=sample_fmts=fltp:channel_layouts=stereo,asetpts=PTS-STARTPTS{at},"
                     f"apad,atrim=0:{d_out:.3f},asetpts=PTS-STARTPTS[a{i}]")
        else:
            g.append(f"anullsrc=r=44100:cl=stereo,atrim=0:{d_out:.3f},asetpts=PTS-STARTPTS[a{i}]")
    cv, ca, cur = "v0", "a0", durs[0]
    for i in range(1, len(segs)):
        name = segs[i].get("trans", "None (hard cut)")
        tr = TL_TRANSITIONS.get(name, "")
        td = min(float(segs[i].get("tdur", 0.5)), cur - 0.1, durs[i] - 0.1)
        if not tr or td < 0.1:
            g.append(f"[{cv}][v{i}]concat=n=2:v=1:a=0[cv{i}]")
            g.append(f"[{ca}][a{i}]concat=n=2:v=0:a=1[ca{i}]")
            cur += durs[i]
        else:
            g.append(f"[{cv}][v{i}]xfade=transition={tr}:duration={td:.2f}:offset={cur - td:.3f}[cv{i}]")
            g.append(f"[{ca}][a{i}]acrossfade=d={td:.2f}[ca{i}]")
            cur += durs[i] - td
        cv, ca = f"cv{i}", f"ca{i}"
    ensure_space(400)
    out = _new_out(clip["path"], "tl")
    cmd = ["ffmpeg", "-y", *inputs, "-filter_complex", ";".join(g), "-map", f"[{cv}]", "-map", f"[{ca}]",
           "-c:v", "libx264", "-preset", "veryfast", "-crf", "19", "-pix_fmt", "yuv420p",
           "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", str(out)]
    res = run_cmd(cmd, timeout=1800)
    if res.returncode != 0 or not out.exists() or out.stat().st_size == 0:
        out.unlink(missing_ok=True)
        return clip, (res.stderr[-700:] or "Timeline render failed.")
    return _pro_finish_record(clip, out, cur, "timeline edit"), f"Timeline rendered · {cur:.1f}s."


def _filmstrip(path: str, dur: float, n: int = 10) -> Path | None:
    out = _ws() / f"tlthumb_{abs(hash((path, round(dur, 1), n))) % 10**9}.jpg"
    if out.exists():
        return out
    res = run_cmd(["ffmpeg", "-y", "-i", path, "-vf", f"fps={n}/{max(0.5, dur):.3f},scale=90:-2,tile={n}x1", "-frames:v", "1", "-q:v", "5", str(out)], timeout=120)
    return out if res.returncode == 0 and out.exists() else None


def _frame_at(path: str, at: float, width: int = 360) -> Path | None:
    out = _ws() / f"tlprev_{next(tempfile._get_candidate_names())}.jpg"
    res = run_cmd(["ffmpeg", "-y", "-ss", f"{max(0.0, at):.2f}", "-i", path, "-frames:v", "1", "-vf", f"scale={width}:-2", "-q:v", "4", str(out)], timeout=60)
    return out if res.returncode == 0 and out.exists() and out.stat().st_size else None


def _commit_clip(i: int, new: dict, label: str) -> None:
    ss = st.session_state
    ss["clips"][i] = new
    try:
        ss.get("_qc_cache", {}).pop(i, None)
    except Exception:
        pass
    save_workspace_state(checkpoint_label=label)


def _tab_timeline(i: int, clip: dict) -> None:
    ss = st.session_state
    ent = _tl_init(clip)
    segs = ent["segs"]
    info = probe_video(clip["path"])
    total = sum(_seg_out_len(s) for s in segs)
    st.caption("Cut, reorder, retime and join parts of this clip. Nothing is re-encoded until you press **Render timeline**.")
    strip = _filmstrip(clip["path"], float(info.get("duration") or 1.0))
    if strip:
        st.image(str(strip), caption="Original clip (frame strip)", width="stretch")
    palette = ["#6d6bff", "#8b5cf6", "#06b6d4", "#10b981", "#f59e0b", "#ef4444", "#ec4899", "#14b8a6"]
    blocks = "".join(
        f"<div style='flex:{_seg_out_len(s):.3f};background:{palette[n % len(palette)]};color:#fff;padding:8px 6px;border-radius:8px;"
        f"font:600 12px sans-serif;overflow:hidden;white-space:nowrap;min-width:34px;text-align:center'>"
        f"{n + 1} · {_seg_out_len(s):.1f}s{' · ' + str(s['speed']) + '×' if abs(float(s['speed']) - 1) > 0.01 else ''}</div>"
        for n, s in enumerate(segs))
    st.markdown(f"<div style='display:flex;gap:4px;margin:6px 0 10px'>{blocks}</div>", unsafe_allow_html=True)
    st.caption(f"{len(segs)} segment(s) · output length **{total:.1f}s**")
    # toolbar
    c1, c2, c3, c4 = st.columns(4)
    if c1.button("↶ Undo", key=f"tl_undo_{i}", disabled=not ent["undo"], width="stretch"):
        ent["redo"].append(json.loads(json.dumps(ent["segs"])))
        ent["segs"] = ent["undo"].pop()
        st.rerun()
    if c2.button("↷ Redo", key=f"tl_redo_{i}", disabled=not ent["redo"], width="stretch"):
        ent["undo"].append(json.loads(json.dumps(ent["segs"])))
        ent["segs"] = ent["redo"].pop()
        st.rerun()
    if c3.button("↺ Reset", key=f"tl_reset_{i}", width="stretch"):
        _tl_push(ent)
        ent["segs"] = [{"id": uuid.uuid4().hex[:6], "path": clip["path"], "start": 0.0, "end": round(float(info.get("duration") or 1.0), 2),
                        "speed": 1.0, "trans": "None (hard cut)", "tdur": 0.5, "label": "Main"}]
        st.rerun()
    # split at playhead
    ph = st.slider("Playhead (output time, s)", 0.0, float(max(0.2, total)), float(min(total, ss.get(f"tl_ph_{i}", 0.0))), 0.1, key=f"tl_ph_{i}")
    acc, hit = 0.0, None
    for n, s in enumerate(segs):
        ln = _seg_out_len(s)
        if ph < acc + ln or n == len(segs) - 1:
            hit = (n, (min(ph, acc + ln) - acc) * float(s["speed"]) + float(s["start"]))
            break
        acc += ln
    pc1, pc2 = st.columns([1, 2])
    if hit:
        fp = _frame_at(segs[hit[0]]["path"], hit[1])
        if fp:
            pc2.image(str(fp), caption=f"Segment {hit[0] + 1} at {hit[1]:.1f}s")
        s0 = segs[hit[0]]
        can_split = float(s0["start"]) + 0.3 < hit[1] < float(s0["end"]) - 0.3
        if pc1.button("✂️ Split at playhead", key=f"tl_split_{i}", disabled=not can_split, width="stretch",
                      help="Needs the playhead at least 0.3s inside a segment."):
            _tl_push(ent)
            a, b = dict(s0), dict(s0)
            a["end"], b["start"], b["id"] = round(hit[1], 2), round(hit[1], 2), uuid.uuid4().hex[:6]
            b["trans"] = "None (hard cut)"
            segs[hit[0]:hit[0] + 1] = [a, b]
            st.rerun()
    st.markdown("**Segments**")
    for n, s in enumerate(list(segs)):
        sid = s["id"]
        with st.expander(f"Segment {n + 1} · {s.get('label', 'Clip')} · {float(s['start']):.1f}s → {float(s['end']):.1f}s · {_seg_out_len(s):.1f}s out",
                         expanded=len(segs) <= 3):
            try:
                src_dur = float(probe_video(s["path"]).get("duration") or 0.0)
            except Exception:
                src_dur = float(s["end"])
            a1, a2, a3 = st.columns(3)
            ns = a1.number_input("Start (s)", 0.0, max(0.0, src_dur - 0.3), float(s["start"]), 0.1, key=f"tl_s_{sid}")
            ne = a2.number_input("End (s)", 0.3, max(0.4, src_dur), float(min(s["end"], src_dur)), 0.1, key=f"tl_e_{sid}")
            nsp = a3.select_slider("Speed", [0.25, 0.5, 0.75, 1.0, 1.25, 1.5, 2.0, 3.0, 4.0], value=min([0.25, 0.5, 0.75, 1.0, 1.25, 1.5, 2.0, 3.0, 4.0], key=lambda v: abs(v - float(s["speed"]))), key=f"tl_sp_{sid}")
            if n > 0:
                b1, b2 = st.columns(2)
                names = list(TL_TRANSITIONS)
                ntr = b1.selectbox("Transition from previous", names, index=names.index(s.get("trans", names[0])) if s.get("trans") in names else 0, key=f"tl_tr_{sid}")
                ntd = b2.slider("Transition length (s)", 0.1, 1.5, float(s.get("tdur", 0.5)), 0.1, key=f"tl_td_{sid}", disabled=(ntr == names[0]))
            else:
                ntr, ntd = s.get("trans", "None (hard cut)"), s.get("tdur", 0.5)
            if (round(ns, 2), round(ne, 2), nsp, ntr, round(ntd, 2)) != (round(float(s["start"]), 2), round(float(s["end"]), 2), float(s["speed"]), s.get("trans"), round(float(s.get("tdur", .5)), 2)):
                if ne - ns >= 0.3:
                    _tl_push(ent)
                    s.update(start=round(ns, 2), end=round(ne, 2), speed=float(nsp), trans=ntr, tdur=float(ntd))
                    st.rerun()
                else:
                    st.warning("End must be at least 0.3s after start.")
            k1, k2, k3, k4, k5 = st.columns(5)
            if k1.button("⬆ Up", key=f"tl_up_{sid}", disabled=n == 0, width="stretch"):
                _tl_push(ent); segs[n - 1], segs[n] = segs[n], segs[n - 1]; st.rerun()
            if k2.button("⬇ Down", key=f"tl_dn_{sid}", disabled=n == len(segs) - 1, width="stretch"):
                _tl_push(ent); segs[n + 1], segs[n] = segs[n], segs[n + 1]; st.rerun()
            if k3.button("⧉ Copy", key=f"tl_dup_{sid}", width="stretch"):
                _tl_push(ent); d = dict(s); d["id"] = uuid.uuid4().hex[:6]; segs.insert(n + 1, d); st.rerun()
            if k4.button("🗑 Delete", key=f"tl_del_{sid}", disabled=len(segs) <= 1, width="stretch"):
                _tl_push(ent); segs.pop(n); st.rerun()
            with k5.popover("🔁 Replace") if hasattr(st, "popover") else st.expander("🔁 Replace"):
                others = [(j, c) for j, c in enumerate(ss.get("clips") or []) if j != i and c.get("path") and Path(c["path"]).exists()]
                if others:
                    pick = st.selectbox("Use another clip", [j for j, _ in others], format_func=lambda j, _o=dict(others): f"Clip {j + 1}: {_o[j].get('name', '')}", key=f"tl_rp_{sid}")
                    if st.button("Use this footage", key=f"tl_rpgo_{sid}"):
                        nd = float(probe_video(ss["clips"][pick]["path"]).get("duration") or 1.0)
                        _tl_push(ent)
                        s.update(path=ss["clips"][pick]["path"], start=0.0, end=round(min(nd, max(0.5, _seg_out_len(s) * float(s["speed"]))), 2),
                                 label=f"Clip {pick + 1}")
                        st.rerun()
                up = st.file_uploader("…or upload new footage", type=["mp4", "mov", "m4v", "webm", "mkv"], key=f"tl_up_file_{sid}")
                if up is not None and st.button("Use uploaded video", key=f"tl_upgo_{sid}"):
                    if getattr(up, "size", 0) > MAX_UPLOAD_MB * 1048576:
                        st.error(f"Over the {MAX_UPLOAD_MB} MB limit.")
                    else:
                        p = save_upload(up)
                        nd = float(probe_video(str(p)).get("duration") or 1.0)
                        _tl_push(ent)
                        s.update(path=str(p), start=0.0, end=round(min(nd, max(0.5, _seg_out_len(s) * float(s["speed"]))), 2), label=up.name[:24])
                        st.rerun()
    r1, r2 = st.columns([2, 1])
    if r1.button("🎬 Render timeline", type="primary", key=f"tl_render_{i}", width="stretch"):
        with st.spinner("Rendering the timeline..."):
            try:
                new, msg = tl_render(clip, segs)
            except Exception as exc:
                new, msg = clip, f"Render failed: {exc}"
        if new is not clip:
            ent["hist"].append({"path": clip["path"], "segs": json.loads(json.dumps(segs)), "rec": {k: clip.get(k) for k in ("path", "end", "srt_path")}})
            ent["hist"], ent["rhist"] = ent["hist"][-6:], []
            ent["sig"] = new["path"]
            ent["segs"] = [{"id": uuid.uuid4().hex[:6], "path": new["path"], "start": 0.0, "end": round(float(probe_video(new["path"]).get("duration") or 1.0), 2),
                            "speed": 1.0, "trans": "None (hard cut)", "tdur": 0.5, "label": "Main"}]
            ent["undo"], ent["redo"] = [], []
            ss["timeline_state"][_tl_key(new)] = ent
            _commit_clip(i, new, "timeline_edit")
            ss["_studio_msg"] = msg
            st.rerun()
        else:
            st.error(msg)
    if ent["hist"] and r2.button("↩ Undo last render", key=f"tl_undo_render_{i}", width="stretch"):
        prev = ent["hist"].pop()
        if Path(prev["path"]).exists():
            ent["rhist"].append({"path": clip["path"], "rec": {k: clip.get(k) for k in ("path", "end", "srt_path")}})
            new = dict(clip)
            new.update({k: v for k, v in prev["rec"].items() if v is not None})
            new["path"] = prev["path"]
            ent["sig"] = prev["path"]
            ent["segs"] = prev["segs"]
            _commit_clip(i, new, "timeline_undo")
            st.rerun()
        else:
            st.error("The earlier version was removed from disk.")
    if ent["rhist"] and st.button("↪ Redo render", key=f"tl_redo_render_{i}"):
        nxt = ent["rhist"].pop()
        if Path(nxt["path"]).exists():
            ent["hist"].append({"path": clip["path"], "segs": ent["segs"], "rec": {k: clip.get(k) for k in ("path", "end", "srt_path")}})
            new = dict(clip)
            new.update({k: v for k, v in nxt["rec"].items() if v is not None})
            new["path"] = nxt["path"]
            ent["sig"] = nxt["path"]
            _commit_clip(i, new, "timeline_redo")
            st.rerun()


# ----------------------------- QC tab -----------------------------
QC_LABELS = {"black": "⬛ Black screens", "frozen": "🧊 Frozen frames", "deadair": "🔇 Dead air", "flash_cut": "⚡ Flash cuts",
             "repeat": "🔁 Repeated sections", "audio_low": "🔈 Audio level", "audio_loud": "🔊 Audio level", "audio_clip": "📢 Clipping",
             "audio_noise": "🌫 Background noise", "caption_sync": "💬 Caption sync", "hard_start": "✂️ Awkward start", "hard_end": "✂️ Awkward end",
             "audio_jump": "✂️ Awkward cut", "no_audio": "🔕 No audio"}


def _tab_qc(i: int, clip: dict) -> None:
    ss = st.session_state
    cache = ss.setdefault("_qc_cache", {})
    st.caption("Scans the real picture and sound of this clip (black, frozen, silent, repeated, clipped, noisy, mis-timed captions) and fixes what it finds in one click.")
    if st.button("🔍 Scan this clip", type="primary", key=f"qc_scan_{i}"):
        with st.spinner("Scanning picture and sound..."):
            try:
                cache[i] = qc_analyze(clip)
            except Exception as exc:
                st.error(f"Scan failed: {exc}")
    rep = cache.get(i)
    if rep and rep.get("path") != clip.get("path"):
        rep = None
    if not rep:
        return
    issues = rep["issues"]
    if not issues:
        st.success("No problems found. This clip is clean.")
        return
    st.markdown(f"**{len(issues)} finding(s)** in a {rep['duration']:.1f}s clip")
    for it in issues:
        icon = {"high": "🔴", "warn": "🟠", "info": "🔵"}.get(it["sev"], "🟠")
        st.write(f"{icon} {QC_LABELS.get(it['kind'], it['kind'])} — {it['msg']}")
    fixable = [it for it in issues if it["fix"] != "none"]
    if fixable and st.button("✨ Fix everything automatically", type="primary", key=f"qc_all_{i}", width="stretch"):
        with st.spinner("Fixing..."):
            try:
                new, msgs = qc_fix_all(clip, rep)
            except Exception as exc:
                new, msgs = clip, [f"Fix failed: {exc}"]
        if new is not clip:
            _commit_clip(i, new, "qc_fix_all")
            ss["_studio_msg"] = " ".join(msgs)
            st.rerun()
        else:
            st.error(" ".join(msgs))
    kinds = {it["fix"] for it in fixable}
    cols = st.columns(4)
    if "cut" in kinds and cols[0].button("✂️ Cut bad sections", key=f"qc_cut_{i}", width="stretch"):
        new, m = qc_cut_ranges(clip, [(it["start"], it["end"]) for it in issues if it["fix"] == "cut"], "AI clean-up cuts")
        if new is not clip:
            _commit_clip(i, new, "qc_cut"); ss["_studio_msg"] = m; st.rerun()
        st.error(m)
    if "audio" in kinds and cols[1].button("🎚 Repair audio", key=f"qc_aud_{i}", width="stretch"):
        new, m = qc_fix_audio(clip, {it["kind"] for it in issues if it["fix"] == "audio"})
        if new is not clip:
            _commit_clip(i, new, "qc_audio"); ss["_studio_msg"] = m; st.rerun()
        st.error(m)
    lag = next((it.get("lag") for it in issues if it["kind"] == "caption_sync"), None)
    if lag is not None and cols[2].button("💬 Re-time captions", key=f"qc_cap_{i}", width="stretch"):
        new, m = qc_fix_captions(clip, lag)
        if new is not clip:
            _commit_clip(i, new, "qc_captions"); ss["_studio_msg"] = m; st.rerun()
        st.error(m)
    if "fade" in kinds and cols[3].button("🎧 Smooth edges", key=f"qc_fade_{i}", width="stretch"):
        new, m = qc_fix_fades(clip)
        if new is not clip:
            _commit_clip(i, new, "qc_fade"); ss["_studio_msg"] = m; st.rerun()
        st.error(m)
    if clip.get("pro_orig_path") and st.button("↩ Revert to the original clip", key=f"qc_rev_{i}"):
        new, m = pro_revert_clip(clip)
        _commit_clip(i, new, "qc_revert"); ss["_studio_msg"] = m; st.rerun()


# ----------------------------- finishing tab -----------------------------
VOICE_NR = {"Off": None, "Light": "afftdn=nr=8:nf=-30", "Medium": "afftdn=nr=14:nf=-28:tn=1", "Strong": "afftdn=nr=22:nf=-25:tn=1,agate=threshold=0.015:ratio=2.5:attack=10:release=200"}


def finish_audio_chain(nr: str, voice_eq: bool, compress: bool, lufs: float) -> str:
    c = ["highpass=f=70"]
    if VOICE_NR.get(nr):
        c.append(VOICE_NR[nr])
    if voice_eq:
        c += ["equalizer=f=200:t=q:w=1:g=-2", "equalizer=f=3200:t=q:w=1.2:g=2.5", "equalizer=f=9000:t=q:w=1:g=-1.5"]
    if compress:
        c.append("acompressor=threshold=0.1:ratio=3:attack=8:release=140:makeup=2")
    c += [f"loudnorm=I={lufs:g}:TP=-1.5:LRA=11", "alimiter=limit=0.95"]
    return ",".join(c)


def _tab_finish(i: int, clip: dict) -> None:
    ss = st.session_state
    info = probe_video(clip["path"])
    dur = float(info.get("duration") or 1.0)
    st.markdown("**🎙 Voice & mix finishing**")
    if not info.get("has_audio", True):
        st.info("This clip has no audio to finish.")
    else:
        a, b = st.columns(2)
        nr = a.select_slider("Noise reduction", list(VOICE_NR), value="Medium", key=f"fn_nr_{i}")
        lufs = b.select_slider("Loudness target (LUFS)", [-16.0, -14.0, -12.0], value=-14.0, key=f"fn_lufs_{i}")
        c, d = st.columns(2)
        eq = c.checkbox("Voice clarity EQ (less mud, more presence)", True, key=f"fn_eq_{i}")
        comp = d.checkbox("Even out loud and quiet words (compressor)", True, key=f"fn_cp_{i}")
        chain = finish_audio_chain(nr, eq, comp, lufs)
        at = st.slider("Preview from (s)", 0.0, max(0.5, dur - 1.0), 0.0, 0.5, key=f"fn_at_{i}")
        if st.button("▶ Hear before / after (6 s)", key=f"fn_prev_{i}"):
            o1, o2 = _ws() / f"afprev_{uuid.uuid4().hex[:8]}_a.mp3", _ws() / f"afprev_{uuid.uuid4().hex[:8]}_b.mp3"
            r1 = run_cmd(["ffmpeg", "-y", "-ss", f"{at:.2f}", "-t", "6", "-i", clip["path"], "-vn", "-b:a", "96k", str(o1)], timeout=60)
            r2 = run_cmd(["ffmpeg", "-y", "-ss", f"{at:.2f}", "-t", "6", "-i", clip["path"], "-vn", "-af", chain, "-b:a", "96k", str(o2)], timeout=60)
            if r1.returncode == 0 and r2.returncode == 0:
                st.caption("Original"); st.audio(str(o1))
                st.caption("Finished"); st.audio(str(o2))
            else:
                st.error((r2.stderr or r1.stderr)[-400:])
        if st.button("Apply audio finishing", key=f"fn_apply_{i}", type="primary"):
            out = _new_out(clip["path"], "fin")
            ensure_space(300)
            res = run_cmd(["ffmpeg", "-y", "-i", clip["path"], "-map", "0:v", "-map", "0:a", "-c:v", "copy", "-af", chain, "-c:a", "aac", "-b:a", "192k",
                           "-movflags", "+faststart", str(out)], timeout=900)
            if res.returncode == 0 and out.exists() and out.stat().st_size:
                _commit_clip(i, _pro_finish_record(clip, out, dur, "audio finishing"), "finish_audio")
                ss["_studio_msg"] = f"Audio finished ({nr.lower()} noise reduction, {lufs:g} LUFS)."
                st.rerun()
            out.unlink(missing_ok=True)
            st.error(res.stderr[-500:])
        st.caption("Music ducking, voice-over mixing and music volume are in **My Clips → Edit & Export → Stage 7**; run finishing after that.")
    st.divider()
    st.markdown("**🎨 Colour grade with live preview**")
    names = [k for k in PRO_LOOKS]
    look = st.selectbox("Look", names, index=names.index("Cinematic") if "Cinematic" in names else 0, key=f"fg_look_{i}")
    e1, e2, e3 = st.columns(3)
    sat = e1.slider("Saturation", 0.5, 1.8, 1.0, 0.05, key=f"fg_sat_{i}")
    con = e2.slider("Contrast", 0.7, 1.5, 1.0, 0.02, key=f"fg_con_{i}")
    tmp = e3.slider("Warmth", -1.0, 1.0, 0.0, 0.1, key=f"fg_tmp_{i}")
    pt = st.slider("Preview frame (s)", 0.0, max(0.5, dur - 0.3), min(1.0, dur / 2), 0.1, key=f"fg_at_{i}")
    opts = {"look": look, "saturation": sat, "contrast": con, "temperature": tmp}
    p1, p2 = st.columns(2)
    before, after = pro_preview_frame(clip, {}, pt), pro_preview_frame(clip, opts, pt)
    if before:
        p1.image(str(before), caption="Before")
    if after:
        p2.image(str(after), caption="After")
    if st.button("Apply colour grade", key=f"fg_apply_{i}"):
        new, msg = pro_edit_clip(clip, opts)
        if new is not clip:
            _commit_clip(i, new, "finish_grade"); ss["_studio_msg"] = msg; st.rerun()
        st.error(msg)
    st.caption("Hook banners, branding, logo and animated captions: **My Clips → Edit & Export** (Caption editor) and **Brand & Look**.")


# ----------------------------- reframe lab -----------------------------
def _kf_value(kf, t: float) -> float:
    if not kf:
        return 0.5
    if t <= kf[0][0]:
        return kf[0][1]
    for (t0, v0), (t1, v1) in zip(kf[:-1], kf[1:]):
        if t < t1:
            u = (t - t0) / max(0.05, t1 - t0)
            return v0 + (v1 - v0) * u * u * (3 - 2 * u)
    return kf[-1][1]


def _bind(widget_key: str, canon: str, default):
    st.session_state[widget_key] = st.session_state.get(canon, default)


def _tab_reframe() -> None:
    ss = st.session_state
    st.caption(reframe_engine_status())
    slots = [s for s in (ss.get("source_videos") or []) if s.get("path") and Path(s["path"]).exists()]
    if not slots:
        st.info("Load a source video first (Auto-Clip or Manual Clip page) to preview how it will be framed.")
        return
    modes = {"Auto Zoom": AUTO_ZOOM, "Smart Crop (AI)": SMART_CROP, "Fit (letterbox, no crop)": "Letterbox Fit", "Blurred Background": AMBIENT_FIT,
             "Manual Crop": MANUAL_CROP, "Full-frame fill (centre)": FILL_FIT, "Classic Smart Fill (single focus)": SMART_FIT,
             "Full Screen (nothing cut)": FULL_SCREEN}
    cur = ss.get("vertical_fit_mode", SMART_CROP)
    cur_label = next((k for k, v in modes.items() if v == cur), "Smart Crop (AI)")
    render_category_picker("rf")
    ss["rf_mode_w"] = cur_label

    def _push_mode():
        ss["vertical_fit_mode"] = modes[ss["rf_mode_w"]]

    st.radio("Framing mode (used for every clip you render)", list(modes), horizontal=True, key="rf_mode_w",
             on_change=_push_mode)
    mode = cur
    if mode in (SMART_CROP, AUTO_ZOOM):
        a, b, c = st.columns(3)
        _bind("rf_smooth_w", "reframe_smoothness", "Balanced"); _bind("rf_subj_w", "reframe_subject", REFRAME_SUBJECTS[0])
        _bind("rf_margin_w", "reframe_safe_margin", 8)
        a.selectbox("Camera smoothness", list(REFRAME_SMOOTHNESS), key="rf_smooth_w", on_change=_push_setting, args=("rf_smooth_w", "reframe_smoothness"))
        b.selectbox("Follow", REFRAME_SUBJECTS, key="rf_subj_w", on_change=_push_setting, args=("rf_subj_w", "reframe_subject"))
        c.slider("Safe margin around faces / action (%)", 0, 25, key="rf_margin_w", on_change=_push_setting, args=("rf_margin_w", "reframe_safe_margin"))
        _bind("rf_fb_w", "reframe_auto_fallback", True); _bind("rf_zoom_w", "reframe_zoom", 1.0)
        st.checkbox("Auto-switch to Blurred Background if cropping would cut off faces or key action", key="rf_fb_w", on_change=_push_setting, args=("rf_fb_w", "reframe_auto_fallback"))
        st.slider("Tighten framing (extra zoom)", 1.0, 2.0, step=0.05, key="rf_zoom_w", on_change=_push_setting, args=("rf_zoom_w", "reframe_zoom"))
    elif mode == MANUAL_CROP:
        a, b, c = st.columns(3)
        _bind("rf_mx_w", "manual_crop_x", 50); _bind("rf_my_w", "manual_crop_y", 40); _bind("rf_mz_w", "manual_crop_zoom", 1.0)
        a.slider("Position left ↔ right (%)", 0, 100, key="rf_mx_w", on_change=_push_setting, args=("rf_mx_w", "manual_crop_x"))
        b.slider("Position top ↔ bottom (%)", 0, 100, key="rf_my_w", on_change=_push_setting, args=("rf_my_w", "manual_crop_y"))
        c.slider("Zoom", 1.0, 4.0, step=0.05, key="rf_mz_w", on_change=_push_setting, args=("rf_mz_w", "manual_crop_zoom"))
        _bind("rf_pan_w", "manual_pan_on", False); _bind("rf_mx2_w", "manual_crop_x2", 50)
        st.checkbox("Slow pan over the clip (ends at the position below)", key="rf_pan_w", on_change=_push_setting, args=("rf_pan_w", "manual_pan_on"))
        if ss["manual_pan_on"]:
            st.slider("Pan ends at (%)", 0, 100, key="rf_mx2_w", on_change=_push_setting, args=("rf_mx2_w", "manual_crop_x2"))
    # live preview
    sidx = 0
    if len(slots) > 1:
        sidx = st.selectbox("Preview source", list(range(len(slots))), format_func=lambda j: slots[j].get("name", f"Video {j + 1}"), key="rf_src")
    src = slots[sidx]["path"]
    sdur = float((slots[sidx].get("info") or {}).get("duration") or probe_video(src).get("duration") or 10.0)
    at = st.slider("Preview time (s)", 0.0, max(0.5, sdur - 0.5), min(sdur / 3, max(0.0, sdur - 0.5)), 0.5, key="rf_at")
    win = st.slider("Scene window the camera path is computed over (s)", 3, 30, 8, key="rf_win")
    s0, e0 = max(0.0, at - win / 2), min(sdur, at + win / 2)
    sinfo = slots[sidx].get("info") or probe_video(src)
    cw, ch = int(sinfo.get("width") or 1920), int(sinfo.get("height") or 1080)
    out_w, out_h = 1080, 1920
    if st.button("🔄 Refresh 9:16 preview", key="rf_go", type="primary") or ss.get("_rf_auto"):
        ss["_rf_auto"] = True
        with st.spinner("Analysing the scene and framing it..."):
            try:
                stage, rinfo = build_clean_frame_stage("0:v", "o", out_w, out_h, "9:16 Vertical", mode, src, s0, e0, cw, ch)
                plan = rinfo.get("plan") or {}
                jpg = _ws() / f"rfprev_{next(tempfile._get_candidate_names())}.jpg"
                res = run_cmd(["ffmpeg", "-y", "-ss", f"{s0:.2f}", "-i", src, "-filter_complex", stage + ";[o]scale=360:-2[pv]", "-map", "[pv]",
                               "-ss", f"{at - s0:.2f}", "-frames:v", "1", "-q:v", "3", str(jpg)], timeout=180)
                left = _frame_at(src, at, 640)
                c1, c2 = st.columns([3, 1.4])
                if left:
                    c1.image(str(left), caption="Source frame")
                if res.returncode == 0 and jpg.exists():
                    c2.image(str(jpg), caption=f"9:16 result at {at:.1f}s")
                else:
                    st.error(res.stderr[-400:])
                if plan.get("note"):
                    (st.warning if rinfo.get("fit") == AMBIENT_FIT and mode == SMART_CROP else st.info)(plan["note"])
                if plan.get("kf") and len(plan["kf"]) > 1:
                    import pandas as pd
                    ts_ = [round(x * 0.5, 1) for x in range(int((e0 - s0) * 2) + 1)]
                    st.caption("Camera position over the scene (0 = far left, 1 = far right). Smooth by design: no jitter, no sudden jumps.")
                    st.line_chart(pd.DataFrame({"camera x": [_kf_value(plan["kf"], t) for t in ts_]}, index=ts_))
                if plan.get("coverage") is not None and (plan.get("faces") or plan.get("people")):
                    st.caption(f"Faces/people stayed fully inside the safe window in {plan['coverage'] * 100:.0f}% of the scanned moments.")
            except Exception as exc:
                st.error(f"Preview failed: {exc}")
    st.caption("This setting is saved with your project and applies to every clip you render next (Auto-Clip, Manual Clip, Quick Mode).")


# ----------------------------- export tab -----------------------------
def export_clip_preset(clip: dict, preset_name: str, out_path: Path, loud: bool, trim_to_limit: bool, safe_mode: bool = False) -> tuple[bool, str]:
    p = PLATFORM_PRESETS[preset_name]
    src = clip["path"]
    info = probe_video(src)
    W, H = p["w"], p["h"]
    vf = (f"scale={W}:{H}:force_original_aspect_ratio=decrease:flags=lanczos,pad={W}:{H}:(ow-iw)/2:(oh-ih)/2:black,setsar=1,fps={p['fps']},format=yuv420p")
    cmd = ["ffmpeg", "-y", "-i", src, "-vf", vf, "-c:v", "libx264", "-profile:v", "high",
           "-preset", "ultrafast" if safe_mode else "veryfast", "-crf", str(p["crf"]),
           "-maxrate", p["maxrate"], "-bufsize", f"{int(p['maxrate'][:-1]) * 2}M", "-g", str(p["fps"] * 2), "-bf", "2"]
    if info.get("has_audio", True):
        cmd += ["-c:a", "aac", "-b:a", p["abr"], "-ar", str(p["ar"]), "-ac", "2"]
        if loud and not safe_mode:
            cmd += ["-af", f"loudnorm=I={p['lufs']}:TP=-1.5:LRA=11"]
    else:
        cmd += ["-an"]
    if trim_to_limit and float(info.get("duration") or 0) > p["max_s"]:
        cmd += ["-t", str(p["max_s"])]
    cmd += ["-movflags", "+faststart", str(out_path)]
    res = run_cmd(cmd, timeout=1800)
    ok = res.returncode == 0 and out_path.exists() and out_path.stat().st_size > 0
    if not ok:
        out_path.unlink(missing_ok=True)
    return ok, ("" if ok else (res.stderr or "")[-400:])


def build_zip_file(items: list[tuple[str, str]], zip_path: Path, manifest: str = "") -> Path:
    """Streams files into a ZIP on disk (videos are already compressed, so they are stored, not re-compressed)."""
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_STORED, allowZip64=True) as zf:
        for arc, p in items:
            if p and Path(p).exists():
                zf.write(p, arc)
        if manifest:
            zf.writestr("README.txt", manifest)
    return zip_path


def _tab_export() -> None:
    ss = st.session_state
    clips = [(i, c) for i, c in enumerate(ss.get("clips") or []) if c.get("path") and Path(c["path"]).exists()]
    if not clips:
        st.info("Render or import clips first.")
        return
    c1, c2 = st.columns(2)
    _names = {i: str(c.get("name", "")) for i, c in clips}
    sel = c1.multiselect("Clips", [i for i, _ in clips], default=[i for i, _ in clips], format_func=lambda i: f"Clip {i + 1}: {_names.get(i, '')}", key="ex_clips")
    plats = c2.multiselect("Platforms", list(PLATFORM_PRESETS), default=["TikTok", "Instagram Reels", "YouTube Shorts"], key="ex_plats")
    for p in plats:
        st.caption(f"**{p}** — {PLATFORM_PRESETS[p]['note']}")
    o1, o2 = st.columns(2)
    loud = o1.checkbox("Normalise loudness to −14 LUFS", True, key="ex_loud")
    trim = o2.checkbox("Trim anything longer than the platform limit", False, key="ex_trim")
    for i in sel:
        try:
            d = float(probe_video(ss["clips"][i]["path"]).get("duration") or 0)
        except Exception:
            continue
        for p in plats:
            if d > PLATFORM_PRESETS[p]["max_s"] and not trim:
                st.warning(f"Clip {i + 1} is {d:.0f}s, longer than {p}'s {PLATFORM_PRESETS[p]['max_s']}s limit. Tick the trim option or shorten it.")
    if st.button(f"📦 Render {len(sel) * len(plats)} file(s)", type="primary", key="ex_go", disabled=not (sel and plats), width="stretch"):
        results, fails = [], []
        bar = st.progress(0.0, text="Starting...")
        total, n = len(sel) * len(plats), 0
        proj = safe_name(str(ss.get("project_name") or "clips"))
        for i in sel:
            for p in plats:
                n += 1
                bar.progress((n - 1) / total, text=f"{n}/{total} · Clip {i + 1} → {p}")
                out = _ws() / f"export_{proj}_clip{i + 1}_{safe_name(p)}.mp4"
                try:
                    ensure_space(300)
                    ok, err = export_clip_preset(ss["clips"][i], p, out, loud, trim)
                    if not ok:        # error recovery: one retry with the lightest settings
                        ok, err = export_clip_preset(ss["clips"][i], p, out, False, trim, safe_mode=True)
                except Exception as exc:
                    ok, err = False, str(exc)
                (results if ok else fails).append({"clip": i, "platform": p, "path": str(out), "err": err} if ok else {"clip": i, "platform": p, "err": err})
        bar.progress(1.0, text="Done")
        ss["export_results"] = results
        ss["export_fails"] = fails
        if results:
            items = [(Path(r["path"]).name, r["path"]) for r in results]
            for r in results:
                sp = ss["clips"][r["clip"]].get("srt_path")
                if sp and Path(sp).exists():
                    items.append((f"clip{r['clip'] + 1}.srt", sp))
            man = "ClipStream Studio export\n" + "\n".join(f"- {Path(r['path']).name}: Clip {r['clip'] + 1} for {r['platform']}" for r in results)
            ss["export_zip"] = str(build_zip_file(items, _ws() / f"export_{proj}.zip", man))
        save_workspace_state(checkpoint_label="export_done")
        purge_scratch(300)
    for r in ss.get("export_results") or []:
        if Path(r["path"]).exists():
            cc1, cc2 = st.columns([3, 1])
            cc1.write(f"✅ Clip {r['clip'] + 1} · {r['platform']} · {Path(r['path']).stat().st_size / 1048576:.1f} MB")
            with cc2:
                _safe_download_button("Download", r["path"], Path(r["path"]).name, "video/mp4", f"ex_dl_{r['clip']}_{r['platform']}")
    for f in ss.get("export_fails") or []:
        st.error(f"Clip {f['clip'] + 1} → {f['platform']} failed: {str(f.get('err'))[:200]}")
    z = ss.get("export_zip")
    if z and Path(z).exists() and ss.get("export_results"):
        _safe_download_button("⬇ Download everything as ZIP", z, Path(z).name, "application/zip", "ex_zip_dl", type="primary")


# ----------------------------- page -----------------------------
def render_studio_tools() -> None:
    ss = st.session_state
    st.subheader("🧰 Studio Tools")
    if ss.get("_studio_msg"):
        st.success(ss.pop("_studio_msg"))
    if not ffmpeg_ready():
        st.error("FFmpeg is not available on this server.")
        return
    clips = ss.get("clips") or []
    if clips:
        if int(ss.get("studio_clip_idx", 0) or 0) >= len(clips):
            ss["studio_clip_idx"] = 0
        st.selectbox("Clip to work on (Timeline, Quality check, Finish)", list(range(len(clips))),
                     format_func=lambda j: f"Clip {j + 1}: {clips[j].get('name', 'Clip')}", key="studio_clip_idx")
    tabs = st.tabs(["📐 9:16 Reframe", "🎞 Timeline", "🔍 Quality check", "✨ Finish", "📦 Export"])
    with tabs[0]:
        try:
            _tab_reframe()
        except Exception as exc:
            st.error(f"Reframe tools hit a problem: {exc}")
    clip_tabs = (tabs[1], tabs[2], tabs[3])
    if not clips:
        for t in clip_tabs:
            with t:
                st.info("Render or import a clip first.")
    else:
        i = min(max(0, int(ss.get("studio_clip_idx", 0) or 0)), len(clips) - 1)
        clip = clips[i]
        if not (clip.get("path") and Path(clip["path"]).exists()):
            for t in clip_tabs:
                t.warning("This clip's file is missing.")
        else:
            for t, fn in zip(clip_tabs, (_tab_timeline, _tab_qc, _tab_finish)):
                with t:
                    try:
                        fn(i, clip)
                    except Exception as exc:
                        st.error(f"This tool hit a problem: {exc}. Your clip and project are untouched.")
                        if st.button("Restore last autosave", key=f"studio_restore_{fn.__name__}"):
                            if load_state_from_file(workspace_dir(ss.get("workspace_key", "default")) / "workspace_state.json"):
                                st.rerun()
    with tabs[4]:
        try:
            _tab_export()
        except Exception as exc:
            st.error(f"Export hit a problem: {exc}")


# =====================================================================================
# PROMPT-DRIVEN CAMPAIGN MODE: paste any campaign prompt -> parse -> review -> generate -> caption box
# =====================================================================================
CM_KEEP = "(keep my current setting)"
CM_DEFAULTS = {
    "cm_prompt": "", "cm_frame_fit": CM_KEEP, "cm_block_blur": False, "cm_block_letterbox": False,
    "cm_auto_clean": True, "cm_subs_on": False, "cm_min_len": 15.0, "cm_max_len": 60.0,
    "cm_hook_seconds": 2.0, "cm_hook_peak": True, "cm_tags": "", "cm_disclosure": "", "cm_hook_text": "",
    "cm_use_llm": False, "cm_count": 1, "cm_resolution": "720p HD", "cm_found": [], "cm_msgs": [],
    "cm_parsed": False, "cm_results": [],
}
STATE_FIELDS += [k for k in CM_DEFAULTS if k != "cm_msgs"]

_CM_NEG = re.compile(r"\b(no|not|never|without|avoid|ban(?:ned)?|don'?t|do not|zero|strictly no|nothing)\b[^.\n]*$", re.I)
_CM_BLUR = re.compile(r"blur(?:red|ry)?[\s-]*(?:background|bg|backdrop)|ambient[\s-]*blur|fit[\s-]*to[\s-]*frame|fit[\s-]*all", re.I)
_CM_LETTER = re.compile(r"letter[\s-]*box(?:ed|ing)?|pillar[\s-]*box(?:ed|ing)?|black\s+bars?|black\s+borders?", re.I)
_CM_HANDLE = re.compile(r"(?<![\w@.])@[A-Za-z0-9_.]{2,30}")
_CM_URL = re.compile(r"\bhttps?://[^\s)\]>\"'`,]+|\b(?:[a-z0-9-]+\.)+(?:tv|com|gg|net|org|co|ly|me|be|app)/[A-Za-z0-9_./-]+", re.I)
_CM_HASH = re.compile(r"(?<![\w/&#])#[A-Za-z0-9_]{2,40}")
_CM_TAG_LINE = re.compile(r"\btags?\b|\btagging\b|hashtag|payout|qualif|eligib|mandatory|must include|include\b|credit|mention", re.I)


def _cm_negated(low: str, idx: int, window: int = 32) -> bool:
    seg = low[max(0, idx - window):idx]
    seg = seg.split("\n")[-1]
    return bool(_CM_NEG.search(seg))


def _cm_secs(num: str, unit: str) -> float:
    v = float(num)
    return v * 60.0 if unit.lower().startswith("min") else v


def parse_prompt_rules(text: str) -> dict:
    """Pure regex / keyword reader (no network, never raises). Returns what it found; unknown fields stay None / empty."""
    out = {"frame_fit": None, "block_blur": False, "block_letterbox": False, "auto_clean_black_bars": None, "subtitles_on": None,
           "min_len": None, "max_len": None, "hook_seconds": None, "hook_priority": None, "mandatory_tags": [],
           "disclosure_text": "", "found": [], "warnings": []}
    t = str(text or "")
    if not t.strip():
        out["warnings"].append("The prompt is empty.")
        return out
    try:
        low = t.lower()
        # ---------- frame fit ----------
        smart = bool(re.search(r"smart[\s-]*crop|full[\s-]*screen\s*9\s*:\s*16|fill(?:s|ing)?\s+the\s+(?:whole\s+)?(?:frame|screen)|9\s*:\s*16\s+vertical\s+only", low))
        want_blur = want_letter = False
        for m in _CM_BLUR.finditer(low):
            if _cm_negated(low, m.start()):
                out["block_blur"] = True
            else:
                want_blur = True
        for m in _CM_LETTER.finditer(low):
            ctx = low[max(0, m.start() - 30):m.start()]
            cleaning = bool(re.search(r"auto[\s-]*clean|clean|remove|trim|crop(?:\s+out)?|strip|get rid of", ctx))
            if _cm_negated(low, m.start()):
                out["block_letterbox"] = True
            elif not cleaning and not m.group(0).lower().startswith("black"):
                want_letter = True
        if out["block_blur"] or out["block_letterbox"] or smart:
            out["frame_fit"] = SMART_CROP if (out["block_blur"] or out["block_letterbox"]) else AUTO_ZOOM
        elif want_blur:
            out["frame_fit"] = AMBIENT_FIT
        elif want_letter:
            out["frame_fit"] = "Letterbox Fit"
        if out["frame_fit"]:
            out["found"].append("frame fit")
        # ---------- black-bar auto clean ----------
        m = re.search(r"auto[\s-]*clean[^.\n]{0,25}?black[\s-]*bars?[^.\n:]{0,10}[:\-]?\s*(on|off|yes|no|enabled|disabled)\b", low)
        if m:
            out["auto_clean_black_bars"] = m.group(1) in ("on", "yes", "enabled")
        elif re.search(r"(?:remove|clean|trim|crop out|get rid of)[^.\n]{0,20}black[\s-]*(?:bars?|borders?)", low) or out["block_letterbox"]:
            out["auto_clean_black_bars"] = True
        if out["auto_clean_black_bars"] is not None:
            out["found"].append("black-bar cleanup")
        # ---------- subtitles ----------
        sub_term = re.compile(r"subtitles?|on[\s-]*screen\s+captions?|burned[\s-]*in\s+(?:\w+\s+)?captions?|closed\s+captions?|captions?\s+burned", re.I)
        verdicts = []
        for m in sub_term.finditer(low):
            rest = low[m.end():m.end() + 60].split("\n")[0]
            rest = re.split(r"[.;]", rest)[0] if re.search(r"\b(on|off)\b", re.split(r"[.;]", rest)[0]) else rest
            if _cm_negated(low, m.start(), 22) or re.search(r"\b(off|disabled)\b|:\s*no\b", rest[:40]):
                verdicts.append(False)
            else:
                verdicts.append(True)
        if verdicts:
            out["subtitles_on"] = any(verdicts) and not (verdicts[0] is False and not any(verdicts[1:]))
            out["found"].append("subtitles")
        # ---------- length ----------
        unit = r"(seconds?|secs?|s|minutes?|mins?)\b"
        rng = None
        for m in re.finditer(rf"(\d+(?:\.\d+)?)\s*(?:-|–|—|to|and)\s*(\d+(?:\.\d+)?)\s*{unit}", low):
            if re.search(r"\b(first|opening|initial|hook)\b[^.\n]{0,12}$", low[max(0, m.start() - 18):m.start()]):
                continue
            rng = m
            break
        if rng:
            a, b = _cm_secs(rng.group(1), rng.group(3)), _cm_secs(rng.group(2), rng.group(3))
            out["min_len"], out["max_len"] = min(a, b), max(a, b)
        else:
            try:
                cr = parse_campaign_rules(t)
                out["min_len"] = float(cr.get("cr_min_s") or 0) or None
                out["max_len"] = float(cr.get("cr_max_s") or 0) or None
            except Exception:
                pass
        if out["min_len"] or out["max_len"]:
            out["found"].append("clip length")
        # ---------- hook ----------
        m = re.search(r"(?:first|opening|initial)\s+(\d+(?:\.\d+)?)(?:\s*(?:-|–|to)\s*(\d+(?:\.\d+)?))?\s*(?:seconds?|secs?|s)\b", low) \
            or re.search(r"hook[^.\n]{0,40}?(\d+(?:\.\d+)?)(?:\s*(?:-|–|to)\s*(\d+(?:\.\d+)?))?\s*(?:seconds?|secs?)\b", low)
        if m:
            out["hook_seconds"] = float(m.group(2) or m.group(1))
            out["found"].append("hook length")
        if re.search(r"peak moment|start(?:s)?\s+immediately|no slow intros?|biggest moment|hook", low):
            out["hook_priority"] = True
            out["found"].append("hook priority")
        # ---------- mandatory tags (only from lines that talk about tags / captions / payout) ----------
        tags: list[str] = []
        for line in re.split(r"\n+", t):
            if not _CM_TAG_LINE.search(line):
                continue
            for h in _CM_HANDLE.findall(line):
                h = h.rstrip(".")
                if h.lower() not in [x.lower() for x in tags]:
                    tags.append(h)
            for u in _CM_URL.findall(line):
                u = u.rstrip(".,;)")
                if not any(u.lower() == x.lower() or u.lower() in x.lower() for x in tags):
                    tags.append(u)
            for h in _CM_HASH.findall(line):
                if h.lower() not in [x.lower() for x in tags]:
                    tags.append(h)
        out["mandatory_tags"] = tags[:10]
        if tags:
            out["found"].append("mandatory tags")
        # ---------- disclosure ----------
        disc = ""
        for line in re.split(r"\n+", t):
            if not re.search(r"caption|post|disclos|mention|state that|must say|sponsor|paid", line, re.I):
                continue
            m = re.search(r"mention\s+(.+?)\s+and\s+(?:explicitly\s+|clearly\s+)?(?:state|say|note|disclose|make\s+clear|tell)\s+that\s+(?:he|she|they|it|the\s+creator)\s+(.+?)(?:[.;]|$)", line, re.I)
            if m:
                name, rest = m.group(1).strip(" ,"), m.group(2).strip(" ,")
                disc = f"{name} {rest}."
                break
            m = re.search(r"(?:state|say|disclose|note)\s+that\s+(.+?)(?:[.;]|$)", line, re.I)
            if m:
                s = m.group(1).strip(" ,")
                disc = s[0].upper() + s[1:] + "."
                break
            m = re.search(r"disclos\w*\s*[:\-]\s*(.+?)(?:\n|$)", line, re.I)
            if m:
                disc = m.group(1).strip()
                break
            m = re.search(r"mention\s+(.+?)(?:[.;]|$)", line, re.I)
            if m and "@" not in m.group(1):
                disc = f"Featuring {m.group(1).strip(' ,')}."
                break
        out["disclosure_text"] = disc
        if disc:
            out["found"].append("disclosure")
    except Exception as exc:         # the parser must never crash the app
        out["warnings"].append(f"Parser hit a problem and stopped early: {str(exc)[:120]}")
    return out


def llm_parse_rules(text: str) -> dict | None:
    """Optional: ask OpenAI to read the prompt. Returns None on any problem (offline, no key, bad JSON)."""
    try:
        client = get_openai_client()
        if client is None:
            return None
        resp = client.chat.completions.create(
            model="gpt-4o-mini", temperature=0, response_format={"type": "json_object"}, timeout=40,
            messages=[
                {"role": "system", "content": "Extract video-editing campaign rules. Reply with JSON using exactly these keys: "
                 "frame_fit (one of: smart_crop, blurred_background, letterbox, null), block_blur (bool), block_letterbox (bool), "
                 "auto_clean_black_bars (bool or null), subtitles_on (bool or null), min_len (seconds or null), max_len (seconds or null), "
                 "hook_seconds (number or null), mandatory_tags (list of @handles, URLs or #hashtags that MUST appear in the post caption), "
                 "disclosure_text (one short sentence the caption must contain, or empty). Do not invent anything that is not in the text."},
                {"role": "user", "content": str(text)[:6000]}])
        d = json.loads(resp.choices[0].message.content)
        return d if isinstance(d, dict) else None
    except Exception:
        return None


def _cm_num(v, lo: float, hi: float):
    try:
        f = float(v)
        return max(lo, min(hi, f)) if f > 0 else None
    except Exception:
        return None


def merge_llm_into_rules(rules: dict, llm: dict | None) -> dict:
    """LLM only fills what the regex reader did not find. The regex result always wins."""
    if not llm:
        return rules
    r = dict(rules)
    r["found"] = list(rules["found"])
    fit = {"smart_crop": AUTO_ZOOM, "blurred_background": AMBIENT_FIT, "letterbox": "Letterbox Fit"}.get(str(llm.get("frame_fit") or ""))
    if r["frame_fit"] is None and fit:
        r["frame_fit"] = fit
        r["found"].append("frame fit (AI)")
    r["block_blur"] = bool(r["block_blur"] or llm.get("block_blur"))
    r["block_letterbox"] = bool(r["block_letterbox"] or llm.get("block_letterbox"))
    if r["block_blur"] or r["block_letterbox"]:
        r["frame_fit"] = SMART_CROP
    for k in ("auto_clean_black_bars", "subtitles_on"):
        if r[k] is None and isinstance(llm.get(k), bool):
            r[k] = llm[k]
            r["found"].append(k.replace("_", " ") + " (AI)")
    for k in ("min_len", "max_len"):
        if r[k] is None and _cm_num(llm.get(k), 1, 900):
            r[k] = _cm_num(llm.get(k), 1, 900)
    if r["hook_seconds"] is None and _cm_num(llm.get("hook_seconds"), 0.5, 15):
        r["hook_seconds"] = _cm_num(llm.get("hook_seconds"), 0.5, 15)
    if not r["mandatory_tags"] and isinstance(llm.get("mandatory_tags"), list):
        r["mandatory_tags"] = [str(x).strip() for x in llm["mandatory_tags"] if str(x).strip()][:10]
    if not r["disclosure_text"] and isinstance(llm.get("disclosure_text"), str):
        r["disclosure_text"] = llm["disclosure_text"].strip()[:300]
    return r


# ----------------------------- state <-> rules -----------------------------
def _cm_fill_state_from_rules(rules: dict) -> list[str]:
    """Write parsed rules into the cm_* settings. Returns plain-words lines describing what changed."""
    ss = st.session_state
    lines = []
    ss["cm_block_blur"] = bool(rules.get("block_blur"))
    ss["cm_block_letterbox"] = bool(rules.get("block_letterbox"))
    if rules.get("frame_fit"):
        ss["cm_frame_fit"] = rules["frame_fit"]
        lines.append(f"Frame fit → {rules['frame_fit']}" + (" (blurred background and letterbox switched off)" if rules.get("block_blur") or rules.get("block_letterbox") else ""))
    if rules.get("auto_clean_black_bars") is not None:
        ss["cm_auto_clean"] = bool(rules["auto_clean_black_bars"])
        lines.append("Auto-clean black bars → " + ("ON" if ss["cm_auto_clean"] else "OFF"))
    if rules.get("subtitles_on") is not None:
        ss["cm_subs_on"] = bool(rules["subtitles_on"])
        lines.append("Burned-in subtitles → " + ("ON" if ss["cm_subs_on"] else "OFF"))
    if rules.get("min_len"):
        ss["cm_min_len"] = float(rules["min_len"])
    if rules.get("max_len"):
        ss["cm_max_len"] = float(rules["max_len"])
    if rules.get("min_len") or rules.get("max_len"):
        lines.append(f"Clip length → {ss['cm_min_len']:.0f}–{ss['cm_max_len']:.0f} s")
    if rules.get("hook_seconds"):
        ss["cm_hook_seconds"] = float(rules["hook_seconds"])
        lines.append(f"Opening hook → first {ss['cm_hook_seconds']:g} s")
    if rules.get("hook_priority") is not None:
        ss["cm_hook_peak"] = bool(rules["hook_priority"])
    if rules.get("mandatory_tags"):
        ss["cm_tags"] = " ".join(rules["mandatory_tags"])
        lines.append("Mandatory tags → " + ss["cm_tags"])
    if rules.get("disclosure_text"):
        ss["cm_disclosure"] = rules["disclosure_text"]
        lines.append("Disclosure → " + rules["disclosure_text"])
    if ss["cm_min_len"] > ss["cm_max_len"]:
        ss["cm_min_len"], ss["cm_max_len"] = ss["cm_max_len"], ss["cm_min_len"]
    return lines


def cm_effective_fit() -> str:
    """The frame fit that will really be used: never a blurred / letterboxed fit when the rules forbid it."""
    ss = st.session_state
    fit = ss.get("cm_frame_fit")
    if not fit or fit == CM_KEEP or fit not in FIT_MODES:
        fit = ss.get("vertical_fit_mode") or SMART_CROP
    if fit not in FIT_MODES:
        fit = SMART_CROP
    if ss.get("cm_block_blur") and fit in (AMBIENT_FIT, FULL_SCREEN, AUTO_ZOOM, "Fit All (Pure Full Frame)"):
        fit = SMART_CROP
    if ss.get("cm_block_letterbox") and fit in ("Letterbox Fit", "Fit All (Pure Full Frame)", AMBIENT_FIT, FULL_SCREEN, AUTO_ZOOM):
        fit = SMART_CROP
    return fit


def cm_apply_to_app_settings() -> list[str]:
    """Push the reviewed settings into the real app settings (frame fit, bar cleanup, subtitles, length)."""
    ss = st.session_state
    notes = []
    fit = cm_effective_fit()
    ss["vertical_fit_mode"] = fit
    if ss.get("cm_block_blur") or ss.get("cm_block_letterbox"):
        ss["reframe_auto_fallback"] = False          # smart crop must never switch itself to a blurred background
        notes.append("Smart Crop will not fall back to a blurred background.")
    ss["auto_clean_bars"] = bool(ss.get("cm_auto_clean", True))
    ss["opt_subs_on"] = bool(ss.get("cm_subs_on"))
    lo, hi = float(ss.get("cm_min_len") or 0), float(ss.get("cm_max_len") or 0)
    ss["cr_min_s"], ss["cr_max_s"] = lo, hi
    ss["cr_active"] = bool(lo or hi or ss.get("cr_active"))
    try:
        notes += cr_apply_effects()
    except Exception:
        pass
    return notes


def _cm_cb_parse() -> None:
    ss = st.session_state
    text = str(ss.get("cm_w_prompt", ss.get("cm_prompt")) or "")
    ss["cm_prompt"] = text
    ss["cm_msgs"] = []
    if not text.strip():
        ss["cm_msgs"] = [("warning", "Paste a campaign prompt first, then press Parse.")]
        ss["cm_parsed"] = False
        return
    rules = parse_prompt_rules(text)
    used_llm = False
    if ss.get("cm_w_llm", ss.get("cm_use_llm")):
        llm = llm_parse_rules(text)
        if llm is None:
            ss["cm_msgs"].append(("info", "AI double-check was not available (offline or no OPENAI_API_KEY). The built-in reader was used."))
        else:
            rules = merge_llm_into_rules(rules, llm)
            used_llm = True
    for w in rules.get("warnings", []):
        ss["cm_msgs"].append(("warning", w))
    lines = _cm_fill_state_from_rules(rules)
    ss["cm_found"] = list(rules.get("found", []))
    ss["cm_parsed"] = bool(rules.get("found"))
    for k in ("cm_w_fit", "cm_w_clean", "cm_w_subs", "cm_w_min", "cm_w_max", "cm_w_hs", "cm_w_peak", "cm_w_tags", "cm_w_disc"):
        ss.pop(k, None)
    if not rules.get("found"):
        ss["cm_msgs"].append(("warning", "I could not find any rules in that text. Set them by hand below, or add clearer lines such as "
                                         "'Total length: 15-60 seconds' or 'Subtitles: ON'."))
        return
    notes = cm_apply_to_app_settings()
    ss["cm_msgs"].append(("success", ("AI-assisted " if used_llm else "") + "rules read and applied. Review them below, then press Generate."))
    for ln in lines + notes:
        ss["cm_msgs"].append(("caption", ln))
    if not rules.get("mandatory_tags"):
        ss["cm_msgs"].append(("warning", "No mandatory @handle / link / hashtag was found. If the campaign requires one, type it in the Tags box."))
    if not rules.get("disclosure_text"):
        ss["cm_msgs"].append(("info", "No required disclosure sentence was found. Add one below if the campaign needs it."))
    try:
        save_workspace_state(checkpoint_label="campaign_prompt")
    except Exception:
        pass


def _cm_cb_example() -> None:
    st.session_state["cm_prompt"] = CM_EXAMPLE_PROMPT
    st.session_state["cm_w_prompt"] = CM_EXAMPLE_PROMPT


def _cm_cb_clear() -> None:
    ss = st.session_state
    for k, v in CM_DEFAULTS.items():
        if k == "cm_results":
            continue
        ss[k] = list(v) if isinstance(v, list) else v
    for k in [k for k in list(ss) if str(k).startswith("cm_w_")]:
        ss.pop(k, None)
    ss["cm_msgs"] = [("info", "Prompt and parsed rules cleared. Your finished clips are untouched.")]


def _cm_cb_field(canon: str, wkey: str) -> None:
    st.session_state[canon] = st.session_state.get(wkey)


CM_EXAMPLE_PROMPT = (
    "Act as an expert short-form video editor and create a high-retention vertical clip using ONLY the source video I provide. "
    "Follow every single rule below with zero skips:\n\n"
    "1. Source Verification\n"
    "- Use ONLY live blackjack VODs/streams from Drew Deals (YouTube: @drewdeals, Kick: neetclub/videos, or Twitch).\n"
    "- Original edit only — do not copy or re-upload existing clips from other creators.\n\n"
    "2. Framing & ClipStream Studio Settings\n"
    "- Aspect Ratio: Full-screen 9:16 vertical ONLY.\n"
    "- Frame Fit: Use Smart Crop (keep the subject/action centered).\n"
    "- STRICTLY NO letterbox black bars and NO blurred-background / fit-to-frame padding.\n"
    "- Auto-clean black bars: ON.\n\n"
    "3. Structure, Hook & Length\n"
    "- Total Length: Between 15 and 60 seconds.\n"
    "- Opening Hook (First 2 Seconds): Start immediately on the peak moment—a big hand, intense reaction, or funny chat moment. No slow intros.\n"
    "- Subtitles / On-Screen Captions: ON. Generate clean, accurate, easy-to-read burned-in English captions synced to the audio.\n\n"
    "4. Post Metadata & Mandatory Disclosures\n"
    "- Post Caption: Mention Drew Deals and explicitly state that he streams live on Kick, Twitch, and YouTube.\n"
    "- Mandatory Tag: Include @drewdeals (for YouTube) or twitch.tv/neet_club (for Twitch) so the post qualifies for payout."
)


# ----------------------------- generation -----------------------------
def cm_split_tags(text: str) -> list[str]:
    out = []
    for w in re.split(r"[\s,;]+", str(text or "")):
        w = w.strip()
        if w and w.lower() not in [x.lower() for x in out]:
            out.append(w)
    return out


def cm_compose_caption(disclosure: str, tags: list[str], hook_text: str = "") -> str:
    parts = []
    if str(hook_text or "").strip():
        parts.append(str(hook_text).strip())
    if str(disclosure or "").strip():
        parts.append(str(disclosure).strip())
    if tags:
        parts.append(" ".join(tags))
    extra = [h for h in (cr_tag_list() if cr_on() else []) if h.lower() not in [t.lower() for t in tags]]
    if extra:
        parts.append(" ".join(extra))
    return "\n\n".join(parts).strip()


def cm_clamp_lengths(min_len: float, max_len: float, durations: list[float]) -> tuple[float, float, float, list[str]]:
    """Make the length rule fit the real footage. Returns (lo, hi, target, notes). Raises ValueError if the source is too short."""
    notes = []
    dmax = max([float(d) for d in durations if d] or [0.0])
    if dmax < MIN_CLIP_SECONDS:
        raise ValueError(f"The source video is only {dmax:.1f}s long, shorter than the {MIN_CLIP_SECONDS:.0f}s minimum a clip needs.")
    lo, hi = float(min_len or 0.0), float(max_len or 0.0)
    if hi <= 0:
        hi = min(60.0, dmax)
    if lo > hi > 0:
        lo, hi = hi, lo
    if hi > dmax:
        notes.append(f"Your video is only {dmax:.0f}s, so the longest clip was lowered from {hi:.0f}s to {dmax:.0f}s.")
        hi = dmax
    if lo > hi:
        notes.append(f"Minimum length {lo:.0f}s is longer than the video, so it was lowered to {hi:.0f}s.")
        lo = hi
    lo = max(MIN_CLIP_SECONDS, lo)
    hi = max(lo, hi)
    target = min(hi, max(lo, round((lo + hi) / 2.0)))
    return lo, hi, float(target), notes


def cm_anchor_on_peak(moment: dict, hook_s: float, src_dur: float, src_path: str) -> tuple[dict, str]:
    """Slide the clip so its first seconds sit on the loudest stretch (the 'peak moment') of the candidate window."""
    try:
        import numpy as np
        s, e = float(moment["start"]), float(moment["end"])
        length = e - s
        r = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-ss", f"{s:.2f}", "-t", f"{min(length, 180.0):.2f}", "-i", str(src_path),
                            "-vn", "-ac", "1", "-ar", "8000", "-f", "s16le", "-"], capture_output=True, timeout=120)
        if r.returncode != 0 or not r.stdout:
            return moment, "no audio to find a peak in"
        x = np.frombuffer(r.stdout, dtype=np.int16).astype(np.float32) / 32768.0
        db = _frame_db(x, 8000)
        if len(db) < 20:
            return moment, "clip too quiet to find a peak"
        w = max(2, int(hook_s / 0.05))
        c = np.convolve(db, np.ones(w) / w, mode="valid")
        peak_t = float(np.argmax(c)) * 0.05
        if float(c.max()) < -45:
            return moment, "audio too quiet to find a peak"
        new_s = max(0.0, min(s + max(0.0, peak_t - 0.4), src_dur - length - 0.05))
        if new_s <= s + 0.3:
            return moment, "peak already at the start"
        nm = dict(moment)
        nm["start"], nm["end"] = round(new_s, 2), round(new_s + length, 2)
        return nm, f"opening moved to the loudest moment ({new_s - s:+.1f}s)"
    except Exception as exc:
        return moment, f"peak search skipped ({str(exc)[:60]})"


def cm_fit_length(moment: dict, lo: float, hi: float, target: float, src_dur: float) -> dict:
    """Stretch or trim one window so its length obeys the length rule (never past the ends of the source)."""
    s, e = float(moment["start"]), float(moment["end"])
    ln = e - s
    if lo - 0.3 <= ln <= hi + 0.3:
        return moment
    want = min(hi, src_dur) if ln > hi else min(max(target, lo), src_dur)
    if ln > hi:
        e = s + want
    else:
        e = min(src_dur, s + want)
        s = max(0.0, e - want)
    nm = dict(moment)
    nm["start"], nm["end"] = round(s, 2), round(e, 2)
    return nm


def cm_generate() -> tuple[list[dict], list[str], list[str]]:
    """Make the clip(s). Returns (results, warnings, errors). Never raises."""
    ss = st.session_state
    warns: list[str] = []
    errs: list[str] = []
    results: list[dict] = []
    try:
        if not ffmpeg_ready():
            return [], warns, ["FFmpeg is not available on this server, so no video can be made."]
        slots = [s for s in (ss.get("source_videos") or []) if s.get("path") and Path(s["path"]).exists()]
        if not slots:
            return [], warns, ["Load a video first (upload or Drive link above)."]
        if not ss.get("cm_parsed"):
            warns.append("No prompt rules were parsed, so the settings below are used exactly as they are.")
        cm_apply_to_app_settings()
        fit = cm_effective_fit()
        if ss.get("cm_frame_fit") in (AMBIENT_FIT, FULL_SCREEN, "Letterbox Fit", "Fit All (Pure Full Frame)") and fit != ss.get("cm_frame_fit"):
            warns.append("Your rules forbid blurred / letterbox framing, so Smart Crop was used instead.")
        durs = [float((s.get("info") or {}).get("duration") or 0) for s in slots]
        try:
            lo, hi, target, notes = cm_clamp_lengths(ss.get("cm_min_len"), ss.get("cm_max_len"), durs)
        except ValueError as exc:
            return [], warns, [str(exc)]
        warns += notes
        count = max(1, min(3, int(ss.get("cm_count") or 1)))
        tags = cm_split_tags(ss.get("cm_tags"))
        disclosure = str(ss.get("cm_disclosure") or "").strip()
        hook_text = normalize_english_subtitle_text(str(ss.get("cm_hook_text") or ""))[:64]
        hook_s = max(0.5, min(15.0, float(ss.get("cm_hook_seconds") or 2.0)))
        want_subs = bool(ss.get("cm_subs_on"))
        # transcripts for subtitles
        if want_subs:
            need = [s for s in slots if not s.get("transcript") and not s.get("full_srt_cues") and (s.get("info") or {}).get("has_audio", True)]
            if need:
                try:
                    client = get_openai_client()
                except Exception:
                    client = None
                if client is None:
                    warns.append("Subtitles need a transcript: add OPENAI_API_KEY, or upload an .srt on the Auto-Clipper page. "
                                 "The clip is made without subtitles for now.")
                else:
                    ensure_transcripts()
                    slots = [s for s in (ss.get("source_videos") or []) if s.get("path") and Path(s["path"]).exists()]
        keys = ("auto_clip_seconds", "auto_clip_count", "moments_per_clip")
        before = {k: ss.get(k) for k in keys}
        ss["auto_clip_seconds"], ss["auto_clip_count"], ss["moments_per_clip"] = float(target), int(count), 1
        try:
            cands = refresh_auto_candidates("pick_new")
        finally:
            for k, v in before.items():
                ss[k] = v
        if not cands:
            return [], warns, ["No unused footage is left for a clip. Load another video, or use Re-clip fresh on the Auto-Clipper page."]
        if len(cands) < count:
            warns.append(f"Only enough unused footage for {len(cands)} of {count} clip(s). Nothing was repeated.")
        ws_dir = workspace_dir(ss.get("workspace_key", "default"))
        infos = {s.get("path"): (s.get("info") or {}) for s in slots}
        bar = st.progress(0.0, text="Making your clip...")
        for n, cand in enumerate(cands[:count]):
            moments = [dict(m) for m in (cand.get("moments") or [])]
            if not moments:
                continue
            number = len(ss.get("clips") or []) + 1
            source = moments[0]["source"]
            info = infos.get(source) or probe_video(source)
            src_dur = float(info.get("duration") or 0.0)
            peak_note = ""
            if len(moments) == 1:
                fitted = cm_fit_length(moments[0], lo, hi, target, src_dur)
                if fitted is not moments[0]:
                    g0 = verify_before_render([fitted], float(fitted["end"]) - float(fitted["start"]))
                    if g0.get("moments") and not g0.get("issues"):
                        moments = [g0["moments"][0]]
                    else:
                        warns.append(f"Clip {number}: the footage needed to reach {lo:.0f}s is already used by another clip, so it is shorter than your rule.")
            if ss.get("cm_hook_peak", True) and len(moments) == 1 and info.get("has_audio", True):
                nm, peak_note = cm_anchor_on_peak(moments[0], hook_s, src_dur, source)
                if nm is not moments[0]:
                    g = verify_before_render([nm], float(nm["end"]) - float(nm["start"]))
                    if g.get("moments") and not g.get("issues"):
                        moments = [g["moments"][0]]
                    else:
                        peak_note += " (not used: that footage is already taken)"
            seconds_planned = sum(max(0.1, float(m["end"]) - float(m["start"])) for m in moments)
            gate = verify_before_render(moments, seconds_planned)
            if not gate["moments"]:
                errs.append(f"Clip {number}: skipped, no unused footage left for it.")
                continue
            if gate["issues"]:
                moments = gate["moments"]
                seconds_planned = sum(max(0.1, float(m["end"]) - float(m["start"])) for m in moments)
            seconds_planned = min(seconds_planned, hi)
            cues = []
            if want_subs:
                slot = next((s for s in slots if s.get("path") == source), {})
                try:
                    if slot.get("full_srt_cues"):
                        cues = srt_cues_for_stitched_clip(slot["full_srt_cues"], moments, 26, active_path=source)
                    elif slot.get("transcript"):
                        cues = build_stitched_caption_cues(transcript=slot["transcript"], moments=moments, max_chars=26,
                                                           fallback_text="", clip_duration=seconds_planned,
                                                           transcripts={source: slot["transcript"]})
                except Exception as exc:
                    warns.append(f"Subtitles could not be built: {str(exc)[:100]}")
                if not cues:
                    warns.append(f"Clip {number}: no speech was found for subtitles, so none were burned in.")
            stem = f"campaign_clip{number}_{uuid.uuid4().hex[:6]}"
            out, clean, srt = ws_dir / f"{stem}.mp4", ws_dir / f"{stem}_clean.mp4", ws_dir / f"{stem}.srt"
            wm_mode = ss.get("logo_watermark_mode", "Standard Corner (Subtle)")
            try:
                ensure_space(300)
                bar.progress(min(0.95, (n + 0.3) / max(1, count)), text=f"Rendering clip {n + 1} of {min(count, len(cands))}...")
                render_stitched_clip(
                    source=source, output=str(out), clean_output_path=str(clean), moments=moments,
                    aspect="9:16 Vertical", resolution=str(ss.get("cm_resolution") or "720p HD"), crf=22, logo=ss.get("logo_path"),
                    cues=cues or None, hook_banner_text=hook_text, hook_banner_duration=hook_s,
                    src_w=int(info.get("width") or 1280), src_h=int(info.get("height") or 720),
                    caption_font_size=int(ss.get("onscreen_caption_size", 32)), encode_preset="veryfast",
                    srt_output_path=str(srt) if cues else None, fit_mode=fit, mute_original=bool(ss.get("mute_original_audio", False)),
                    subtitle_accent_colour=ss.get("subtitle_accent_colour", "Creator Yellow"), logo_watermark_mode=wm_mode,
                )
                if not out.exists() or out.stat().st_size == 0:
                    raise RuntimeError("FFmpeg finished but the video file was not created.")
                final_info = probe_video(str(out))
                dur = float(final_info.get("duration") or 0.0)
                caption = cm_compose_caption(disclosure, tags, hook_text)
                checks = [("ok" if lo - 0.6 <= dur <= hi + 0.6 else "warn",
                           f"Length {dur:.1f}s (rule {lo:.0f}–{hi:.0f}s)"),
                          ("ok" if int(final_info.get("height") or 0) > int(final_info.get("width") or 0) else "warn", "Vertical 9:16 frame"),
                          ("ok" if cues else ("info" if not want_subs else "warn"),
                           "Subtitles burned in" if cues else ("Subtitles not requested" if not want_subs else "Subtitles NOT added (no transcript / speech)")),
                          ("ok" if auto_clean_enabled() else "info", "Black-bar auto-clean " + ("ON" if auto_clean_enabled() else "OFF"))]
                for tg in tags:
                    checks.append(("ok" if tg.lower() in caption.lower() else "warn", f"Caption contains {tg}"))
                if disclosure:
                    checks.append(("ok" if disclosure.lower() in caption.lower() else "warn", "Caption contains the required disclosure"))
                start = float(moments[0]["start"])
                meta = {**cand, "mode": "Prompt Campaign", "moments": moments, "start": start, "end": round(start + dur, 1),
                        "aspect": "9:16 Vertical", "fit_mode": fit, "logo_watermark_mode": wm_mode, "hook": hook_text,
                        "hook_enabled": bool(hook_text), "subtitles_burned_en": bool(cues),
                        "logo_burned": bool(ss.get("logo_path") and Path(ss["logo_path"]).exists()), "peak_note": peak_note,
                        "campaign": {"min_len": lo, "max_len": hi, "tags": tags, "disclosure": disclosure}}
                pack = empty_copy_pack()
                rec = {"name": f"Campaign clip {number} (9:16)", "path": str(out), "clean_path": str(clean),
                       "srt_path": str(srt) if cues and srt.exists() else None, "start": start, "end": meta["end"],
                       "aspect": "9:16 Vertical", "resolution": str(ss.get("cm_resolution") or "720p HD"), "meta": meta,
                       "caption_style": pack["caption_style"], "youtube": caption, "instagram": caption, "facebook": caption,
                       "caption": caption, "description": caption}
                try:
                    rec, _ = maybe_apply_music(rec)
                    rec.setdefault("meta", {}).update(snapshot_preset_meta())
                except Exception:
                    pass
                ss["clips"] = list(ss.get("clips") or []) + [rec]
                ledger_record(moments)
                results.append({"path": rec["path"], "caption": caption, "checks": checks, "peak": peak_note, "srt": rec.get("srt_path"),
                                "name": rec["name"]})
            except Exception as exc:
                out.unlink(missing_ok=True)
                clean.unlink(missing_ok=True)
                errs.append(f"Clip {number} could not be made: {str(exc)[-500:]}")
            bar.progress(min(1.0, (n + 1) / max(1, min(count, len(cands)))), text=f"Finished {n + 1}")
        ss.pop("_clean_notes", None)
        ss["auto_candidates"] = []
        try:
            sync_legacy_keys_to_active_video()
        except Exception:
            pass
        if results:
            try:
                save_workspace_state(checkpoint_label="campaign_prompt_rendered")
            except Exception:
                pass
    except Exception as exc:
        errs.append(f"Something went wrong while making the clip: {str(exc)[-400:]}")
    return results, warns, errs


# ----------------------------- page -----------------------------
def _cm_sync(wkey: str, canon: str) -> None:
    st.session_state[wkey] = st.session_state.get(canon, CM_DEFAULTS.get(canon))


def render_prompt_campaign() -> None:
    ss = st.session_state
    st.subheader("🎯 Prompt Campaign")
    st.caption("Paste the whole campaign brief, load a video, press **Parse Rules & Auto-Configure**, check the settings, then **Generate**.")
    for level, msg in ss.pop("cm_msgs", []) or []:
        getattr(st, level if level in ("success", "info", "warning", "error", "caption") else "info")(msg)

    # ---------- 1 · prompt + video ----------
    st.markdown("**1 · Campaign prompt + video**")
    _cm_sync("cm_w_prompt", "cm_prompt")
    st.text_area("Campaign prompt / rules (paste anything)", key="cm_w_prompt", height=230, on_change=_cm_cb_field, args=("cm_prompt", "cm_w_prompt"),
                 placeholder="Paste the campaign rules here: framing, length, hook, subtitles, tags, disclosures...")
    loaded = [s for s in (ss.get("source_videos") or []) if s.get("path")]
    if loaded:
        st.caption("Loaded: " + ", ".join(f"{s.get('name')} ({float((s.get('info') or {}).get('duration') or 0):.0f}s)" for s in loaded))
    if len(loaded) < MAX_SOURCE_VIDEOS:
        up = st.file_uploader("Upload a local video (.mp4, .mov, .mkv)", type=["mp4", "mov", "mkv"], key=f"cm_video_up_{ss.get('_cm_up_n', 0)}")
        if up is not None:
            if getattr(up, "size", 0) > MAX_UPLOAD_MB * 1048576:
                st.error(f"That file is over the {MAX_UPLOAD_MB} MB limit.")
            else:
                try:
                    with st.spinner("Saving and checking your video..."):
                        p = save_upload(up)
                        info = probe_video(str(p))
                        if float(info.get("duration") or 0) <= 0 or int(info.get("width") or 0) <= 0:
                            Path(p).unlink(missing_ok=True)
                            raise RuntimeError("That file could not be read as a video.")
                        add_source_video_slot(up.name, p)
                    ss["_cm_up_n"] = ss.get("_cm_up_n", 0) + 1
                    st.rerun()
                except Exception as exc:
                    st.error(f"Video error: {exc}")
    else:
        st.info(f"All {MAX_SOURCE_VIDEOS} video slots are full. Remove one on the Auto-Clipper page to add another.")
    with st.expander("…or load from a Google Drive link"):
        try:
            render_drive_import()
        except Exception as exc:
            st.error(f"Drive import is unavailable: {exc}")
    try:
        has_llm = get_openai_client() is not None
    except Exception:
        has_llm = False
    _cm_sync("cm_w_llm", "cm_use_llm")
    st.checkbox("Also let AI double-check the prompt (optional, needs OPENAI_API_KEY; falls back safely)", key="cm_w_llm",
                on_change=_cm_cb_field, args=("cm_use_llm", "cm_w_llm"), disabled=not has_llm)
    b1, b2, b3 = st.columns([1.6, 1, 1])
    b1.button("🔎 Parse Rules & Auto-Configure", type="primary", key="cm_parse_btn", on_click=_cm_cb_parse, width="stretch")
    b2.button("Use the example prompt", key="cm_example_btn", on_click=_cm_cb_example, width="stretch")
    b3.button("🧹 Clear", key="cm_clear_btn", on_click=_cm_cb_clear, width="stretch")

    # ---------- 2 · review ----------
    st.markdown("**2 · Review the settings** (change anything before you generate)")
    if ss.get("cm_found"):
        st.caption("Read from your prompt: " + ", ".join(ss["cm_found"]))
    fit_options = [CM_KEEP] + [f for f in FIT_MODES if not ((ss.get("cm_block_blur") or ss.get("cm_block_letterbox")) and f in (AMBIENT_FIT, FULL_SCREEN, AUTO_ZOOM, "Letterbox Fit", "Fit All (Pure Full Frame)"))]
    if ss.get("cm_frame_fit") not in fit_options:
        ss["cm_frame_fit"] = SMART_CROP if SMART_CROP in fit_options else CM_KEEP
    _cm_sync("cm_w_fit", "cm_frame_fit")
    c1, c2 = st.columns(2)
    c1.selectbox("9:16 frame fit", fit_options, key="cm_w_fit", on_change=_cm_cb_field, args=("cm_frame_fit", "cm_w_fit"))
    if ss.get("cm_block_blur") or ss.get("cm_block_letterbox"):
        c1.caption("Blurred background and letterbox are switched off by your rules.")
    _cm_sync("cm_w_clean", "cm_auto_clean")
    c2.checkbox("🧼 Auto-clean black bars", key="cm_w_clean", on_change=_cm_cb_field, args=("cm_auto_clean", "cm_w_clean"))
    _cm_sync("cm_w_subs", "cm_subs_on")
    c2.checkbox("💬 Burn in subtitles", key="cm_w_subs", on_change=_cm_cb_field, args=("cm_subs_on", "cm_w_subs"))
    d1, d2, d3 = st.columns(3)
    _cm_sync("cm_w_min", "cm_min_len")
    _cm_sync("cm_w_max", "cm_max_len")
    _cm_sync("cm_w_hs", "cm_hook_seconds")
    d1.number_input("Shortest clip (s)", 0.0, 900.0, step=1.0, key="cm_w_min", on_change=_cm_cb_field, args=("cm_min_len", "cm_w_min"))
    d2.number_input("Longest clip (s)", 0.0, 900.0, step=1.0, key="cm_w_max", on_change=_cm_cb_field, args=("cm_max_len", "cm_w_max"))
    d3.number_input("Opening hook (first N seconds)", 0.5, 15.0, step=0.5, key="cm_w_hs", on_change=_cm_cb_field, args=("cm_hook_seconds", "cm_w_hs"))
    _cm_sync("cm_w_peak", "cm_hook_peak")
    st.checkbox("Start the clip on the peak moment (loudest stretch), no slow intro", key="cm_w_peak", on_change=_cm_cb_field, args=("cm_hook_peak", "cm_w_peak"))
    _cm_sync("cm_w_tags", "cm_tags")
    _cm_sync("cm_w_disc", "cm_disclosure")
    st.text_input("Mandatory tags / handles / links for the caption (space separated)", key="cm_w_tags", on_change=_cm_cb_field, args=("cm_tags", "cm_w_tags"))
    st.text_area("Required disclosure sentence", key="cm_w_disc", height=70, on_change=_cm_cb_field, args=("cm_disclosure", "cm_w_disc"))
    e1, e2, e3 = st.columns([2, 1, 1])
    _cm_sync("cm_w_hook", "cm_hook_text")
    e1.text_input("Hook banner text (optional, blank = none)", key="cm_w_hook", max_chars=64, on_change=_cm_cb_field, args=("cm_hook_text", "cm_w_hook"))
    _cm_sync("cm_w_cnt", "cm_count")
    e2.number_input("How many clips", 1, 3, step=1, key="cm_w_cnt", on_change=_cm_cb_field, args=("cm_count", "cm_w_cnt"))
    res_opts = ["720p HD", "1080p Full HD"]
    if ss.get("cm_resolution") not in res_opts:
        ss["cm_resolution"] = "720p HD"
    _cm_sync("cm_w_res", "cm_resolution")
    e3.selectbox("Quality", res_opts, key="cm_w_res", on_change=_cm_cb_field, args=("cm_resolution", "cm_w_res"))
    if not str(ss.get("cm_prompt") or "").strip():
        st.warning("The prompt box is empty. You can still generate using the settings above.")
    if loaded:
        mx = max(float((s.get("info") or {}).get("duration") or 0) for s in loaded)
        if mx and float(ss.get("cm_max_len") or 0) > mx:
            st.warning(f"Your video is only {mx:.0f}s. The longest clip will be lowered to fit it automatically.")
        if mx and mx < MIN_CLIP_SECONDS:
            st.warning("That video is too short to make a clip from.")
    if ss.get("cm_subs_on") and loaded and not any(s.get("transcript") or s.get("full_srt_cues") for s in loaded):
        try:
            _ok = get_openai_client() is not None
        except Exception:
            _ok = False
        if not _ok:
            st.warning("Subtitles need a transcript. Add OPENAI_API_KEY, or upload an .srt on the Auto-Clipper page. Without one the clip is made without subtitles.")

    # ---------- 3 · generate ----------
    st.markdown("**3 · Generate**")
    if st.button("✂️ Generate campaign clip", type="primary", key="cm_generate_btn", width="stretch",
                 disabled=not (loaded and ffmpeg_ready())):
        res, warns, errs = cm_generate()
        if res:
            ss["cm_results"] = (list(ss.get("cm_results") or []) + res)[-6:]
        for w in dict.fromkeys(warns):
            st.warning(w)
        for e in errs:
            st.error(e)
        if res:
            st.success(f"Made {len(res)} clip(s). Preview, download and caption are below.")
    if not loaded:
        st.caption("Load a video above to enable Generate.")

    # ---------- 4 · output ----------
    results = [r for r in (ss.get("cm_results") or []) if isinstance(r, dict) and r.get("path") and Path(r["path"]).exists()]
    if results:
        st.markdown("**4 · Your clip**")
    for k, r in reversed(list(enumerate(results))):
        with st.container(border=True):
            st.markdown(f"**{r.get('name', 'Campaign clip')}**")
            try:
                st.video(r["path"])
            except Exception as exc:
                st.error(f"The preview could not be shown ({exc}). The download below still works.")
            _safe_download_button(f"⬇ Download MP4 ({Path(r['path']).stat().st_size / 1048576:.1f} MB)", r["path"], Path(r["path"]).name,
                                  "video/mp4", f"cm_dl_{k}", type="primary", width="stretch")
            if r.get("srt") and Path(r["srt"]).exists():
                try:
                    st.download_button("📄 Subtitles (.SRT)", Path(r["srt"]).read_bytes(), file_name=Path(r["srt"]).name, mime="application/x-subrip",
                                       key=f"cm_srt_{k}", on_click="ignore")
                except Exception:
                    pass
            st.markdown("**Post Caption** (copy button in the corner)")
            st.code(r.get("caption") or "(no caption text: add tags / a disclosure above)", language="text")
            if r.get("peak"):
                st.caption("Hook: " + r["peak"])
            for lvl, msg in r.get("checks", []):
                {"ok": st.success, "warn": st.warning, "info": st.info}.get(lvl, st.info)(msg)


NAV_PAGES = [
    "Quick Mode",
    "Plain Reshape",
    "Prompt Campaign",
    "Campaign & Auto-Clipper",
    "Manual Clipper (Start → End)",
    "Brand Kit & Settings",
    "Videos Extracted",
    "Studio Tools",
    "Saved Work",
]
NAV_ICONS = {
    "Quick Mode": "⚡",
    "Plain Reshape": "📐",
    "Prompt Campaign": "🎯",
    "Campaign & Auto-Clipper": "🚀",
    "Manual Clipper (Start → End)": "✂️",
    "Brand Kit & Settings": "🎨",
    "Videos Extracted": "🎞️",
    "Studio Tools": "🧰",
    "Saved Work": "📁",
}
NAV_SHORT = {
    "Quick Mode": "Quick",
    "Plain Reshape": "Plain Reshape",
    "Prompt Campaign": "Prompt Campaign",
    "Campaign & Auto-Clipper": "Auto-Clip",
    "Manual Clipper (Start → End)": "Manual Clip",
    "Brand Kit & Settings": "Brand & Look",
    "Videos Extracted": "My Clips",
    "Studio Tools": "Studio Tools",
    "Saved Work": "Saved",
}


PLAIN_SHAPES = {"9:16 (TikTok, Reels, Shorts)": (1080, 1920), "4:5 (Instagram feed)": (1080, 1350),
                "1:1 (Square)": (1080, 1080), "16:9 (Landscape)": (1920, 1080)}
PLAIN_METHODS = ["Show everything (black bars)", "Show everything (white bars)", "Fill the frame (trims edges)"]


def plain_reshape(source: str, out: str, out_w: int, out_h: int, method: str, position: float = 0.5) -> None:
    """Resize and pad or crop only. Independent of brand kit, hooks, captions, logo and AI framing."""
    if method == PLAIN_METHODS[2]:
        fit = (f"scale={out_w}:{out_h}:force_original_aspect_ratio=increase:flags=lanczos,"
               f"crop={out_w}:{out_h}:(iw-ow)*{position:.2f}:(ih-oh)*{position:.2f}")
    else:
        colour = "white" if "white" in method else "black"
        fit = (f"scale={out_w}:{out_h}:force_original_aspect_ratio=decrease:force_divisible_by=2:flags=lanczos,"
               f"pad={out_w}:{out_h}:(ow-iw)/2:(oh-ih)/2:color={colour}")
    info = probe_video(source)
    audio = ["-c:a", "copy"] if info["audio_codec"] == "aac" else ["-c:a", "aac", "-b:a", "192k"]
    # FFmpeg applies the phone's rotation tag before the filters, so the result is stored upright
    p = run_cmd(["ffmpeg", "-y", "-v", "error", "-i", source, "-map", "0:v:0", "-map", "0:a:0?",
                 "-vf", f"scale='trunc(iw*sar/2)*2':ih,setsar=1,{fit},setsar=1",
                 "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p", "-threads", "2",
                 *audio, "-movflags", "+faststart", out], timeout=3600)
    if p.returncode:
        Path(out).unlink(missing_ok=True)
        raise RuntimeError(p.stderr[-1200:] or "FFmpeg could not reshape this video.")


def render_plain_reshape() -> None:
    ss = st.session_state
    st.subheader("📐 Plain Reshape")
    st.caption("Changes the frame size only. No AI, effects, text, logo, filters or blurred backgrounds.")
    up = st.file_uploader("Video", type=["mp4", "mov", "m4v", "mkv", "webm"], key="plain_up")
    shape = st.selectbox("New shape", list(PLAIN_SHAPES), key="plain_shape")
    method = st.radio("How to fit", PLAIN_METHODS, key="plain_method")
    position = 0.5
    if method == PLAIN_METHODS[2]:
        position = st.slider("Which part to keep (left/top → right/bottom)", 0, 100, 50, key="plain_pos") / 100

    sig = (up.name, up.size, shape, method, position) if up else None
    if sig != ss.get("plain_sig"):              # never offer a result made from another file or setting
        if ss.get("plain_out"):
            Path(ss["plain_out"]).unlink(missing_ok=True)
        ss["plain_out"], ss["plain_sig"] = None, sig

    if st.button("Reshape video", type="primary", disabled=up is None, key="plain_go"):
        src = None
        try:
            src = save_upload(up, show_progress=True)
            out = src.with_name(f"{src.stem}_reshaped.mp4")
            with st.spinner("Reshaping..."):
                plain_reshape(str(src), str(out), *PLAIN_SHAPES[shape], method, position)
            ss["plain_out"] = str(out)
        except Exception as exc:
            st.error(str(exc))
        finally:
            if src is not None:
                src.unlink(missing_ok=True)

    out = ss.get("plain_out")
    if out and Path(out).exists():
        st.success("Done.")
        with open(out, "rb") as handle:
            st.download_button("⬇️ Download MP4", handle, file_name=f"{Path(up.name).stem}_reshaped.mp4",
                               mime="video/mp4", key="plain_dl")


def _nav_label(p: str) -> str:
    return f"{NAV_ICONS.get(p, '')} {NAV_SHORT.get(p, p)}"


def inject_app_meta() -> None:
    """Phone-friendly browser chrome: theme colour, home-screen app mode, no accidental zoom."""
    components.html(
        """<script>
(function(){try{
  var d = window.parent.document, h = d.head;
  function m(n,c){var e=d.querySelector('meta[name="'+n+'"]'); if(!e){e=d.createElement('meta'); e.name=n; h.appendChild(e);} e.content=c;}
  m('theme-color','#080b12'); m('apple-mobile-web-app-capable','yes'); m('mobile-web-app-capable','yes');
  m('apple-mobile-web-app-status-bar-style','black-translucent'); m('format-detection','telephone=no');
}catch(e){}})();
</script>""",
        height=0,
    )


def render_landing() -> None:
    st.markdown(
        """
<div class="qs-grid">
  <div class="qs-card"><div class="qs-n">1</div><div class="qs-t">Add your video</div>
    <div class="qs-s">Upload up to 3 videos. Phone, camera or screen recordings all work.</div></div>
  <div class="qs-card"><div class="qs-n">2</div><div class="qs-t">Let the app find the best moments</div>
    <div class="qs-s">It scans audio, motion and speech, then stitches ready-to-post vertical clips.</div></div>
  <div class="qs-card"><div class="qs-n">3</div><div class="qs-t">Polish &amp; download</div>
    <div class="qs-s">Change or remove the hook and subtitles, colour-grade, add music, then download.</div></div>
</div>
""",
        unsafe_allow_html=True,
    )
    with st.expander("📘 30-second guide · works on iPhone, Android, Mac & Windows"):
        st.markdown(
            "- **Tap the menu pills at the top** to move between *Auto-Clip*, *Manual Clip*, *Brand & Look*, *My Clips* and *Saved*.\n"
            "- **Your work saves itself** in this browser. Refresh or come back later and your project is still here.\n"
            "- **On a phone:** tap the small arrow at the top-left for workspace tools. Use the *Download* buttons in **My Clips**; on iPhone, "
            "choose *Save to Files* or *Save Video*.\n"
            "- **Changed your mind about the hook or subtitles?** Open **My Clips → Hook & Subtitle Editor**. "
            "You can remove them, retype them, or upload your own SRT after the clip is made."
        )


def render_footer() -> None:
    st.markdown(
        '<div class="cs-footer">🎬 <b>ClipStream Studio</b> · Auto-clip · Hook &amp; subtitle editor · Pro polish · '
        "Works on iPhone, Android, Mac &amp; Windows<br><span>Your project is saved automatically in this browser.</span></div>",
        unsafe_allow_html=True,
    )


# ----------------------------- HOOK & SUBTITLE EDITOR (after extraction) ----
def _cues_from_own_text(text: str, dur: float, w: int, h: int) -> list[tuple]:
    lines = [re.sub(r"\s+", " ", ln).strip() for ln in str(text or "").splitlines()]
    lines = [ln for ln in lines if ln]
    if not lines:
        return []
    wrap = 26 if h >= w else 36
    step = max(0.8, float(dur) / len(lines))
    cues: list[tuple] = []
    for i, ln in enumerate(lines):
        a = round(i * step, 2)
        b = round(min(float(dur), (i + 1) * step), 2)
        if b <= a + 0.1:
            break
        cues.append((a, b, wrap_caption_lines(ln, max_chars=wrap, max_lines=2)))
    return cues


def _auto_cues_for_clip(cl: dict, dur: float, w: int, h: int) -> list[tuple]:
    cues = _auto_cues_for_clip_raw(cl, dur, w, h)
    return rules_localize_cues(cues, 26 if h >= w else 36)


def _auto_cues_for_clip_raw(cl: dict, dur: float, w: int, h: int) -> list[tuple]:
    meta = cl.get("meta") or {}
    moments = meta.get("moments") or []
    wrap = 26 if h >= w else 36
    fallback = normalize_english_subtitle_text(
        meta.get("transcript_excerpt") or meta.get("hook") or cl.get("name") or "")
    try:
        if moments:
            return build_stitched_caption_cues(
                transcript=transcript_for_clip(cl), moments=moments, max_chars=wrap,
                fallback_text=fallback, clip_duration=dur, transcripts=all_transcripts())
        start = float(cl.get("start", 0.0) or 0.0) + float(meta.get("source_offset", 0.0) or 0.0)
        return build_caption_cues(
            transcript=transcript_for_clip(cl), start=start, end=start + dur,
            fallback_text=fallback, max_chars=wrap)
    except Exception:
        return []


# ----------------------------- BATCH ENGINE (one failure never stops the rest) ----
def run_clip_batch(indices, action, label: str, checkpoint: str, show_progress: bool = True) -> dict:
    """Run action(clip, index) -> (record, message) on each clip, saving after every change."""
    ss = st.session_state
    indices = [i for i in indices if 0 <= i < len(ss.get("clips") or [])]
    report = {"label": label, "done": [], "unchanged": [], "failed": []}
    bar = st.progress(0.0, text=f"{label}...") if show_progress and indices else None
    for n, i in enumerate(indices, start=1):
        clip = ss["clips"][i]
        try:
            rec, msg = action(clip, i)
            if rec is clip:
                report["unchanged"].append(f"Clip {i + 1}: {msg}")
            else:
                ss["clips"][i] = rec
                report["done"].append(f"Clip {i + 1}: {msg}")
                save_workspace_state(checkpoint_label=checkpoint)
        except Exception as exc:
            report["failed"].append(f"Clip {i + 1}: {str(exc)[-500:]}")
        finally:
            gc.collect()
        if bar:
            bar.progress(n / len(indices), text=f"{label}: {n}/{len(indices)}")
    ss["batch_report"] = report
    return report


def show_batch_report() -> None:
    report = st.session_state.pop("batch_report", None)
    if not report:
        return
    done, same, failed = report["done"], report["unchanged"], report["failed"]
    summary = f"{report['label']}: {len(done)} updated, {len(same)} not changed, {len(failed)} failed."
    (st.warning if failed or not done else st.success)(summary)
    for line in failed:
        st.error(line)
    if done or same:
        with st.expander("Details"):
            for line in done + same:
                st.caption(line)


def transcript_for_clip(cl: dict) -> dict | None:
    """Transcript of the video this clip came from, never just whichever video is selected."""
    ss = st.session_state
    slots = list(ss.get("source_videos") or [])
    name = (cl.get("meta") or {}).get("source_video_name")
    hits = [i for i, v in enumerate(slots) if v.get("name") == name]
    if len(hits) == 1:
        i = hits[0]
        active = int(ss.get("active_video_idx", 0) or 0)
        return (ss.get("transcript") or slots[i].get("transcript")) if i == active else slots[i].get("transcript")
    # unknown source: only safe to assume when there is nothing to mix it up with
    return ss.get("transcript") if len(slots) <= 1 else None


def clip_has_logo(cl: dict) -> bool:
    meta = cl.get("meta") or {}
    return any(meta.get(k) for k in ("logo_burned", "logo_applied", "logo_applied_post_render"))


def compose_clip_from_base(cl: dict, hook_text: str, hook_seconds: float, cues: list[tuple] | None,
                           use_logo: bool, use_voiceover: bool, text_wm: bool | None = None) -> tuple[dict, str]:
    """Rebuild a clip from its clean (no hook / no subtitles) video with exactly the overlays you choose."""
    ss = st.session_state
    clean = cl.get("clean_path")
    base = clean if (clean and Path(clean).exists()) else cl.get("path")
    if not base or not Path(base).exists():
        return cl, "Clip file not found."
    if not ffmpeg_ready():
        return cl, "FFmpeg not available."
    try:
        info = probe_video(base)
    except Exception as exc:
        return cl, f"Could not read clip: {exc}"
    dur = max(0.5, float(info.get("duration") or 1.0))
    w, h = max(2, int(info.get("width") or 720)), max(2, int(info.get("height") or 1280))
    logo = ss.get("logo_path") if use_logo else None
    has_logo = bool(logo and Path(logo).exists())
    vo = ss.get("voiceover_audio_path") if use_voiceover else None
    has_vo = bool(vo and Path(vo).exists())
    hook_text = str(hook_text or "").strip()
    if text_wm is None:   # keep whatever this clip already had
        text_wm = bool((cl.get("meta") or {}).get("wm_text"))
    wm_apply = bool(text_wm and wm_active())
    ws_dir = workspace_dir(ss.get("workspace_key", "default"))
    stem = safe_name(Path(cl.get("path") or base).stem).split("_edit_")[0]
    out_mp4 = ws_dir / f"{stem}_edit_{next(tempfile._get_candidate_names())}.mp4"
    out_srt = ws_dir / f"{out_mp4.stem}.srt"

    if not (hook_text or cues or has_logo or has_vo or wm_apply):
        shutil.copy2(base, out_mp4)
        saved_srt = None
    else:
        saved_srt = None
        done = False
        for ass_mode in (True, False):
            graph: list[str] = ["[0:v]setsar=1[vbase]"]
            inputs: list[str] = ["-i", str(base)]
            nxt = 1
            logo_idx = vo_idx = None
            if has_logo:
                logo_idx = nxt
                nxt += 1
                inputs += ["-i", str(logo)]
            if has_vo:
                vo_idx = nxt
                nxt += 1
                inputs += ["-i", str(vo)]
            tmp: list[Path] = []
            try:
                current, saved_srt = append_overlays_and_subs(
                    graph=graph, current_label="vbase", clip_duration=dur, out_w=w, out_h=h,
                    logo=logo, logo_input_idx=logo_idx, cues=cues or None,
                    hook_banner_text=hook_text, hook_banner_duration=hook_seconds,
                    caption_font_size=int(ss.get("onscreen_caption_size", 32)),
                    srt_output_path=str(out_srt) if cues else None, temp_text_files=tmp,
                    ascii_only=(not ass_mode), use_ass=ass_mode,
                    subtitle_accent_colour=ss.get("subtitle_accent_colour", "Creator Yellow"),
                    logo_watermark_mode=ss.get("logo_watermark_mode", "Standard Corner (Subtle)"),
                    text_wm=wm_apply,
                )
                a_label, custom_audio = build_audio_stage(
                    graph=graph, inputs=inputs, input_spec="0:a", clip_duration=dur,
                    mute_original=bool(ss.get("mute_original_audio", False)) and has_vo,
                    voiceover_path=vo if has_vo else None, normalize_audio=False, vo_input_idx=vo_idx,
                    source_has_audio=bool(info.get("has_audio", True)),
                ) if (has_vo or not info.get("has_audio", True)) else ("", False)
                cmd = ["ffmpeg", "-y", *inputs, "-filter_complex", ";".join(graph), "-map", f"[{current}]"]
                cmd += ["-map", a_label] if custom_audio else ["-map", "0:a?"]
                cmd += ["-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p",
                        "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", str(out_mp4)]
                res = run_cmd(cmd, timeout=900)
                if res.returncode == 0 and out_mp4.exists() and out_mp4.stat().st_size > 0:
                    done = True
                    break
                if not ass_mode:
                    out_mp4.unlink(missing_ok=True)
                    return cl, (res.stderr[-700:] or "Re-building the clip failed.")
            finally:
                for tf in tmp:
                    tf.unlink(missing_ok=True)
                gc.collect()
        if not done:
            return cl, "Re-building the clip failed."

    old = cl.get("path")
    upd = dict(cl)
    meta = dict(cl.get("meta") or {})
    upd["path"] = str(out_mp4)
    upd["srt_path"] = saved_srt if (saved_srt and Path(saved_srt).exists()) else None
    upd["end"] = round(float(cl.get("start", 0.0) or 0.0) + dur, 2)
    meta["hook"] = hook_text
    meta["hook_removed"] = not bool(hook_text)
    meta["hook_enabled"] = bool(hook_text)
    meta["wm_enabled"] = bool(wm_apply)
    if wm_apply:
        meta["wm_text"] = _wm_clean_text()
        meta["wm_opacity"] = int(ss.get("wm_text_opacity", 35))
    else:
        meta.pop("wm_text", None)
    meta["subtitles_burned_en"] = bool(cues)
    meta["logo_applied_post_render"] = bool(has_logo)
    meta["logo_burned"] = meta["logo_applied"] = bool(has_logo)
    meta.pop("pro_edits", None)
    upd["meta"] = meta
    upd.pop("pro_orig_path", None)
    upd.pop("pro_orig_span", None)
    if old and old != str(out_mp4) and old != clean and "_edit_" in Path(old).name and Path(old).exists():
        Path(old).unlink(missing_ok=True)
    bits = [("hook: " + hook_text[:28]) if hook_text else "no hook", f"{len(cues)} subtitle line(s)" if cues else "no subtitles",
            "text watermark" if wm_apply else "no text watermark"]
    return upd, "Done · " + " · ".join(bits)


@ui_fragment
def render_caption_editor() -> None:
    ss = st.session_state
    st.subheader("Stage 7 · Hook & Subtitle Editor (change it after the clip is made)")
    clips = ss.get("clips") or []
    if not clips:
        st.caption("Make or import a clip first. Then you can remove its hook or subtitles, or add your own, at any time.")
        return
    idx = int(st.selectbox("Clip", list(range(len(clips))),
                           format_func=lambda i: f"Clip {i + 1}: {clips[i].get('name', 'Clip')}", key="ce_clip_idx"))
    cl = clips[idx]
    if not (cl.get("path") and Path(cl["path"]).exists()):
        st.warning("This clip's file is missing.")
        return
    has_clean = bool(cl.get("clean_path") and Path(cl["clean_path"]).exists())
    meta = cl.get("meta") or {}
    cur_hook = str(meta.get("hook") or "")
    try:
        info = probe_video(cl["path"])
        dur, w, h = float(info.get("duration") or 10.0), int(info.get("width") or 720), int(info.get("height") or 1280)
    except Exception:
        dur, w, h = 10.0, 720, 1280
    if has_clean:
        st.success("✅ This clip keeps a clean copy, so hook and subtitles can be fully removed or replaced.")
    else:
        st.info("This clip was made before clean copies existed. You can add new text on top, but the old text stays. "
                "To remove it completely, render the clip again.")
    st.caption(f"Current hook: **{cur_hook or '— none —'}** · Subtitles: **{'yes' if meta.get('subtitles_burned_en') else 'no'}**")
    kk = f"{idx}_{int(dur * 10)}"
    has_logo_file = bool(ss.get("logo_path") and Path(ss["logo_path"]).exists())
    has_vo_file = bool(ss.get("voiceover_audio_path") and Path(ss["voiceover_audio_path"]).exists())
    hook_secs_default = 8.0

    def _run(hook_text: str, hook_secs: float, cues, logo_on: bool, vo_on: bool, targets: list[int], wm_on=None) -> None:
        def rebuild(tcl, _i):
            tcues = cues
            if callable(cues):
                base = tcl.get("clean_path") if tcl.get("clean_path") and Path(tcl["clean_path"]).exists() else tcl["path"]
                inf = probe_video(base)
                tcues = cues(tcl, float(inf.get("duration") or 10.0), int(inf.get("width") or 720), int(inf.get("height") or 1280))
            text = str((tcl.get("meta") or {}).get("hook") or "") if hook_text == "__CURRENT__" else hook_text
            return compose_clip_from_base(tcl, text, hook_secs, tcues, logo_on, vo_on, wm_on)

        run_clip_batch(targets, rebuild, "Hook and subtitle changes", "caption_editor")
        st.rerun()

    st.markdown("**Quick fixes**")
    qa, qb, qc, qd = st.columns(4)
    has_wm_text = wm_active()
    with qa:
        if st.button("🧽 Remove hook", width="stretch", key=f"ce_q_hook_{kk}"):
            _run("", hook_secs_default, _auto_cues_for_clip if meta.get("subtitles_burned_en") else None, has_logo_file, has_vo_file, [idx])
    with qb:
        if st.button("🧽 Remove subtitles", width="stretch", key=f"ce_q_sub_{kk}"):
            _run("__CURRENT__", hook_secs_default, None, has_logo_file, has_vo_file, [idx])
    with qc:
        if st.button("🧼 Clean video (no hook, no subtitles)", width="stretch", key=f"ce_q_both_{kk}"):
            _run("", hook_secs_default, None, has_logo_file, has_vo_file, [idx], False)
    with qd:
        if st.button("🏷️❌ Remove logo", width="stretch", key=f"ce_q_logo_{kk}", disabled=not has_clean,
                     help="Lifts the logo off this clip. Hook and subtitles stay."):
            _run("__CURRENT__", hook_secs_default, _auto_cues_for_clip if meta.get("subtitles_burned_en") else None, False, has_vo_file, [idx])

    st.markdown("**Or set exactly what you want** · every part is optional: no hook, no subtitles, no text watermark, no logo is a valid choice")
    hc, sc = st.columns(2, gap="large")
    with hc:
        st.markdown("🪝 **Hook banner**")
        hook_mode = st.radio("Hook", ["Keep current hook", "No hook", "Write my own hook"], key=f"ce_hook_mode_{kk}",
                             label_visibility="collapsed")
        own_hook = st.text_input("My hook text", value=cur_hook, max_chars=64, key=f"ce_own_hook_{kk}",
                                 disabled=(hook_mode != "Write my own hook"))
        hook_len = st.selectbox("Show hook for", ["First 3 seconds", "First 8 seconds", "Whole clip"], index=1, key=f"ce_hook_len_{kk}",
                                disabled=(hook_mode == "No hook"))
    with sc:
        st.markdown("💬 **Subtitles**")
        sub_mode = st.radio("Subtitles", ["No subtitles", "Auto from speech", "Type my own", "Upload my SRT"],
                            index=1 if meta.get("subtitles_burned_en") else 0, key=f"ce_sub_mode_{kk}",
                            label_visibility="collapsed")
        own_sub = ""
        up_srt = None
        if sub_mode == "Type my own":
            own_sub = st.text_area("One subtitle per line (they are spread evenly over the clip)", height=130, key=f"ce_own_sub_{kk}",
                                   placeholder="First line shown...\nSecond line shown...\nThird line shown...")
        elif sub_mode == "Upload my SRT":
            up_srt = st.file_uploader("SRT file (times start at 00:00 for this clip)", type=["srt"], key=f"ce_srt_{kk}")
    o1, o2, o3 = st.columns(3)
    with o1:
        logo_on = st.checkbox("Show my logo", value=has_logo_file, disabled=not has_logo_file, key=f"ce_logo_{kk}")
    with o2:
        wm_on = st.checkbox("Show my text watermark", value=bool(meta.get("wm_text")) and has_wm_text,
                            disabled=not has_wm_text, key=f"ce_wm_{kk}",
                            help="Needs the watermark text (Quick presets → Text watermark) and the 💧 switch turned on." if not has_wm_text else None)
    with o3:
        vo_on = st.checkbox("Add my Stage 6 voiceover", value=False, disabled=not has_vo_file, key=f"ce_vo_{kk}")
    all_clips = st.checkbox("Apply the same choice to ALL clips (hook text and subtitles typed by you are shared)", key=f"ce_all_{kk}")

    if st.button("✅ Apply changes to this clip", type="primary", width="stretch", key=f"ce_apply_{kk}"):
        if hook_mode == "No hook":
            hook_text = ""
        elif hook_mode == "Write my own hook":
            hook_text = own_hook.strip()
        else:
            hook_text = "__CURRENT__"
        hook_secs = {"First 3 seconds": 3.0, "First 8 seconds": 8.0, "Whole clip": 9999.0}[hook_len]
        cues: object = None
        if sub_mode == "Auto from speech":
            cues = _auto_cues_for_clip
        elif sub_mode == "Type my own":
            cues = (lambda c, d, ww, hh, _t=own_sub: _cues_from_own_text(_t, d, ww, hh)) if own_sub.strip() else None
        elif sub_mode == "Upload my SRT":
            if up_srt is None:
                st.warning("Choose an SRT file first.")
                return
            try:
                parsed = parse_srt_file(save_upload(up_srt, suffix=".srt"))
                wrap = 26 if h >= w else 36
                srt_cues = [(a, min(b, dur), wrap_caption_lines(t, max_chars=wrap, max_lines=2)) for a, b, t in parsed if a < dur]
                cues = (lambda c, d, ww, hh, _s=srt_cues: _s) if srt_cues else None
            except Exception as exc:
                st.error(f"SRT problem: {exc}")
                return
        targets = list(range(len(clips))) if all_clips else [idx]
        _run(hook_text, hook_secs, cues, logo_on, vo_on, targets, bool(wm_on))


def sync_auto_clip_count(source_key: str):
    try:
        val = max(1, min(6, int(st.session_state.get(source_key, 2))))
    except Exception:
        val = 2
    st.session_state["auto_clip_count"] = val


init_state()
maybe_auto_cleanup()
persist_browser_workspace(st.session_state.get("workspace_key", ""))


def _unattached_videos() -> list[Path]:
    """Big video files sitting in this workspace folder that the project no longer lists as a source."""
    try:
        ws = workspace_dir(st.session_state.get("workspace_key", "default_session"))
        prot = protected_paths()
        out = []
        for f in ws.iterdir():
            if (f.is_file() and f.suffix.lower() in VIDEO_EXTS and str(f) not in prot
                    and not any(t in f.name.lower() for t in ("stitch", "manual", "clip", "seg_", "joined_", "tlwork_"))
                    and f.stat().st_size > 5 * 1048576):
                out.append(f)
        return sorted(out, key=lambda f: f.stat().st_mtime, reverse=True)
    except Exception:
        return []


def render_source_recovery_notice() -> None:
    ss = st.session_state
    gone = ss.get("missing_source_names") or []
    if gone:
        st.warning("These source video(s) were in the saved project but the file is no longer on this server: "
                   + ", ".join(f"`{n}`" for n in gone)
                   + ". The rest of your project loaded. If your host restarts or clears its disk, uploads are lost, "
                     "so upload the video again (or set CLIPSTREAM_DATA_DIR to a persistent folder).")
    found = _unattached_videos()
    if found and len(ss.get("source_videos") or []) < MAX_SOURCE_VIDEOS:
        with st.container(border=True):
            st.info(f"Found {len(found)} uploaded video(s) in this workspace that are not attached to the project.")
            for i, f in enumerate(found[:3]):
                if st.button(f"Re-attach {f.name} ({f.stat().st_size / 1048576:.0f} MB)", key=f"reattach_src_{i}"):
                    try:
                        slot = _make_video_slot(name=f.name, path=str(f), info=probe_video(str(f)))
                        ss["source_videos"] = list(ss.get("source_videos") or []) + [slot]
                        ss["missing_source_names"] = []
                        sync_active_video_to_legacy_keys()
                        save_workspace_state(checkpoint_label="reattached_video")
                        st.rerun()
                    except Exception as exc:
                        st.error(f"Could not attach it: {exc}")


try:
    render_source_recovery_notice()
except Exception:
    pass

# ----------------------------- AUTO-CLEAN BLACK BARS (Shorts inside 16:9, letterboxed video...) ----------
# A YouTube video or Short is often a vertical picture sitting inside a wider frame with black on the sides
# (or a wide picture with black on top and bottom). Cutting a 9:16 clip straight from that frame would carry
# the black into the clip. So, before reshaping:
#   1) find where the real picture is (several sample frames, widest box wins so dark scenes are safe),
#   2) trim the black away, 3) choose the fit that gives the cleanest 9:16 (near-9:16 picture -> fill it;
#      otherwise full frame over a soft blurred background, never black bars, never stretched),
#   4) after each cut, look at the result; if black is still there, redo that part with a stronger fix.
FILL_FIT = "Fill & Crop (9:16 Zoom)"
AMBIENT_FIT = "Fit All (Full Frame + Ambient Blur)"
BARS_MIN_FRAC = 0.03      # a bar must take at least 3% of the width or height to be trimmed
BARS_QA_FRAC = 0.05       # a finished clip with 5%+ black on a side is sent for a second pass


def auto_clean_enabled() -> bool:
    return bool(st.session_state.get("auto_clean_bars", True))


def _oriented_dims(path: str) -> tuple[int, int]:
    """Frame size as FFmpeg decodes it (phone videos can be stored rotated)."""
    p = run_cmd(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                 "stream=width,height:stream_tags=rotate:stream_side_data=rotation", "-of", "json", path], timeout=60)
    data = json.loads(p.stdout or "{}")
    st0 = (data.get("streams") or [{}])[0]
    w, h = int(st0.get("width") or 0), int(st0.get("height") or 0)
    rot = 0
    try:
        rot = int(float((st0.get("tags") or {}).get("rotate") or 0))
    except Exception:
        rot = 0
    for sd in st0.get("side_data_list") or []:
        if "rotation" in sd:
            try:
                rot = int(float(sd["rotation"]))
            except Exception:
                pass
    if abs(rot) % 180 == 90:
        w, h = h, w
    return w, h


def _cropdetect_boxes(path: str, times: list[float], win: float = 0.8) -> list[tuple[int, int, int, int]]:
    """(w, h, x, y) of the non-black picture at each sample time (largest area seen in that short window)."""
    boxes: list[tuple[int, int, int, int]] = []
    for t in times:
        try:
            res = run_cmd(["ffmpeg", "-hide_banner", "-nostdin", "-ss", f"{max(0.0, t):.2f}", "-t", f"{win:.2f}",
                           "-i", path, "-an", "-vf", "fps=8,cropdetect=limit=24:round=2:reset=0", "-f", "null", "-"], timeout=60)
        except Exception:
            continue
        last = None
        for m in re.finditer(r"crop=(\d+):(\d+):(\d+):(\d+)", res.stderr or ""):
            last = tuple(int(v) for v in m.groups())
        if last and last[0] > 0 and last[1] > 0:
            boxes.append(last)  # type: ignore[arg-type]
    return boxes


def detect_content_box(path: str, start: float | None = None, end: float | None = None,
                       n: int = 7, use_cache: bool = True) -> tuple[int, int, int, int] | None:
    """(w, h, x, y) of the real picture if black bars were found, else None. Whole video unless start/end given."""
    ss = st.session_state
    cache = ss.setdefault("_bars_cache", {})
    try:
        stt = Path(path).stat()
        key = f"{path}|{stt.st_mtime_ns}|{stt.st_size}|{start}|{end}|{n}"
    except Exception:
        return None
    if use_cache and key in cache:
        v = cache[key]
        return tuple(v) if v else None  # type: ignore[return-value]
    result = None
    try:
        W, H = _oriented_dims(path)
        if start is None or end is None:
            dur = float(probe_video(path).get("duration") or 0.0)
            s0, e0 = 0.0, max(0.0, dur - 1.0)
            fracs = [0.08 + 0.84 * i / max(1, n - 1) for i in range(n)]
            times = [s0 + (e0 - s0) * f for f in fracs]
        else:
            span = max(0.2, float(end) - float(start) - 0.8)
            times = [float(start) + span * (0.05 + 0.9 * i / max(1, n - 1)) for i in range(n)]
        boxes = _cropdetect_boxes(path, times)
        if W > 0 and H > 0 and len(boxes) >= max(2, n // 2):
            x0 = min(b[2] for b in boxes)
            y0 = min(b[3] for b in boxes)
            x1 = max(b[2] + b[0] for b in boxes)
            y1 = max(b[3] + b[1] for b in boxes)
            x0, y0, x1, y1 = max(0, x0), max(0, y0), min(W, x1), min(H, y1)
            w, h = (x1 - x0) - ((x1 - x0) % 2), (y1 - y0) - ((y1 - y0) % 2)
            big_enough = w >= 0.30 * W and h >= 0.30 * H
            has_bars = (W - w) / W >= BARS_MIN_FRAC or (H - h) / H >= BARS_MIN_FRAC
            if big_enough and has_bars:
                result = (int(w), int(h), int(x0), int(y0))
    except Exception:
        result = None
    cache[key] = list(result) if result else None
    return result


def output_has_black_bars(path: str, thr: float = BARS_QA_FRAC) -> bool:
    """Look at a finished clip: is there still black on a side?"""
    info = probe_video(path)
    W, H, dur = int(info.get("width") or 0), int(info.get("height") or 0), float(info.get("duration") or 0.0)
    if W <= 0 or H <= 0 or dur <= 0.5:
        return False
    boxes = _cropdetect_boxes(path, [dur * f for f in (0.2, 0.5, 0.8)], win=min(0.8, dur / 4))
    if len(boxes) < 2:
        return False
    x0, y0 = min(b[2] for b in boxes), min(b[3] for b in boxes)
    x1, y1 = max(b[2] + b[0] for b in boxes), max(b[3] + b[1] for b in boxes)
    return max(x0 / W, (W - x1) / W, y0 / H, (H - y1) / H) >= thr


def clean_fit_mode(fit_mode: str, cw: int, ch: int, out_w: int, out_h: int) -> str:
    """Pick the fit that never shows black bars and never stretches the picture."""
    try:
        ca, tgt = cw / float(ch), out_w / float(out_h)
        ratio = max(ca, tgt) / min(ca, tgt)
    except Exception:
        return fit_mode
    if fit_mode in (SMART_CROP, MANUAL_CROP, AUTO_ZOOM):
        return fit_mode                       # these always fill the frame; the reframe engine decides on any fallback
    if ratio <= 1.15:                       # picture already (almost) the target shape: fill it, tiny crop
        return SMART_FIT if fit_mode == SMART_FIT else FILL_FIT
    if fit_mode in ("Letterbox Fit", "Fit All (Pure Full Frame)"):   # these would add black bars or stretch
        return AMBIENT_FIT
    return fit_mode


def _reframe_stage(in_label: str, out_label: str, out_w: int, out_h: int, aspect: str, fit_mode: str,
                   source: str, start: float, end: float, cw: int, ch: int, box=None) -> tuple[str, dict]:
    """Smart / manual crop stage. Falls back to the blurred-background fit when cropping would hide the subject."""
    plan = plan_reframe(source, start, end, cw, ch, out_w, out_h, box=box, mode=fit_mode)
    if plan.get("mode") == "blur":
        return (build_frame_stage_filter(in_label, out_w, out_h, aspect, out_label, fit_mode=AMBIENT_FIT),
                {"fit": AMBIENT_FIT, "reframe_note": plan.get("note", ""), "plan": plan})
    return (build_frame_stage_filter(in_label, out_w, out_h, aspect, out_label, fit_mode=fit_mode, reframe=plan),
            {"fit": fit_mode, "reframe_note": plan.get("note", ""), "plan": plan})


def build_clean_frame_stage(in_label: str, out_label: str, out_w: int, out_h: int, aspect: str, fit_mode: str,
                            source: str, start: float, end: float, src_w: int, src_h: int,
                            box="auto", fit_override: str | None = None) -> tuple[str, dict]:
    """Frame stage that first trims black bars (if any) and then reshapes. Returns (filter, info)."""
    if fit_override:
        fit_mode = fit_override
    if fit_mode == FULL_SCREEN:      # skip bar trimming too: the whole frame must stay
        return (build_frame_stage_filter(in_label, out_w, out_h, aspect, out_label, fit_mode=fit_mode),
                {"box": None, "fit": fit_mode, "src": (src_w, src_h)})
    smart = fit_mode in (SMART_CROP, MANUAL_CROP, AUTO_ZOOM) and aspect != "Keep original"
    if not auto_clean_enabled() or aspect == "Keep original":
        if smart:
            stage, rinfo = _reframe_stage(in_label, out_label, out_w, out_h, aspect, fit_mode, source, start, end,
                                          int(src_w or 0), int(src_h or 0))
            return stage, {"box": None, "src": (src_w, src_h), **rinfo}
        focus = motion_focus_x(source, start, end) if fit_mode == SMART_FIT else None
        return (build_frame_stage_filter(in_label, out_w, out_h, aspect, out_label, fit_mode=fit_mode, crop_x_frac=focus),
                {"box": None, "fit": fit_mode, "src": (src_w, src_h)})
    if box == "auto":
        box = detect_content_box(source)
    cw, ch = (box[0], box[1]) if box else (int(src_w or 0) or 1, int(src_h or 0) or 1)
    fit_use = clean_fit_mode(fit_mode, cw, ch, out_w, out_h)
    pre, lab = "", in_label
    if box:
        pre = f"[{in_label}]crop={box[0]}:{box[1]}:{box[2]}:{box[3]},setsar=1[{out_label}_trim];"
        lab = f"{out_label}_trim"
    if fit_use in (SMART_CROP, MANUAL_CROP, AUTO_ZOOM):
        stage, rinfo = _reframe_stage(lab, out_label, out_w, out_h, aspect, fit_use, source, start, end, cw, ch, box=box)
        return pre + stage, {"box": box, "src": (src_w, src_h), **rinfo}
    focus = motion_focus_x(source, start, end, box=box) if fit_use == SMART_FIT else None
    stage = pre + build_frame_stage_filter(lab, out_w, out_h, aspect, out_label, fit_mode=fit_use, crop_x_frac=focus)
    return stage, {"box": box, "fit": fit_use, "src": (src_w, src_h)}


# ----------------------------- FRESH START: NEW JOB, RE-CLIP CLEAN, REMOVE LOGO -----------------
# Nothing from the last job should decide the next one. These tools wipe exactly what belongs to a job
# (videos, clips, used spots, brief, hooks, notes, voiceover, music, logo, watermark text, names).
# Your look & style choices (fonts, colours, caption look) are kept on purpose.
JOB_KEY_PREFIXES = (
    "clip_srt_upload_", "clip_cap_kind_", "yt_area_", "ig_area_", "fb_area_", "x_area_", "capopt_", "ce_", "pro_",
    "watch_", "ed_", "imp_clips_", "apply_clip_srt_", "drive_", "wf_video_up", "wf_brief_files", "wf_extract_brief_files",
    "s6_voiceover_up", "s7_target", "s5_burn_target_sel", "qa_platform", "sec4_batch_caption_style",
)
CLIP_WIDGET_PREFIXES = (
    "clip_srt_upload_", "clip_cap_kind_", "yt_area_", "ig_area_", "fb_area_", "x_area_", "capopt_", "ce_", "pro_",
    "watch_", "apply_clip_srt_",
)
_JOB_UPLOADER_RE = re.compile(r"_(srt_up|music_up)$")
_LOGO_UPLOADER_RE = re.compile(r"_logo_up$")
_TEXT_WIDGET_RE = re.compile(r"^[a-z]+_(wm_on|wm_text|wm_at|guest|show|ig|xh|sfw_extra)$")
_HOOK_WIDGET_RE = re.compile(r"^[a-z]+_(hook_custom|hook_sel)$")
TEXT_STATE_KEYS = ("wm_text_enabled", "wm_text", "cp_guest", "cp_show", "cp_ig_handle", "cp_x_handle", "sfw_extra_words")


def _job_defaults() -> dict:
    return {
        "project_name": "My campaign", "brief": "", "brief_analysis": None, "campaign_feedback": None,
        "go_ahead_clips": False, "used_clip_windows": [], "offered_clip_windows": [], "mix_used_windows": {},
        "mix_offered_windows": {}, "mix_signatures": [], "source_videos": [], "active_video_idx": 0,
        "source_video": None, "video_name": None, "video_info": None, "broken_parts": [], "transcript": None,
        "full_srt_path": None, "full_srt_name": None, "full_srt_cues": [], "auto_candidates": [], "clips": [],
        "voiceover_audio_path": None, "voiceover_audio_name": None, "voiceover_script_text": "",
        "caption_instructions": "", "custom_hook_fallback": "", "force_custom_hook": False,
        "pending_hook_banner_scope": None, "drive_parts": [], "cap_opt_msgs": [],
        "hook_by_source": {}, "text_owner_id": None, "ledger_ignored_clips": [], "plan_report": None,
        "plan_exhausted_for": None,
    }


def _purge_widget_keys(prefixes=(), regexes=()) -> None:
    ss = st.session_state
    for k in list(ss.keys()):
        ks = str(k)
        if (prefixes and ks.startswith(tuple(prefixes))) or any(r.search(ks) for r in regexes):
            try:
                del ss[k]
            except Exception:
                pass


def _reset_text_state() -> None:
    ss = st.session_state
    for k in TEXT_STATE_KEYS:
        ss[k] = PRESET_DEFAULTS.get(k, "")
    _purge_widget_keys(regexes=(_TEXT_WIDGET_RE,))


def _cb_remove_logo() -> None:
    """Take the logo out of the app so it is NOT put on the next clips."""
    ss = st.session_state
    old = ss.get("logo_path")
    ss["logo_path"] = None
    ss["logo_name"] = None
    _purge_widget_keys(regexes=(_LOGO_UPLOADER_RE,))
    ss.pop("ed_add_logo", None)
    try:
        if old and Path(old).exists():
            Path(old).unlink(missing_ok=True)
    except Exception:
        pass
    try:
        save_workspace_state(checkpoint_label="logo_removed")
    except Exception:
        pass
    ss["nj_msg"] = ("success", "Logo removed. New clips will not get a logo. Clips that already have one keep it until you use "
                               "**Take logo off all clips** (or the clip editor).")


def _cb_clear_text() -> None:
    """Forget the watermark text and the show / guest / handle names."""
    _reset_text_state()
    try:
        save_workspace_state(checkpoint_label="text_cleared")
    except Exception:
        pass
    st.session_state["nj_msg"] = ("success", "Watermark text, show name, guest and handles cleared.")


def _cb_reclip_fresh() -> None:
    """Same video(s), brand-new round of clips: forget clips and the spots already used."""
    ss = st.session_state
    for cl in ss.get("clips") or []:
        for k_f in ("path", "srt_path", "ass_path", "external_srt_path", "clean_path", "pro_orig_path"):
            fp = cl.get(k_f)
            if fp:
                try:
                    Path(fp).unlink(missing_ok=True)
                except Exception:
                    pass
    ss["clips"] = []
    slots = []
    for s in ss.get("source_videos") or []:
        s = dict(s)
        s["used_clip_windows"], s["offered_clip_windows"], s["auto_candidates"] = [], [], []
        slots.append(s)
    ss["source_videos"] = slots
    ss["mix_used_windows"], ss["mix_offered_windows"], ss["mix_signatures"] = {}, {}, []
    ss["ledger_ignored_clips"], ss["plan_report"], ss["plan_exhausted_for"] = [], None, None
    ss["go_ahead_clips"] = False
    ss["pending_hook_banner_scope"] = None
    if ss.get("nj_clear_rules", True):
        cr_clear_effects()
    sync_active_video_to_legacy_keys()
    _purge_widget_keys(prefixes=CLIP_WIDGET_PREFIXES)
    try:
        save_workspace_state(checkpoint_label="reclip_fresh")
    except Exception:
        pass
    ss["nj_msg"] = ("success", "Fresh start on the same video(s): old clips and 'already used' spots are gone. Extract again.")


def _cb_new_job() -> None:
    """Start a completely new job. The old job stays in Saved Work unless 'delete old files' is ticked."""
    ss = st.session_state
    keep_logo, keep_text = bool(ss.get("nj_keep_logo")), bool(ss.get("nj_keep_text"))
    keep_music, delete_old = bool(ss.get("nj_keep_music")), bool(ss.get("nj_delete_old"))
    old_key = ss.get("workspace_key")
    had_work = bool(ss.get("source_videos") or ss.get("clips") or str(ss.get("brief") or "").strip())
    if had_work and not delete_old:
        try:
            sync_legacy_keys_to_active_video()
            save_workspace_state(checkpoint_label="finished_job")
        except Exception:
            pass
    ss["_sources_cleared"] = True
    for k, v in _job_defaults().items():
        ss[k] = v
    if not keep_logo:
        ss["logo_path"], ss["logo_name"], ss["brand_name"] = None, None, ""
        _purge_widget_keys(regexes=(_LOGO_UPLOADER_RE,))
    if not keep_text:
        _reset_text_state()
    if not keep_music:
        ss["music_path"], ss["music_name"] = None, None
    for _ok, _ov in OPT_DEFAULTS.items():
        ss[_ok] = _ov
    cr_clear_effects(full=True)   # campaign rules never carry into the next job
    _purge_widget_keys(prefixes=JOB_KEY_PREFIXES, regexes=(_JOB_UPLOADER_RE, _HOOK_WIDGET_RE))
    new_key = "session_" + uuid.uuid4().hex[:12]
    ss["workspace_key"] = new_key
    workspace_dir(new_key)
    ss["last_saved_at"] = None
    ss["_autosave_sig"] = None
    ss["workspace_loaded_once"] = True
    try:
        st.query_params["ws"] = new_key
    except Exception:
        pass
    if delete_old and old_key and old_key != new_key:
        try:
            shutil.rmtree(workspace_dir(old_key), ignore_errors=True)
        except Exception:
            pass
    ss["nav_page_radio"] = "Campaign & Auto-Clipper"
    ss["nj_msg"] = ("success", "New job ready. Nothing from the last job is carried over."
                               + (" The old job was deleted." if delete_old else " The old job is saved under Saved Work."))


def remove_logo_from_clip(cl: dict) -> tuple[dict, str]:
    """Rebuild a clip from its clean copy without the logo (hook and subtitles stay)."""
    clean = cl.get("clean_path")
    if not (clean and Path(clean).exists()):
        return cl, "No clean copy for this clip, so the logo can't be lifted off. Render it again with no logo."
    meta = cl.get("meta") or {}
    try:
        info = probe_video(clean)
        dur, w, h = float(info.get("duration") or 10.0), int(info.get("width") or 720), int(info.get("height") or 1280)
    except Exception as exc:
        return cl, f"Could not read the clean copy: {exc}"
    cues = None
    if meta.get("subtitles_burned_en"):
        try:
            cues = _auto_cues_for_clip(cl, dur, w, h)
        except Exception:
            cues = None
    vo = st.session_state.get("voiceover_audio_path")
    rec, msg = compose_clip_from_base(cl, str(meta.get("hook") or ""), 8.0, cues, False,
                                      bool(vo and Path(vo).exists()))
    if rec is not cl:
        m = dict(rec.get("meta") or {})
        m["logo_applied_post_render"] = False
        m["logo_applied"] = False
        rec["meta"] = m
    return rec, msg


def render_new_job_panel() -> None:
    ss = st.session_state
    msg = ss.pop("nj_msg", None)
    if msg:
        (st.success if msg[0] == "success" else st.warning)(msg[1])
    has_work = bool(ss.get("source_videos") or ss.get("clips"))
    leftover = bool(ss.get("clips") and not ss.get("source_videos"))
    with st.expander("🆕 Start fresh · re-clip clean · remove logo & watermark text", expanded=leftover):
        if leftover:
            st.info("There are clips here from an earlier job but no source video. Start a new job to clear them.")
        st.markdown("**🆕 Start a brand-new job**")
        st.caption("Clears the videos, clips, used spots, brief, hooks, notes, voiceover, music, logo, watermark text and names, "
                   "so nothing from the last job decides the next one. Your look & style settings stay. "
                   "The old job is saved under **Saved Work** unless you tick delete.")
        k1, k2, k3, k4 = st.columns(4)
        with k1:
            st.checkbox("Keep my logo", key="nj_keep_logo")
        with k2:
            st.checkbox("Keep watermark text & names", key="nj_keep_text")
        with k3:
            st.checkbox("Keep my music track", key="nj_keep_music")
        with k4:
            st.checkbox("Delete the old job's files", key="nj_delete_old")
        st.button("🆕 Start new job", type="primary", key="nj_new_job_btn", on_click=_cb_new_job, width="stretch")

        st.divider()
        st.markdown("**🔄 Re-clip the same video(s) from scratch**")
        st.caption("Keeps your video(s) but throws away the clips and the 'already used' spots, so this round is not affected by the last one.")
        st.checkbox("Also clear campaign rules (mute, language, hashtags, length) so they do not carry over", value=True, key="nj_clear_rules")
        st.button("🔄 Re-clip fresh", key="nj_reclip_btn", on_click=_cb_reclip_fresh, disabled=not has_work, width="stretch")

        st.divider()
        st.markdown("**🏷️ Logo & watermark text**")
        logo_ok = bool(ss.get("logo_path") and Path(ss["logo_path"]).exists())
        wm_now = _wm_clean_text() if ss.get("wm_text_enabled") else ""
        st.caption(f"Logo: **{ss.get('logo_name') or ('on' if logo_ok else 'none')}** · Watermark text: **{wm_now or 'none'}** · "
                   f"Show: **{ss.get('cp_show') or 'none'}** · IG: **{ss.get('cp_ig_handle') or 'none'}** · X: **{ss.get('cp_x_handle') or 'none'}**")
        r1, r2, r3 = st.columns(3)
        with r1:
            st.button("🗑️ Remove logo", key="nj_rm_logo_btn", on_click=_cb_remove_logo, disabled=not logo_ok, width="stretch")
        with r2:
            st.button("🧽 Clear watermark text & names", key="nj_clear_text_btn", on_click=_cb_clear_text, width="stretch")
        with r3:
            clips = ss.get("clips") or []
            if st.button("🏷️❌ Take logo off all clips", key="nj_unlogo_all_btn", disabled=not clips, width="stretch"):
                done, skipped = 0, 0
                with st.spinner("Lifting the logo off your clips..."):
                    for i, cl in enumerate(list(ss["clips"])):
                        rec, _m = remove_logo_from_clip(cl)
                        if rec is cl:
                            skipped += 1
                        else:
                            ss["clips"][i] = rec
                            done += 1
                try:
                    save_workspace_state(checkpoint_label="logo_lifted_all")
                except Exception:
                    pass
                _purge_widget_keys(prefixes=CLIP_WIDGET_PREFIXES)
                ss["nj_msg"] = ("success" if done else "warning",
                                f"Logo taken off {done} clip(s)." + (f" {skipped} had no clean copy (render those again)." if skipped else ""))
                st.rerun()
        st.caption("Taking the logo off rebuilds the clip from its clean copy: hook and subtitles stay, "
                   "but music or a text watermark added afterwards must be added again.")


# ----------------------------- GOOGLE DRIVE IMPORT: LINK -> VIDEO (auto-shrink big files) --------
# Paste a Google Drive share link ("Anyone with the link"). The app downloads the video.
#   * 2 GB or smaller  -> loaded as a normal source video.
#   * bigger than 2 GB -> either compressed to under 800 MB, or cut into 5+ parts (each under 800 MB).
DRIVE_BIG_MB = 2048          # above this size the video is shrunk / cut
DRIVE_TARGET_MB = 800        # every result is kept under this size
DRIVE_MIN_PARTS = 5
DRIVE_MODE_COMPRESS = "🗜️ Compress it to under 800 MB"
DRIVE_MODE_SPLIT = "✂️ Cut it into 5 parts (each under 800 MB)"


def drive_file_id(link: str) -> tuple[str | None, str]:
    """Pull the file id out of a Google Drive link. Returns (file_id, problem_text)."""
    from urllib.parse import urlparse
    link = (link or "").strip()
    if not link:
        return None, "Paste a Google Drive link first."
    host = urlparse(link if "://" in link else "https://" + link).netloc.lower()
    if not (host.endswith("drive.google.com") or host.endswith("docs.google.com") or host.endswith("drive.usercontent.google.com")):
        return None, "That is not a Google Drive link. This box only accepts drive.google.com links."
    if "/folders/" in link:
        return None, "That link is a whole folder. Open the video itself in Drive, tap Share, and paste that video's link."
    for pat in (r"/file/d/([A-Za-z0-9_-]{10,})", r"/d/([A-Za-z0-9_-]{10,})", r"[?&]id=([A-Za-z0-9_-]{10,})"):
        m = re.search(pat, link)
        if m:
            return m.group(1), ""
    return None, "Could not find the file id in that link. Use the Share link of the video (it looks like drive.google.com/file/d/.../view)."


def _drive_filename(headers, fallback: str) -> str:
    from urllib.parse import unquote
    cd = headers.get("content-disposition", "") or ""
    name = ""
    m = re.search(r"filename\*=UTF-8''([^;]+)", cd, re.I)
    if m:
        name = unquote(m.group(1))
    else:
        m = re.search(r'filename="?([^";]+)"?', cd, re.I)
        if m:
            name = m.group(1)
    name = Path(name.strip()).name
    return name or fallback


DRIVE_DOWNLOAD_URLS = ["https://drive.usercontent.google.com/download", "https://drive.google.com/uc"]
_DRIVE_HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"}


def _drive_next_request(page: str, base_url: str):
    """Google shows a 'can't scan for viruses' page for big files. Find the real download request inside it."""
    from urllib.parse import urljoin
    form = re.search(r'<form[^>]+action="([^"]+)"', page)
    if form:
        params: dict = {}
        for tag in re.findall(r"<input[^>]*>", page):
            if re.search(r'type=["\']hidden["\']', tag):
                n = re.search(r'name=["\']([^"\']+)["\']', tag)
                v = re.search(r'value=["\']([^"\']*)["\']', tag)
                if n:
                    params[n.group(1)] = html.unescape(v.group(1)) if v else ""
        return urljoin(base_url, html.unescape(form.group(1))), params
    link = re.search(r'href="(/uc\?[^"]*export=download[^"]*confirm=[^"]+)"', page)
    if link:
        return urljoin(base_url, html.unescape(link.group(1))), {}
    return None


def _drive_snip(page: str) -> str:
    t = re.search(r"<title>(.*?)</title>", page, re.S | re.I)
    body = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", page, flags=re.S | re.I)
    body = html.unescape(re.sub(r"<[^>]+>", " ", body))
    body = re.sub(r"\s+", " ", body).strip()
    head = (html.unescape(t.group(1)).strip() + " - ") if t else ""
    return (head + body)[:170]


def drive_download(file_id: str, dest_dir: Path, progress_cb=None) -> tuple[Path, str]:
    """Download a public Google Drive file to dest_dir. Returns (saved_path, original_file_name)."""
    import requests
    sess = requests.Session()
    sess.headers.update(_DRIVE_HEADERS)
    resp = None
    problems: set[str] = set()
    diag: list[str] = []
    for base in DRIVE_DOWNLOAD_URLS:
        url, params = base, {"id": file_id, "export": "download", "confirm": "t"}
        for _hop in range(4):
            try:
                r = sess.get(url, params=params, stream=True, timeout=(20, 120), allow_redirects=True)
            except requests.RequestException as exc:
                problems.add("network")
                diag.append(f"{base.split('//')[-1][:32]}: {type(exc).__name__}")
                break
            if r.status_code in (401, 403, 404):
                diag.append(f"{base.split('//')[-1][:32]}: HTTP {r.status_code}")
                r.close()
                problems.add("denied")
                break
            if r.status_code >= 400:
                diag.append(f"{base.split('//')[-1][:32]}: HTTP {r.status_code}")
                r.close()
                problems.add("other")
                break
            if "text/html" not in (r.headers.get("content-type") or "").lower():
                resp = r
                break
            page = r.content[:800000].decode("utf-8", "ignore")
            final_url = r.url
            r.close()
            nxt = _drive_next_request(page, final_url)
            if nxt:
                url, params = nxt
                continue
            low = page.lower()
            diag.append(f"{base.split('//')[-1][:32]}: Google page says \"{_drive_snip(page)}\"")
            if "too many users have viewed or downloaded" in low:
                problems.add("quota")
            elif "accounts.google.com" in final_url or "sign in" in low[:6000]:
                problems.add("denied")
            else:
                problems.add("other")
            break
        if resp is not None:
            break
    if resp is None:
        try:
            import gdown  # optional second method; used only if installed
            tmp_dir = dest_dir / f"gd_{uuid.uuid4().hex[:8]}"
            tmp_dir.mkdir(parents=True, exist_ok=True)
            got = gdown.download(id=file_id, output=str(tmp_dir) + os.sep, quiet=True)
            if got and Path(got).exists() and Path(got).stat().st_size > 0:
                ext = Path(got).suffix.lower() if Path(got).suffix.lower() in VIDEO_EXTS else ".mp4"
                final = dest_dir / f"drive_{uuid.uuid4().hex[:10]}{ext}"
                shutil.move(str(got), str(final))
                shutil.rmtree(tmp_dir, ignore_errors=True)
                return final, Path(got).name
            shutil.rmtree(tmp_dir, ignore_errors=True)
            diag.append("gdown: no file returned")
        except ImportError:
            pass
        except Exception as exc:
            diag.append(f"gdown: {str(exc)[:120]}")
        more = (" Details: " + " | ".join(diag)) if diag else ""
        if "denied" in problems:
            raise RuntimeError("Google Drive will not give this file to the app. Open the video in Drive, tap Share, set General access to "
                               "'Anyone with the link' (Viewer), and paste that link again." + more)
        if "quota" in problems:
            raise RuntimeError("Google Drive is limiting downloads of this file right now (it says too many people downloaded it). "
                               "Wait a while, or make a copy in your own Drive and share the copy." + more)
        if "network" in problems:
            raise RuntimeError("Could not reach Google Drive. Check the connection and try again." + more)
        raise RuntimeError("Google Drive did not hand over a video for this link. Check that it points to a video file shared with 'Anyone with the link'." + more)

    total = int(resp.headers.get("content-length") or 0)
    fname = _drive_filename(resp.headers, f"drive_{file_id[:8]}.mp4")
    ext = Path(fname).suffix.lower()
    if ext not in VIDEO_EXTS:
        ext = ".mp4"
    dest_dir.mkdir(parents=True, exist_ok=True)
    avail = free_disk_mb(dest_dir)
    if total and avail >= 0 and total / 1048576.0 > avail - 300:
        resp.close()
        raise RuntimeError(f"Not enough free space ({avail:.0f} MB) to download {total / 1048576.0:.0f} MB.")
    out = dest_dir / f"drive_{uuid.uuid4().hex[:10]}{ext}"
    written = 0
    try:
        with out.open("wb") as fh:
            for chunk in resp.iter_content(chunk_size=8 * 1024 * 1024):
                if not chunk:
                    continue
                fh.write(chunk)
                written += len(chunk)
                if progress_cb:
                    progress_cb(written, total)
    except Exception:
        out.unlink(missing_ok=True)
        raise
    finally:
        resp.close()
    if written == 0:
        out.unlink(missing_ok=True)
        raise RuntimeError("The download came back empty.")
    return out, fname


def _ffmpeg_progress(cmd: list[str], duration: float, cb=None) -> None:
    """Run ffmpeg and report 0..1 progress. cmd[0] must be 'ffmpeg'."""
    with tempfile.TemporaryFile() as errf:
        proc = subprocess.Popen(["ffmpeg", "-nostdin", "-nostats", "-progress", "pipe:1"] + cmd[1:],
                                stdout=subprocess.PIPE, stderr=errf, text=True)
        try:
            for line in proc.stdout:
                if line.startswith(("out_time_us=", "out_time_ms=")):
                    try:
                        t = float(line.split("=", 1)[1]) / 1_000_000.0
                    except ValueError:
                        continue
                    if cb:
                        cb(max(0.0, min(1.0, t / max(duration, 0.1))))
            proc.wait()
        except BaseException:
            proc.kill()
            raise
        if proc.returncode != 0:
            errf.seek(0)
            raise RuntimeError("FFmpeg failed: " + errf.read().decode("utf-8", "ignore")[-1000:])


def compress_video_to_mb(src: str | Path, out_path: str | Path, limit_mb: float = DRIVE_TARGET_MB,
                         progress_cb=None, start: float | None = None, length: float | None = None) -> Path:
    """Re-encode so the file is at most limit_mb. Lowers resolution only as far as the size needs."""
    src, out_path = Path(src), Path(out_path)
    info = probe_video(str(src))
    dur = max(1.0, float(length if length else info["duration"]))
    audio_k = 96 if info.get("has_audio") else 0
    short_side = min(int(info.get("width") or 0), int(info.get("height") or 0)) or 1080
    last_err = ""
    for factor in (0.88, 0.70):
        v_k = int(limit_mb * factor * 8388.608 / dur - audio_k)
        if v_k < 120:
            raise RuntimeError("This video is too long to fit under the size limit in one file. Use the 'cut into parts' option instead.")
        cap = 480 if v_k < 600 else 720 if v_k < 1500 else 1080 if v_k < 4000 else 0
        vf: list[str] = []
        if cap and short_side > cap:
            vf = ["-vf", f"scale=w='if(gt(iw,ih),-2,{cap})':h='if(gt(iw,ih),{cap},-2)'"]
        cmd = ["ffmpeg", "-y"]
        if start is not None:
            cmd += ["-ss", str(start)]
        cmd += ["-i", str(src)]
        if length is not None:
            cmd += ["-t", str(length)]
        cmd += vf + ["-c:v", "libx264", "-preset", "veryfast", "-b:v", f"{v_k}k", "-maxrate", f"{int(v_k * 1.25)}k",
                     "-bufsize", f"{int(v_k * 2.5)}k", "-pix_fmt", "yuv420p"]
        cmd += ["-c:a", "aac", "-b:a", "96k"] if audio_k else ["-an"]
        cmd += ["-movflags", "+faststart", str(out_path)]
        out_path.unlink(missing_ok=True)
        _ffmpeg_progress(cmd, dur, progress_cb)
        if out_path.exists() and out_path.stat().st_size / 1048576.0 <= limit_mb:
            return out_path
        last_err = "result was still too big"
    out_path.unlink(missing_ok=True)
    raise RuntimeError(f"Could not get the video under {limit_mb:.0f} MB ({last_err}).")


def split_video_under_mb(src: str | Path, out_dir: Path, stem: str, limit_mb: float = DRIVE_TARGET_MB,
                         min_parts: int = DRIVE_MIN_PARTS, progress_cb=None) -> list[dict]:
    """Cut into equal-time parts (at least min_parts), each at most limit_mb."""
    src = Path(src)
    info = probe_video(str(src))
    dur = max(1.0, float(info["duration"]))
    size_mb = src.stat().st_size / 1048576.0
    n = max(int(min_parts), int(math.ceil(size_mb / (limit_mb * 0.8))))
    seg = dur / n
    tag = uuid.uuid4().hex[:6]
    stem = safe_name(stem) or "video"
    parts: list[dict] = []
    try:
        for i in range(n):
            start = round(i * seg, 3)
            length = round(seg if i < n - 1 else max(0.5, dur - start), 3)
            out = out_dir / f"{stem}_part{i + 1}of{n}_{tag}.mp4"

            def _cb(frac: float, i=i):
                if progress_cb:
                    progress_cb((i + frac) / n, i + 1, n)

            copied = False
            try:
                _ffmpeg_progress(["ffmpeg", "-y", "-ss", str(start), "-i", str(src), "-t", str(length),
                                  "-c", "copy", "-avoid_negative_ts", "make_zero", "-movflags", "+faststart", str(out)],
                                 length, _cb)
                copied = out.exists() and out.stat().st_size > 0
            except RuntimeError:
                copied = False
            if copied and out.stat().st_size / 1048576.0 > limit_mb:
                big = out.with_name(out.stem + "_big.mp4")
                out.rename(big)
                try:
                    compress_video_to_mb(big, out, limit_mb, _cb)
                finally:
                    big.unlink(missing_ok=True)
            elif not copied:
                out.unlink(missing_ok=True)
                compress_video_to_mb(src, out, limit_mb, _cb, start=start, length=length)
            pinfo = probe_video(str(out))
            parts.append({"part_num": i + 1, "total_parts": n, "name": out.name, "path": str(out), "info": pinfo,
                          "size_mb": round(out.stat().st_size / 1048576.0, 1)})
    except Exception:
        for p in parts:
            Path(p["path"]).unlink(missing_ok=True)
        raise
    return parts


def add_source_video_slot(name: str, path: str | Path) -> bool:
    """Put a video file into the next free source-video slot (same as uploading it). False if all slots are full."""
    ss = st.session_state
    slots = list(ss.get("source_videos") or [])
    if len(slots) >= MAX_SOURCE_VIDEOS:
        return False
    info = probe_video(str(path))
    slots.append(_make_video_slot(name=name, path=str(path), info=info))
    ss["source_videos"] = slots
    ss["active_video_idx"] = len(slots) - 1
    sync_active_video_to_legacy_keys()
    ss["campaign_feedback"] = None
    save_workspace_state(checkpoint_label="drive_video_loaded")
    return True


def _drive_fetch_and_prepare(link: str, mode: str) -> None:
    ss = st.session_state
    fid, problem = drive_file_id(link)
    if not fid:
        st.error(problem)
        return
    if not ffmpeg_ready():
        st.error("FFmpeg is not available, so videos cannot be checked or shrunk.")
        return
    if len(ss.get("source_videos") or []) >= MAX_SOURCE_VIDEOS and mode != DRIVE_MODE_SPLIT:
        st.warning(f"All {MAX_SOURCE_VIDEOS} video slots are full. Remove one first.")
        return
    ws_dir = workspace_dir(ss.get("workspace_key", "default"))
    bar = st.progress(0, text="Connecting to Google Drive...")
    state = {"last": -1}

    def dl_cb(done: int, total: int) -> None:
        pct = int(done * 100 / total) if total else 0
        if pct != state["last"] or not total:
            state["last"] = pct
            bar.progress(min(100, pct), text=f"Downloading from Google Drive: {done / 1048576.0:.0f} MB" + (f" of {total / 1048576.0:.0f} MB" if total else ""))

    path: Path | None = None
    result_path: Path | None = None
    try:
        path, fname = drive_download(fid, ws_dir, dl_cb)
        bar.progress(100, text="Checking the video...")
        info = probe_video(str(path))
        if info["duration"] <= 0 or info["width"] <= 0:
            raise RuntimeError("That file is not a video FFmpeg can read.")
        size_mb = path.stat().st_size / 1048576.0
        stem = Path(fname).stem or "drive_video"
        if size_mb <= DRIVE_BIG_MB:
            result_path = path
            path = None
            if not add_source_video_slot(fname, result_path):
                st.warning(f"All {MAX_SOURCE_VIDEOS} video slots are full. Remove one first.")
                result_path.unlink(missing_ok=True)
                return
            ss["drive_msg"] = ("success", f"Loaded **{fname}** from Google Drive ({size_mb:.0f} MB, no shrinking needed).")
        else:
            avail = free_disk_mb(ws_dir)
            if mode == DRIVE_MODE_SPLIT and avail >= 0 and avail < size_mb * 1.05 + 200:
                raise RuntimeError(f"Not enough free space to cut a {size_mb / 1024:.1f} GB video ({avail:.0f} MB free).")
            if mode == DRIVE_MODE_COMPRESS:
                def c_cb(frac: float) -> None:
                    bar.progress(int(frac * 100), text=f"Compressing {size_mb / 1024:.1f} GB video to under {DRIVE_TARGET_MB} MB: {int(frac * 100)}%")
                out = ws_dir / f"{safe_name(stem)}_compressed_{uuid.uuid4().hex[:6]}.mp4"
                result_path = compress_video_to_mb(path, out, DRIVE_TARGET_MB, c_cb)
                new_mb = result_path.stat().st_size / 1048576.0
                path.unlink(missing_ok=True)
                path = None
                if not add_source_video_slot(stem + "_compressed.mp4", result_path):
                    ss["drive_parts"] = [{"part_num": 1, "total_parts": 1, "name": result_path.name, "path": str(result_path),
                                          "info": probe_video(str(result_path)), "size_mb": round(new_mb, 1)}]
                    ss["drive_msg"] = ("warning", "Compressed, but all video slots are full. Remove one, then load it below.")
                else:
                    ss["drive_msg"] = ("success", f"**{fname}** was {size_mb / 1024:.1f} GB. Compressed to {new_mb:.0f} MB and loaded.")
            else:
                def s_cb(frac: float, i: int, n: int) -> None:
                    bar.progress(int(frac * 100), text=f"Cutting into parts: part {i} of {n}")
                parts = split_video_under_mb(path, ws_dir, stem, DRIVE_TARGET_MB, DRIVE_MIN_PARTS, s_cb)
                path.unlink(missing_ok=True)
                path = None
                ss["drive_parts"] = parts
                ss["drive_msg"] = ("success", f"**{fname}** was {size_mb / 1024:.1f} GB. It is now {len(parts)} parts, each under {DRIVE_TARGET_MB} MB. "
                                              "Pick the part(s) to load below.")
        bar.empty()
        st.rerun()
    except Exception as exc:
        bar.empty()
        if path is not None:
            path.unlink(missing_ok=True)
        st.error(f"Google Drive video error: {exc}")


def render_drive_import() -> None:
    ss = st.session_state
    with st.expander("☁️ Get a video from Google Drive (paste a link)", expanded=bool(ss.get("drive_parts") or ss.get("drive_msg"))):
        st.caption("Share the video in Drive as **Anyone with the link**, then paste the link here. "
                   f"Videos up to {DRIVE_BIG_MB // 1024} GB load as they are. Bigger ones are shrunk so every file is under {DRIVE_TARGET_MB} MB.")
        msg = ss.pop("drive_msg", None)
        if msg:
            (st.success if msg[0] == "success" else st.warning)(msg[1])
        link = st.text_input("Google Drive video link", key="drive_link", placeholder="https://drive.google.com/file/d/…/view?usp=sharing")
        mode = st.radio(f"If the video is bigger than {DRIVE_BIG_MB // 1024} GB", [DRIVE_MODE_COMPRESS, DRIVE_MODE_SPLIT],
                        key="drive_big_mode", horizontal=True)
        st.caption("Compress keeps it as one video (a bit lower quality). Cut keeps full quality but gives you several parts to load one by one.")
        if st.button("☁️ Get video from Drive", type="primary", key="drive_go", disabled=not (link or "").strip()):
            _drive_fetch_and_prepare(link, mode)

        parts = [p for p in (ss.get("drive_parts") or []) if Path(p["path"]).exists()]
        ss["drive_parts"] = parts
        if parts:
            free_slots = MAX_SOURCE_VIDEOS - len(ss.get("source_videos") or [])
            st.markdown(f"**Parts ready ({len(parts)})** · {free_slots} free video slot(s). Load a part to use it, then come back for the next.")
            for p in parts:
                c1, c2 = st.columns([3, 1.2])
                with c1:
                    st.write(f"**Part {p['part_num']} of {p['total_parts']}** · {fmt_time(p['info'].get('duration', 0))} · {p['size_mb']} MB")
                with c2:
                    if st.button("Load this part", key=f"drive_load_{p['name']}", width="stretch", disabled=free_slots <= 0):
                        try:
                            if add_source_video_slot(p["name"], p["path"]):
                                ss["drive_parts"] = [q for q in parts if q["path"] != p["path"]]
                                st.rerun()
                        except Exception as exc:
                            st.error(f"Could not load part: {exc}")
            if st.button("🗑️ Throw away the remaining parts", key="drive_parts_clear"):
                for p in parts:
                    Path(p["path"]).unlink(missing_ok=True)
                ss["drive_parts"] = []
                st.rerun()


# ----------------------------- CLIP THEATRE: WATCH WITH CAPTIONS --------
# "Watch & Review" is for looking at finished clips (with their captions on the video).
# "Edit & Export" holds every editing tool (zoom, trim, colour, hook, music...).
WATCH_MODE = "▶ Watch & Review"
EDIT_MODE = "✏️ Edit & Export"
VIEWER_EMBED_MAX_MB = 8  # bigger files use Streamlit's own player (still has a CC button)


def _vtt_time(seconds: float) -> str:
    total_ms = max(0, int(round(float(seconds or 0) * 1000.0)))
    h, rem = divmod(total_ms, 3_600_000)
    m, rem = divmod(rem, 60_000)
    s, ms = divmod(rem, 1000)
    return f"{h:02d}:{m:02d}:{s:02d}.{ms:03d}"


def _vtt_from_cues(cues: list) -> str:
    out = ["WEBVTT", ""]
    for a, b, t in cues or []:
        txt = "\n".join(ln.strip() for ln in str(t).splitlines() if ln.strip())
        if txt and float(b) > float(a):
            out += [f"{_vtt_time(a)} --> {_vtt_time(b)}", txt, ""]
    return "\n".join(out)


def _srt_from_cues(cues: list) -> str:
    blocks, n = [], 1
    for a, b, t in cues or []:
        txt = "\n".join(ln.strip() for ln in str(t).splitlines() if ln.strip())
        if txt and float(b) > float(a):
            blocks.append(f"{n}\n{fmt_srt_time(a)} --> {fmt_srt_time(b)}\n{txt}\n")
            n += 1
    return "\n".join(blocks)


def clip_viewer_cues(cl: dict) -> tuple[list, str]:
    """Caption lines for a clip, timed from 00:00 of the clip. Returns (cues, where_they_came_from)."""
    path = cl.get("path") or ""
    try:
        info = probe_video(path)
        dur = float(info.get("duration") or 0.0) or max(1.0, float(cl.get("end", 10)) - float(cl.get("start", 0)))
        w, h = int(info.get("width") or 720), int(info.get("height") or 1280)
    except Exception:
        dur, w, h = max(1.0, float(cl.get("end", 10) or 10) - float(cl.get("start", 0) or 0)), 720, 1280
    for key, label in (("external_srt_path", "your uploaded SRT"), ("srt_path", "the clip's subtitle file")):
        p = cl.get(key)
        if p and Path(p).exists():
            try:
                cues = [(a, min(b, dur), t) for a, b, t in parse_srt_file(p) if a < dur]
                if cues:
                    return cues, label
            except Exception:
                pass
    try:
        cues = [(float(a), float(b), str(t)) for a, b, *rest in [(c[0], c[1], c[2]) for c in _auto_cues_for_clip(cl, dur, w, h)]
                for t in [rest[0]] if float(a) < dur]
        if cues:
            return cues, "the speech transcript"
    except Exception:
        pass
    return [], ""


@st.cache_data(show_spinner=False, max_entries=64)
def _clip_poster_bytes(path: str, mtime: float) -> bytes | None:
    out = Path(tempfile.gettempdir()) / f"cs_poster_{uuid.uuid4().hex}.jpg"
    try:
        for at in ("0.6", "0"):
            res = run_cmd(["ffmpeg", "-y", "-ss", at, "-i", path, "-frames:v", "1",
                           "-vf", "scale=360:-2", "-q:v", "5", str(out)], timeout=40)
            if res.returncode == 0 and out.exists() and out.stat().st_size > 0:
                return out.read_bytes()
    except Exception:
        pass
    finally:
        out.unlink(missing_ok=True)
    return None


@st.cache_data(show_spinner=False, max_entries=2)
def _clip_video_b64(path: str, mtime: float, size: int) -> str:
    return base64.b64encode(Path(path).read_bytes()).decode("ascii")


def _show_image_wide(img) -> None:
    try:
        st.image(img, width="stretch")
    except TypeError:
        st.image(img, use_container_width=True)


def _code_wrapped(text: str) -> None:
    try:
        st.code(text, language=None, wrap_lines=True)
    except TypeError:
        st.code(text, language=None)


def native_video_with_cc(path: str, cues: list | None = None) -> None:
    """Streamlit's own player, with the captions added as a CC track the viewer can switch on/off."""
    if cues:
        try:
            st.video(path, subtitles={"English": _vtt_from_cues(cues).encode("utf-8")})
            return
        except Exception:
            pass
    st.video(path)


_PLAYER_TEMPLATE = r'''<!doctype html><html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<style>
*{box-sizing:border-box}
html,body{margin:0;height:100%;background:transparent;font-family:Inter,system-ui,-apple-system,"Segoe UI",sans-serif;color:#f3f5fb}
button,select{font-family:inherit}
#app{display:flex;gap:14px;height:100%;padding:2px}
.player{flex:1 1 60%;min-width:0;display:flex;flex-direction:column;background:#05070d;border:1px solid #27324a;border-radius:16px;overflow:hidden}
.player:fullscreen{border-radius:0;border:0}
.stage{position:relative;flex:1 1 auto;min-height:0;background:#000;cursor:pointer;overflow:hidden}
video{position:absolute;inset:0;width:100%;height:100%;object-fit:contain;background:#000}
.cap{position:absolute;pointer-events:none;text-align:center;font-weight:800;line-height:1.25;color:#fff;white-space:pre-line;word-break:break-word;display:none}
.cap.pop{color:var(--acc);text-shadow:-2px -2px 0 #000,2px -2px 0 #000,-2px 2px 0 #000,2px 2px 0 #000,0 3px 10px rgba(0,0,0,.7)}
.cap.box span{background:rgba(0,0,0,.82);padding:.1em .45em;border-radius:.3em;-webkit-box-decoration-break:clone;box-decoration-break:clone}
.cap.plain{text-shadow:-2px -2px 0 #000,2px -2px 0 #000,-2px 2px 0 #000,2px 2px 0 #000,0 3px 10px rgba(0,0,0,.7)}
.big{position:absolute;left:50%;top:50%;width:68px;height:68px;margin:-34px 0 0 -34px;border-radius:50%;background:rgba(10,14,28,.62);border:2px solid rgba(255,255,255,.7);color:#fff;font-size:28px;display:flex;align-items:center;justify-content:center;pointer-events:none}
.msg{position:absolute;left:12px;right:12px;top:12px;background:rgba(127,29,29,.92);border-radius:10px;padding:8px 10px;font-size:13px;display:none}
.tag{position:absolute;left:10px;top:10px;background:rgba(16,185,129,.9);color:#032b1f;font-weight:700;font-size:11px;padding:3px 9px;border-radius:999px;pointer-events:none}
.bar{padding:8px 10px 10px;background:#0b1020;border-top:1px solid #1e2742}
.seek{width:100%;margin:0 0 6px;accent-color:#7c83ff;height:18px}
.row{display:flex;flex-wrap:wrap;gap:6px;align-items:center;margin-top:4px}
.row .sp{flex:1}
button,select{background:#161e35;color:#e8ecfb;border:1px solid #2c3858;border-radius:9px;padding:6px 10px;font-size:12.5px;font-weight:600;cursor:pointer;min-height:32px}
button:hover,select:hover{border-color:#7c83ff}
button.pri{background:linear-gradient(120deg,#6d6bff,#8b5cf6);border:0;color:#fff;min-width:44px}
button.on{background:#22d3a6;color:#04231b;border-color:#22d3a6}
.time{font-size:12.5px;color:#aab4d6;font-variant-numeric:tabular-nums;padding:0 4px}
.lbl{font-size:11px;color:#8d9abb;letter-spacing:.04em;text-transform:uppercase;margin-right:2px}
.tx{flex:1 1 40%;min-width:0;display:flex;flex-direction:column;background:#0d1322;border:1px solid #27324a;border-radius:16px;overflow:hidden}
.txh{display:flex;align-items:center;gap:8px;padding:10px 12px;border-bottom:1px solid #1e2742;font-size:13px}
.txh b{font-size:14px}.txh .info{color:#8d9abb;font-size:11.5px;flex:1}
.list{position:relative;flex:1 1 auto;overflow:auto;padding:6px}
.cue{display:flex;gap:10px;padding:8px 9px;border-radius:10px;cursor:pointer;font-size:14px;line-height:1.35;border:1px solid transparent}
.cue:hover{background:#141c33}
.cue.act{background:rgba(124,131,255,.16);border-color:#5a60d6}
.cue .ts{color:#7c83ff;font-weight:700;font-size:12px;min-width:38px;padding-top:2px;font-variant-numeric:tabular-nums}
.empty{padding:16px;color:#9aa7bf;font-size:13.5px;line-height:1.5}
@media (max-width:720px){#app{flex-direction:column}.player{flex:0 0 66%}.tx{flex:1 1 auto}}
</style></head><body>
<div id="app">
 <div class="player" id="player">
  <div class="stage" id="stage">
   <video id="v" playsinline preload="auto" poster="__POSTER__"></video>
   <div class="cap" id="cap"></div>
   <div class="tag" id="tag" style="display:none">Captions already in the video</div>
   <div class="big" id="big">▶</div>
   <div class="msg" id="msg"></div>
  </div>
  <div class="bar">
   <input class="seek" id="seek" type="range" min="0" max="1000" value="0" step="1" aria-label="Seek">
   <div class="row">
    <button id="back" title="Back 5 seconds (Left arrow)">⏪ 5s</button>
    <button id="play" class="pri" title="Play / pause (Space)">▶</button>
    <button id="fwd" title="Forward 5 seconds (Right arrow)">5s ⏩</button>
    <span class="time" id="time">0:00 / 0:00</span>
    <span class="sp"></span>
    <select id="spd" title="Speed"><option value="0.5">0.5×</option><option value="0.75">0.75×</option><option value="1" selected>1×</option><option value="1.25">1.25×</option><option value="1.5">1.5×</option><option value="2">2×</option></select>
    <button id="loop" title="Repeat (L)">🔁</button>
    <button id="mute" title="Sound (M)">🔊</button>
    <button id="fs" title="Full screen (F)">⛶</button>
   </div>
   <div class="row">
    <span class="lbl">Captions</span>
    <button id="cc" title="Show / hide captions (C)">CC</button>
    <button id="smaller" title="Smaller text">A−</button>
    <button id="bigger" title="Bigger text">A+</button>
    <button id="sty" title="Caption style">Box</button>
    <button id="pos" title="Caption position">Bottom</button>
   </div>
  </div>
 </div>
 <div class="tx">
  <div class="txh"><b>💬 Captions</b><span class="info" id="info"></span><button id="copy">Copy</button></div>
  <div class="list" id="list"></div>
 </div>
</div>
<script type="text/plain" id="vdata">__VIDEO__</script>
<script>
(function(){
var CUES = __CUES__;
var BURNED = __BURNED__;
var ACC = "__ACCENT__";
var SRC_LABEL = "__SRC__";
function $(id){return document.getElementById(id);}
var v=$("v"),cap=$("cap"),stage=$("stage"),player=$("player"),list=$("list"),seek=$("seek");
document.documentElement.style.setProperty("--acc",ACC);
var ccOn = (!BURNED) && CUES.length>0, scale=1, styles=["box","pop","plain"], styleNames=["Box","Colour","Outline"], si=__STYLE_IDX__;
var positions=["bottom","middle","top"], posNames=["Bottom","Middle","Top"], pi=0, lastI=-1, rowEls=[], dragging=false;
function fmt(s){s=Math.max(0,s||0);var m=Math.floor(s/60),x=Math.floor(s%60);return m+":"+(x<10?"0":"")+x;}
function showErr(t){var m=$("msg");m.textContent=t;m.style.display="block";}
if(BURNED){$("tag").style.display="block";}

/* ---- load the video (blob = smooth seeking) ---- */
(function(){
  var b64=$("vdata").textContent.trim();
  function useUrl(u){v.src=u;}
  if(!b64){showErr("No video data found.");return;}
  fetch("data:video/mp4;base64,"+b64).then(function(r){return r.blob();}).then(function(b){useUrl(URL.createObjectURL(b));})
  .catch(function(){try{var bin=atob(b64),n=bin.length,u8=new Uint8Array(n);for(var i=0;i<n;i++)u8[i]=bin.charCodeAt(i);useUrl(URL.createObjectURL(new Blob([u8],{type:"video/mp4"})));}catch(e){showErr("Could not load this clip in the player. Use the download button instead.");}});
  $("vdata").textContent="";
})();
v.addEventListener("error",function(){showErr("Your browser could not play this file. Download it and open it in your gallery.");});

/* ---- native caption track (used by iPhone full screen) ---- */
var track=null;
(function(){
  try{
    var lines=["WEBVTT",""];
    function t(x){var h=Math.floor(x/3600),m=Math.floor(x%3600/60),s=(x%60).toFixed(3);return (h<10?"0":"")+h+":"+(m<10?"0":"")+m+":"+(s<10?"0":"")+s;}
    CUES.forEach(function(c){lines.push(t(c[0])+" --> "+t(c[1]));lines.push(c[2]);lines.push("");});
    var tr=document.createElement("track");tr.kind="captions";tr.srclang="en";tr.label="English";
    tr.src=URL.createObjectURL(new Blob([lines.join("\n")],{type:"text/vtt"}));
    v.appendChild(tr);track=tr.track;track.mode="hidden";
  }catch(e){}
})();
v.addEventListener("webkitbeginfullscreen",function(){if(track&&ccOn)track.mode="showing";});
v.addEventListener("webkitendfullscreen",function(){if(track)track.mode="hidden";});

/* ---- caption layout: sits ON the picture, not on the black bars ---- */
function layout(){
  var sw=stage.clientWidth,sh=stage.clientHeight,vw=v.videoWidth||sw,vh=v.videoHeight||sh;
  var k=Math.min(sw/vw,sh/vh),dw=vw*k,dh=vh*k,ox=(sw-dw)/2,oy=(sh-dh)/2;
  cap.style.left=(ox+dw*0.05)+"px";cap.style.width=(dw*0.9)+"px";cap.style.right="auto";
  cap.style.fontSize=Math.max(12,dh*0.042*scale)+"px";
  cap.style.top="auto";cap.style.bottom="auto";cap.style.transform="none";
  var p=positions[pi];
  if(p==="bottom"){cap.style.bottom=(oy+dh*0.09)+"px";}
  else if(p==="top"){cap.style.top=(oy+dh*0.10)+"px";}
  else{cap.style.top=(oy+dh*0.5)+"px";cap.style.transform="translateY(-50%)";}
}
function paintCap(i){
  if(!ccOn||i<0){cap.style.display="none";return;}
  cap.className="cap "+styles[si];
  var sp=document.createElement("span");sp.textContent=CUES[i][2];
  cap.textContent="";cap.appendChild(sp);cap.style.display="block";
}
function findCue(t){
  if(lastI>=0&&t>=CUES[lastI][0]&&t<CUES[lastI][1])return lastI;
  for(var i=0;i<CUES.length;i++){if(t>=CUES[i][0]&&t<CUES[i][1])return i;}
  return -1;
}
function setActiveRow(i){
  rowEls.forEach(function(r,j){r.classList.toggle("act",j===i);});
  if(i>=0&&rowEls[i]&&!list.matches(":hover")){
    var r=rowEls[i];list.scrollTop=r.offsetTop-list.clientHeight/2+r.clientHeight/2;
  }
}
function tick(){
  var t=v.currentTime||0,i=findCue(t);
  if(i!==lastI){lastI=i;paintCap(i);setActiveRow(i);}
  if(!dragging&&v.duration){seek.value=Math.round(t/v.duration*1000);}
  $("time").textContent=fmt(t)+" / "+fmt(v.duration||0);
}
function loop(){tick();if(!v.paused&&!v.ended)requestAnimationFrame(loop);}
v.addEventListener("play",function(){$("play").textContent="⏸";$("big").style.display="none";loop();});
v.addEventListener("pause",function(){$("play").textContent="▶";$("big").style.display="flex";tick();});
v.addEventListener("ended",function(){$("play").textContent="▶";$("big").style.display="flex";});
v.addEventListener("timeupdate",tick);
v.addEventListener("seeked",function(){lastI=-2;tick();});
v.addEventListener("loadedmetadata",function(){layout();tick();});
window.addEventListener("resize",layout);
document.addEventListener("fullscreenchange",function(){setTimeout(layout,60);});
if(window.ResizeObserver){new ResizeObserver(layout).observe(stage);}

/* ---- controls ---- */
function toggle(){if(v.paused||v.ended){var p=v.play();if(p&&p.catch)p.catch(function(){});}else{v.pause();}}
function skip(d){v.currentTime=Math.max(0,Math.min((v.duration||0),(v.currentTime||0)+d));}
function setCC(on){ccOn=on;$("cc").classList.toggle("on",ccOn);lastI=-2;tick();}
function fullscreen(){
  var el=player;
  if(document.fullscreenElement||document.webkitFullscreenElement){(document.exitFullscreen||document.webkitExitFullscreen).call(document);return;}
  var rf=el.requestFullscreen||el.webkitRequestFullscreen;
  if(rf){rf.call(el);}else if(v.webkitEnterFullscreen){v.webkitEnterFullscreen();}
}
stage.addEventListener("click",toggle);
$("play").onclick=toggle;$("back").onclick=function(){skip(-5);};$("fwd").onclick=function(){skip(5);};
$("cc").onclick=function(){setCC(!ccOn);};
$("smaller").onclick=function(){scale=Math.max(0.6,scale-0.15);layout();};
$("bigger").onclick=function(){scale=Math.min(2.2,scale+0.15);layout();};
$("sty").onclick=function(){si=(si+1)%styles.length;$("sty").textContent=styleNames[si];lastI=-2;tick();};
$("pos").onclick=function(){pi=(pi+1)%positions.length;$("pos").textContent=posNames[pi];layout();};
$("spd").onchange=function(){v.playbackRate=parseFloat($("spd").value)||1;};
$("loop").onclick=function(){v.loop=!v.loop;$("loop").classList.toggle("on",v.loop);};
$("mute").onclick=function(){v.muted=!v.muted;$("mute").textContent=v.muted?"🔇":"🔊";};
$("fs").onclick=fullscreen;
seek.addEventListener("input",function(){dragging=true;if(v.duration){v.currentTime=seek.value/1000*v.duration;}});
seek.addEventListener("change",function(){dragging=false;});
document.addEventListener("keydown",function(e){
  var k=e.key;
  if(k===" "||k==="k"){e.preventDefault();toggle();}
  else if(k==="ArrowLeft"){e.preventDefault();skip(e.shiftKey?-1:-5);}
  else if(k==="ArrowRight"){e.preventDefault();skip(e.shiftKey?1:5);}
  else if(k==="c"||k==="C"){setCC(!ccOn);}
  else if(k==="f"||k==="F"){fullscreen();}
  else if(k==="m"||k==="M"){$("mute").click();}
  else if(k==="l"||k==="L"){$("loop").click();}
});

/* ---- transcript list (tap a line to jump there) ---- */
if(!CUES.length){
  var em=document.createElement("div");em.className="empty";
  em.textContent="No caption lines found for this clip yet. Add speech captions or upload an SRT in Edit & Export, then come back here to watch them on the video.";
  list.appendChild(em);$("cc").disabled=true;$("copy").disabled=true;
}else{
  CUES.forEach(function(c,i){
    var r=document.createElement("div");r.className="cue";
    var ts=document.createElement("span");ts.className="ts";ts.textContent=fmt(c[0]);
    var tt=document.createElement("span");tt.textContent=c[2].replace(/\n/g," ");
    r.appendChild(ts);r.appendChild(tt);
    r.onclick=function(){v.currentTime=c[0]+0.02;var p=v.play();if(p&&p.catch)p.catch(function(){});};
    list.appendChild(r);rowEls.push(r);
  });
  $("info").textContent=CUES.length+" line"+(CUES.length>1?"s":"")+(SRC_LABEL?" · from "+SRC_LABEL:"");
}
$("copy").onclick=function(){
  var txt=CUES.map(function(c){return c[2].replace(/\n/g," ");}).join("\n");
  function done(){$("copy").textContent="Copied ✓";setTimeout(function(){$("copy").textContent="Copy";},1500);}
  function fallback(){var ta=document.createElement("textarea");ta.value=txt;document.body.appendChild(ta);ta.select();try{document.execCommand("copy");done();}catch(e){}document.body.removeChild(ta);}
  if(navigator.clipboard&&navigator.clipboard.writeText){navigator.clipboard.writeText(txt).then(done,fallback);}else{fallback();}
};
$("cc").classList.toggle("on",ccOn);$("sty").textContent=styleNames[si];
if(v.loop)$("loop").classList.add("on");
layout();
})();
</script></body></html>'''


def _player_html(video_b64: str, poster_b64: str, cues: list, burned: bool, accent: str,
                 style_idx: int, src_label: str) -> str:
    cues_json = json.dumps([[round(float(a), 3), round(float(b), 3), str(t)] for a, b, t in cues], ensure_ascii=True)
    cues_json = cues_json.replace("</", "<\\/")
    poster = f"data:image/jpeg;base64,{poster_b64}" if poster_b64 else ""
    return (
        _PLAYER_TEMPLATE
        .replace("__POSTER__", poster)
        .replace("__CUES__", cues_json)
        .replace("__BURNED__", "true" if burned else "false")
        .replace("__ACCENT__", re.sub(r"[^#0-9A-Fa-f]", "", accent) or "#FFD700")
        .replace("__STYLE_IDX__", str(int(style_idx)))
        .replace("__SRC__", re.sub(r"[^A-Za-z0-9 '._-]", "", src_label))
        .replace("__VIDEO__", video_b64)
    )


def render_caption_player(cl: dict, height: int = 680) -> tuple[list, str, bool]:
    """Show one clip with its captions on the video. Returns (cues, cue_source, captions_are_burned_in)."""
    path = cl.get("path") or ""
    if not path or not Path(path).exists():
        st.warning("This clip's video file is missing.")
        return [], "", False
    meta = cl.get("meta") or {}
    burned = bool(meta.get("subtitles_burned_en"))
    cues, src_label = clip_viewer_cues(cl)
    p = Path(path)
    size_mb = p.stat().st_size / 1048576.0
    if size_mb <= VIEWER_EMBED_MAX_MB:
        try:
            b64 = _clip_video_b64(str(p), p.stat().st_mtime, p.stat().st_size)
            poster = _clip_poster_bytes(str(p), p.stat().st_mtime)
            accent = ACCENT_HEX.get(str(st.session_state.get("subtitle_accent_colour", "Creator Yellow")), "#FFD700")
            style_idx = 0 if str(st.session_state.get("caption_look", CAPTION_LOOKS[0])).startswith("Black Box") else 1
            components.html(
                _player_html(b64, base64.b64encode(poster).decode("ascii") if poster else "",
                             cues, burned, accent, style_idx, src_label),
                height=int(height), scrolling=False,
            )
            return cues, src_label, burned
        except Exception as exc:
            st.caption(f"Custom player unavailable ({exc}); using the standard player.")
    else:
        st.caption(f"Large clip ({size_mb:.0f} MB): using the standard player. Press the **CC** button on it to show captions.")
    native_video_with_cc(str(p), None if burned else cues)
    return cues, src_label, burned


def _cb_open_watch(clip_idx: int | None = None) -> None:
    ss = st.session_state
    ss["nav_page_radio"] = "Videos Extracted"
    ss["ve_mode"] = WATCH_MODE
    if clip_idx is not None:
        ss["watch_clip_idx"] = int(clip_idx)


def _cb_open_edit(clip_idx: int | None = None) -> None:
    ss = st.session_state
    ss["nav_page_radio"] = "Videos Extracted"
    ss["ve_mode"] = EDIT_MODE
    if clip_idx is not None:
        ss["pro_clip_idx"] = int(clip_idx)
        ss["ce_clip_idx"] = int(clip_idx)


def _cb_pick_watch_clip(clip_idx: int) -> None:
    st.session_state["watch_clip_idx"] = int(clip_idx)


def _cb_goto_page(page_name: str) -> None:
    st.session_state["nav_page_radio"] = page_name


def render_watch_theatre() -> None:
    """Watch mode: every extracted clip, played with its captions. No editing tools in the way."""
    ss = st.session_state
    all_clips = ss.get("clips") or []
    valid = [i for i, c in enumerate(all_clips) if c.get("path") and Path(c["path"]).exists()]
    if not valid:
        st.info("No clips to watch yet. Extract clips with Auto-Clip or Manual Clip, or import clips you made before.")
        b1, b2, b3 = st.columns(3)
        with b1:
            st.button("🚀 Go to Auto-Clip", width="stretch", key="watch_empty_auto", on_click=_cb_goto_page, args=("Campaign & Auto-Clipper",))
        with b2:
            st.button("✂️ Go to Manual Clip", width="stretch", key="watch_empty_manual", on_click=_cb_goto_page, args=("Manual Clipper (Start → End)",))
        with b3:
            st.button("📥 Import my clips", width="stretch", key="watch_empty_import", on_click=_cb_open_edit)
        return

    if ss.get("watch_clip_idx") not in valid:
        ss["watch_clip_idx"] = valid[0]
    total_secs = 0.0
    for i in valid:
        c = all_clips[i]
        total_secs += max(0.0, float(c.get("end", 0) or 0) - float(c.get("start", 0) or 0))
    m1, m2, m3 = st.columns(3)
    m1.metric("Clips ready", len(valid))
    m2.metric("Total watch time", f"{int(total_secs // 60)}m {int(total_secs % 60)}s")
    m3.metric("With captions burned in", sum(1 for i in valid if (all_clips[i].get("meta") or {}).get("subtitles_burned_en")))
    render_clip_audit(valid, all_clips)

    st.radio(
        "Choose a clip to watch", valid, horizontal=True, key="watch_clip_idx",
        format_func=lambda i: f"Clip {i + 1}",
        label_visibility="collapsed",
    )
    idx = int(ss["watch_clip_idx"])
    cl = all_clips[idx]
    meta = cl.get("meta") or {}
    pos_in_valid = valid.index(idx)

    nav_a, nav_b, nav_c = st.columns([1, 3.2, 1])
    with nav_a:
        st.button("◀ Previous", width="stretch", key="watch_prev", disabled=pos_in_valid == 0,
                  on_click=_cb_pick_watch_clip, args=(valid[max(0, pos_in_valid - 1)],))
    with nav_b:
        st.markdown(f"**Clip {idx + 1}: {html.escape(str(cl.get('name', 'Clip')))}**")
    with nav_c:
        st.button("Next ▶", width="stretch", key="watch_next", disabled=pos_in_valid >= len(valid) - 1,
                  on_click=_cb_pick_watch_clip, args=(valid[min(len(valid) - 1, pos_in_valid + 1)],))

    # download + sound come FIRST, so they appear (and work) before the heavy player loads
    render_download_center(idx, "watch")
    with st.container(border=True):
        render_clip_sound_controls(idx, "watch")
    show_player = st.toggle("▶ Show preview player", value=True, key="watch_show_player",
                            help="Switch off for an instant page when you only want to download or change the sound.")
    if show_player:
        cues, cue_src, burned = render_caption_player(cl)
    else:
        cues, cue_src = clip_viewer_cues(cl)
        burned = bool((cl.get("meta") or {}).get("subtitles_burned_en"))

    # status line + actions
    if burned:
        st.success("✅ Captions are burned into this video, so they show on every platform.")
    elif cues:
        st.info(f"💬 You are seeing the captions as a live layer from {cue_src}. They are **not burned into the file yet**.")
    else:
        st.warning("No captions found for this clip yet. Burn in speech captions, or upload an SRT in Edit & Export.")

    dur_clip = max(0.0, float(cl.get("end", 0) or 0) - float(cl.get("start", 0) or 0))
    pills = [f"{dur_clip:.1f}s", str(cl.get("aspect", "")), str(cl.get("resolution", ""))]
    if meta.get("hook"):
        pills.append("Hook: " + str(meta.get("hook"))[:40])
    if meta.get("logo_applied_post_render"):
        pills.append("Logo stamped")
    if meta.get("muted"):
        pills.append("Muted")
    if meta.get("pro_edits"):
        pills.append("Edited: " + ", ".join(meta["pro_edits"])[:40])
    st.markdown("".join(f'<span class="pill">{html.escape(p)}</span>' for p in pills if p), unsafe_allow_html=True)

    a2, a3, a4 = st.columns(3)
    with a2:
        srt_bytes = None
        if cl.get("srt_path") and Path(cl["srt_path"]).exists():
            srt_bytes = Path(cl["srt_path"]).read_bytes()
        elif cues:
            srt_bytes = _srt_from_cues(cues).encode("utf-8")
        st.download_button("📄 Captions (.SRT)", srt_bytes or b"", file_name=f"clip_{idx + 1}.srt",
                           mime="application/x-subrip", key=f"watch_dl_srt_{idx}", width="stretch",
                           disabled=not srt_bytes)
    with a3:
        if st.button("🔥 Burn captions in", width="stretch", key=f"watch_burn_{idx}", disabled=burned,
                     help="Writes the captions permanently into the video file."):
            ext = cl.get("external_srt_path")
            supplied = parse_srt_file(ext) if ext and Path(ext).exists() else None
            with st.spinner("Burning captions into the video..."):
                rec, msg = burn_subtitles_into_clip(
                    clip_rec=cl, transcript=ss.get("transcript"),
                    caption_font_size=int(ss.get("onscreen_caption_size", 32)),
                    subtitle_accent_colour=ss.get("subtitle_accent_colour", "Creator Yellow"),
                    supplied_cues=supplied,
                )
            ss["clips"][idx] = rec
            save_workspace_state(checkpoint_label="watch_burn")
            st.success(msg)
            st.rerun()
    with a4:
        st.button("✏️ Edit this clip", width="stretch", key=f"watch_edit_{idx}", on_click=_cb_open_edit, args=(idx,),
                  help="Zoom, trim, speed, colour, hook, music and more.")

    # copy for posting
    with st.expander("📋 Post captions for this clip (YouTube · Instagram · Facebook · X)", expanded=False):
        ty, ti, tf, tx = st.tabs(["YouTube", "Instagram", "Facebook", "X (Twitter)"])
        for tab, key in ((ty, "youtube"), (ti, "instagram"), (tf, "facebook"), (tx, "x")):
            with tab:
                txt = str(cl.get(key) or (cl.get("caption") if key in ("instagram", "facebook") else "") or "").strip()
                if txt:
                    _code_wrapped(txt)
                else:
                    st.caption("Nothing written yet. Generate captions in **Edit & Export**.")

    render_clip_compare(valid, all_clips)

    # every clip at a glance
    if len(valid) > 1:
        st.divider()
        st.markdown("#### All your clips")
        cols_n = 3
        for row_start in range(0, len(valid), cols_n):
            cols = st.columns(cols_n, gap="medium")
            for col, i in zip(cols, valid[row_start:row_start + cols_n]):
                c = all_clips[i]
                with col:
                    with st.container(border=True):
                        pth = Path(c["path"])
                        poster = _clip_poster_bytes(str(pth), pth.stat().st_mtime)
                        if poster:
                            _show_image_wide(poster)
                        st.markdown(f"**Clip {i + 1}** · {max(0.0, float(c.get('end', 0) or 0) - float(c.get('start', 0) or 0)):.0f}s")
                        first_line = ""
                        try:
                            if c.get("srt_path") and Path(c["srt_path"]).exists():
                                first_line = parse_srt_file(c["srt_path"])[0][2]
                        except Exception:
                            first_line = ""
                        st.caption(first_line[:90] or str(c.get("name", ""))[:90])
                        st.button("▶ Watch", key=f"watch_card_{i}", width="stretch",
                                  on_click=_cb_pick_watch_clip, args=(i,), disabled=(i == idx))


# ----------------------------- DASHBOARD HELPERS (footage map · plan report · clip cards · compare) -----------------------------
def render_footage_map(stats: list[dict], cands: list[dict] | None = None) -> None:
    """One bar per loaded video: red = used by a rendered clip, amber = previewed, green = in the current plan."""
    if not stats:
        return
    plan: dict[str, list] = {}
    for c in cands or []:
        for m in c.get("moments") or []:
            plan.setdefault(m["source"], []).append((float(m["start"]), float(m["end"])))
    rows = []
    for s in stats:
        dur = max(1.0, float(s["duration"]))

        def seg(a: float, b: float, cls: str) -> str:
            return f'<i class="{cls}" style="left:{100.0 * max(0.0, a) / dur:.3f}%;width:{max(0.25, 100.0 * (b - a) / dur):.3f}%"></i>'

        bars = "".join(seg(a, b, "fm-seen") for a, b in s["offered"])
        bars += "".join(seg(a, b, "fm-used") for a, b in s["used"])
        bars += "".join(seg(a, b, "fm-plan") for a, b in _merge_ivs(plan.get(s["path"], [])))
        pct = 100.0 * s["fresh_s"] / max(1.0, s["usable_s"])
        rows.append(
            f'<div class="fm-row"><div class="fm-head"><b>{html.escape(s["name"][:40])}</b>'
            f'<span>{fmt_time(s["duration"])} · <b>{pct:.0f}%</b> unused ({s["fresh_s"]:.0f}s)</span></div>'
            f'<div class="fm-track">{bars}</div></div>'
        )
    st.markdown(
        '<div class="fm-wrap">' + "".join(rows)
        + '<div class="fm-legend"><span><i class="fm-used"></i>Used in a clip</span>'
          '<span><i class="fm-seen"></i>Previewed only</span><span><i class="fm-plan"></i>In the plan below</span>'
          '<span><i class="fm-free"></i>Unused</span></div></div>',
        unsafe_allow_html=True,
    )


def render_plan_report(cands: list[dict], active_count: int) -> None:
    ss = st.session_state
    rep = ss.get("plan_report") or {}
    if rep.get("no_sources"):
        st.error("No usable video is loaded, so there is nothing to clip.")
        return
    asked = int(rep.get("requested_clips") or active_count)
    made = len(cands)
    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Clips planned", f"{made} of {asked}")
    m2.metric("Unused footage left", f"{float(rep.get('fresh_after_s') or 0.0):.0f}s")
    m3.metric("Cuts", "Whole sentences" if any(c.get("cuts") == "sentence-aware" for c in cands) else "Timed")
    m4.metric("Repeat check", "Passed" if made else "—")
    if made < asked:
        if made == 0:
            st.error("There is no unused footage left that fits. Load more video, shorten the clips, or press **Reset Used Spots** to start over.")
        else:
            st.warning(
                f"Only enough **unused** footage for **{made} full-length clip(s)** (you asked for {asked}). "
                "Nothing was repeated to fill the gap. Load more video, lower the clip length or count, "
                "or switch on **Allow reusing used footage**."
            )
    for c in cands:
        if float(c.get("shortfall_s") or 0.0) > 0:
            st.warning(f"**{c.get('title', 'A clip')}** is {float(c['shortfall_s']):.1f}s shorter than asked: that is all the unused footage that was left.")
    if rep.get("no_transcript"):
        st.info("No transcript for: " + ", ".join(str(n) for n in rep["no_transcript"])
                + ". Cuts there follow audio pauses only, and repeated *speech* cannot be detected (repeated time ranges still are). "
                  "Set OPENAI_API_KEY for sentence-aware cuts.")
    if rep.get("repaired_clips"):
        st.caption(f"🛡️ The final duplicate check repaired {rep['repaired_clips']} clip(s) before showing them.")


def render_candidate_table(cands: list[dict]) -> None:
    if len(cands) < 2:
        return
    rows = []
    for i, c in enumerate(cands, 1):
        ms = c.get("moments") or []
        rows.append({
            "Clip": f"#{i}",
            "Length": f"{float(c.get('stitched_duration') or 0):.1f}s",
            "Moments": len(ms),
            "Videos": len(c.get("sources_used") or []),
            "Strength": round(float(c.get("peak_score") or 0.0), 2),
            "Footage": "✅ new" if c.get("unique_footage", True) and not c.get("relaxed") else "♻️ reused/previewed",
            "Opens with": (ms[0].get("text") or "")[:60] if ms else "",
        })
    st.dataframe(rows, hide_index=True, width="stretch")


def render_candidate_card(cand: dict, idx: int, exact_target_sec: float) -> None:
    """A planned clip: badges, every moment with the words spoken, then its own hook / subtitle switches."""
    moments = cand.get("moments") or []
    stitched_sec = round(sum(max(0.1, float(m["end"]) - float(m["start"])) for m in moments), 1)
    title = str(cand.get("title", f"Mix Stitch #{idx + 1}"))
    new_footage = bool(cand.get("unique_footage", True)) and not cand.get("relaxed")
    badges = [
        f'<span class="cs-badge {"ok" if new_footage else "warn"}">{"✅ All-new footage" if new_footage else "♻️ Includes previewed/reused spots"}</span>',
        f'<span class="cs-badge">{stitched_sec:.1f}s of {exact_target_sec:.1f}s asked</span>',
        f'<span class="cs-badge">{len(moments)} moment{"s" if len(moments) != 1 else ""}</span>',
        f'<span class="cs-badge">strength {float(cand.get("peak_score", 0.0)):.2f} · {html.escape(str(cand.get("confidence", "medium")))}</span>',
    ]
    if cand.get("cuts") == "sentence-aware":
        badges.append('<span class="cs-badge ok">✂️ whole-sentence cuts</span>')
    rows = []
    for j, m in enumerate(moments, 1):
        d = float(m["end"]) - float(m["start"])
        said = html.escape((m.get("text") or "")[:140])
        rows.append(
            f'<div class="mrow"><span class="mn">{j}</span><div><b>{html.escape(str(m.get("source_name", ""))[:22])}</b> '
            f'<code>{float(m["start"]):.1f}s – {float(m["end"]):.1f}s</code> <span class="muted">({d:.1f}s)</span>'
            + (f'<div class="said">“{said}”</div>' if said else "") + "</div></div>"
        )
    with st.container(border=True):
        st.markdown(f"**{html.escape(title)}**", unsafe_allow_html=True)
        st.markdown("".join(badges), unsafe_allow_html=True)
        st.markdown("".join(rows), unsafe_allow_html=True)
        for note in cand.get("unique_notes") or []:
            st.caption("🛡️ " + str(note))
        if cand.get("moments_capped"):
            st.caption(f"⚠️ Only {len(moments)} moment(s) fit this clip length (you asked for {cand.get('requested_moments')}).")
        g_hook, g_subs = hook_wanted(), subs_wanted()
        oc1, oc2 = st.columns(2)
        with oc1:
            cand["hook_on"] = bool(st.checkbox("🪝 Hook on this clip", value=g_hook,
                                               key=f"c_hook_on_{cand.get('cid', idx)}_{int(g_hook)}"))
        with oc2:
            cand["subs_on"] = bool(st.checkbox("💬 Subtitles on this clip", value=g_subs,
                                               key=f"c_subs_on_{cand.get('cid', idx)}_{int(g_subs)}"))
        edited_hook = st.text_input(
            f"Hook banner for {title} (edit anytime before stitching)",
            value=own_hook_text() or cand.get("hook", ""),
            max_chars=64,
            key=cand_hook_key(cand, idx),
            disabled=not cand["hook_on"],
        )
        cand["hook"] = edited_hook


def render_clip_audit(valid: list[int], all_clips: list[dict]) -> None:
    """Tell the user plainly whether any footage is repeated across (or inside) finished clips."""
    if not valid:
        return
    res = audit_clip_footage([all_clips[i] for i in valid])
    label = {n: valid[n] for n in range(len(valid))}
    if not (res["shared"] or res["dialogue"] or res["within"]):
        st.success("✅ Repeat check: no footage or dialogue is repeated inside or across these clips.")
        return
    lines = []
    for a, b, sec in res["shared"]:
        lines.append(f"Clip {label[a] + 1} and Clip {label[b] + 1} share {sec:.1f}s of the same footage.")
    for a, b in res["dialogue"]:
        lines.append(f"Clip {label[a] + 1} and Clip {label[b] + 1} contain the same spoken lines.")
    for a in res["within"]:
        lines.append(f"Clip {label[a] + 1} uses an overlapping time range twice.")
    st.warning("⚠️ Repeat check found overlaps (clips made earlier, imported, or with reuse switched on):\n\n- " + "\n- ".join(lines[:12]))


def render_clip_compare(valid: list[int], all_clips: list[dict]) -> None:
    """Pick 2-3 clips and look at them side by side: players, length, structure and shared footage."""
    ss = st.session_state
    if len(valid) < 2:
        return
    with st.expander("🆚 Compare clips side by side", expanded=False):
        pick = st.multiselect("Choose 2 or 3 clips", valid, default=valid[:2], max_selections=3,
                              format_func=lambda i: f"Clip {i + 1}", key="cmp_pick")
        if len(pick) < 2:
            st.caption("Pick at least two clips.")
            return
        load_players = st.toggle("▶ Load video players", value=False, key="cmp_players",
                                 help="Off shows still previews so the page stays fast; switch on to play them.")
        maps = _slot_maps()
        cols = st.columns(len(pick), gap="medium")
        for col, i in zip(cols, pick):
            c = all_clips[i]
            meta = c.get("meta") or {}
            with col:
                with st.container(border=True):
                    pth = Path(c["path"])
                    if load_players:
                        st.video(str(pth))
                    else:
                        poster = _clip_poster_bytes(str(pth), pth.stat().st_mtime)
                        if poster:
                            _show_image_wide(poster)
                    dur = max(0.0, float(c.get("end", 0) or 0) - float(c.get("start", 0) or 0))
                    pieces = clip_footage(c, maps)
                    st.markdown(f"**Clip {i + 1}** · {dur:.1f}s · {c.get('aspect', '')}")
                    st.caption(f"{len(meta.get('moments') or []) or 1} moment(s) · peak {float(meta.get('peak_score') or 0):.2f} · "
                               f"hook: {str(meta.get('hook') or '—')[:40]}")
                    for key, a, b, _t in pieces[:6]:
                        st.caption(f"`{Path(str(key)).name[:18]}` {a:.1f}–{b:.1f}s")
        res = audit_clip_footage([all_clips[i] for i in pick])
        if res["shared"] or res["dialogue"]:
            st.warning("These clips overlap: " + "; ".join(
                [f"{pick[a] + 1}↔{pick[b] + 1} share {s:.1f}s" for a, b, s in res["shared"]]
                + [f"{pick[a] + 1}↔{pick[b] + 1} repeat dialogue" for a, b in res["dialogue"]]))
        else:
            st.success("✅ These clips are made of completely different footage.")


def render_dashboard_strip() -> None:
    """Top-of-page status: what is loaded, what is made, how much footage is still unused."""
    ss = st.session_state
    try:
        stats = footage_stats()
    except Exception:
        stats = []
    usable = sum(s["usable_s"] for s in stats)
    fresh = sum(s["fresh_s"] for s in stats)
    clips_ready = sum(1 for c in (ss.get("clips") or []) if c.get("path") and Path(c["path"]).exists())
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Videos loaded", f"{len(ss.get('source_videos') or [])} / {MAX_SOURCE_VIDEOS}")
    c2.metric("Clips ready", clips_ready)
    c3.metric("Unused footage", f"{100.0 * fresh / usable:.0f}%" if usable else "—",
              help="Share of your loaded video that no clip has used yet.")
    c4.metric("Auto-save", "On" if ss.get("last_saved_at") or ss.get("source_videos") or ss.get("clips") else "Ready")


# ----------------------------- HEADER & NAV -----------------------------
st.markdown(f"""<div class="hero">
<div class="kick">AI VIDEO CLIPPER · AUTO-CLIP · HOOK &amp; SUBTITLE EDITOR · PRO POLISH</div>
<h1>🎬 {APP_NAME}</h1>
<p class="muted">Turn long videos into scroll-stopping vertical clips in minutes. Edit the hook and subtitles even after the clip is made, add music, colour-grade and download.</p>
<span class="pill">Auto-clips from up to {MAX_SOURCE_VIDEOS} videos</span>
<span class="pill">Change or remove hook &amp; subtitles anytime</span>
<span class="pill">Pro editor &amp; music</span>
<span class="pill">Auto-saves your project</span>
<div class="trust"><span>📱 iPhone</span><span>🤖 Android</span><span>🍎 Mac</span><span>🪟 Windows</span><span>✔ No sign-up needed</span></div>
</div>""", unsafe_allow_html=True)
inject_app_meta()
# ----------------------------- NO STALE ON-SCREEN TEXT -----------------------------
_CLIP_TEXT_KEY_RE = re.compile(
    r"^(?:clip_srt_upload_|clip_cap_kind_|yt_area_|ig_area_|fb_area_|x_area_|apply_clip_srt_|watch_|(?:ce|pro)_[a-z_]+?_)(\d+)(?:_|$)")


def sync_on_screen_text() -> None:
    """Call once per run, BEFORE any widget. Each video keeps its own hook; each clip slot gets fresh boxes."""
    ss = st.session_state
    # re-assigning keeps Streamlit from dropping your hook on pages where the box is not shown
    ss["custom_hook_fallback"] = str(ss.get("custom_hook_fallback") or "")

    slots = list(ss.get("source_videos") or [])
    idx = int(ss.get("active_video_idx", 0) or 0)
    now = slots[max(0, min(len(slots) - 1, idx))].get("id") if slots else None
    before = ss.get("text_owner_id")
    saved = dict(ss.get("hook_by_source") or {})
    if now != before:
        if before is not None:
            saved[before] = ss["custom_hook_fallback"]
            ss["custom_hook_fallback"] = saved.get(now, "")
        ss["text_owner_id"] = now
    live = {v.get("id") for v in slots}
    ss["hook_by_source"] = {k: v for k, v in saved.items() if k in live}

    paths = [str(c.get("path")) for c in ss.get("clips") or []]
    old = ss.get("clip_text_sig") or []
    changed = {i for i, p in enumerate(old) if i >= len(paths) or paths[i] != p}
    if changed:
        for k in list(ss.keys()):
            m = _CLIP_TEXT_KEY_RE.match(str(k))
            if m and int(m.group(1)) in changed:
                del ss[k]
    ss["clip_text_sig"] = paths


sync_on_screen_text()

page = st.radio("Navigation", NAV_PAGES, horizontal=True, label_visibility="collapsed", key="nav_page_radio", format_func=_nav_label)

if not ffmpeg_ready():
    st.error("FFmpeg and ffprobe are required for video processing. Add `ffmpeg` to `packages.txt` on Streamlit Cloud or install it locally.")

avail_mb_now = free_disk_mb()
if 0 <= avail_mb_now < 300:
    st.warning(f"Low temp disk space: **{avail_mb_now:.0f} MB free**. Clear old clips or checkpoints before rendering large videos.")

slots_now: list[dict] = list(st.session_state.get("source_videos") or [])

render_new_job_panel()
show_batch_report()
render_dashboard_strip()

with st.sidebar:
    st.title("STUDIO")
    st.caption("Switch pages with the pills at the top of the screen.")

    st.divider()
    st.markdown("**Workspace Code & Resume**")
    st.code(st.session_state["workspace_key"], language=None)
    st.caption("✅ Auto-saved in this browser — refresh or come back later and your project reopens by itself. The code is only needed on another device.")
    st.text_input(
        "Enter Workspace Code to continue",
        key="workspace_code_input",
        placeholder="e.g. session_a1b2c3d4e5f6",
    )
    if st.button("🔑 Load Workspace Code", width="stretch", key="sb_load_ws_code_btn"):
        ok_ws, msg_ws = load_workspace_by_code(st.session_state.get("workspace_code_input", ""))
        if ok_ws:
            st.success(msg_ws)
            st.rerun()
        else:
            st.error(msg_ws)

    if st.session_state.get("last_saved_at"):
        st.caption(f"Last saved: `{st.session_state['last_saved_at']}`")

    saved_ws_all = [w for w in list_saved_workspaces() if not w["current"]]
    if saved_ws_all:
        if not slots_now and not st.session_state.get("clips"):
            st.info("📁 You have saved work. Open it below or on the **Saved Work** page.")
        quick = saved_ws_all[:15]
        q_idx = st.selectbox(
            "Open saved work",
            list(range(len(quick))),
            format_func=lambda i: f"{quick[i]['project_name']} · {quick[i]['n_clips']} clip(s) · {quick[i]['saved_at'] or quick[i]['key']}",
            key="sb_saved_ws_sel",
        )
        if st.button("📂 Open Selected Work", width="stretch", key="sb_open_saved_btn"):
            ok_q, msg_q = open_saved_workspace(quick[int(q_idx)]["key"])
            if ok_q:
                st.success(msg_q)
                st.rerun()
            else:
                st.error(msg_q)

    if st.button("💾 Save Checkpoint Now", width="stretch", key="sb_save_ckpt_btn"):
        save_named_checkpoint("Manual Checkpoint")
        st.success("Checkpoint saved.")

    ckpts = list_checkpoints()
    if ckpts:
        ckpt_labels = [f"{c['label']} · {c['saved_at']} ({c['clips_count']} clips)" for c in ckpts]
        sel_ckpt_idx = st.selectbox("Restore checkpoint", list(range(len(ckpts))), format_func=lambda i: ckpt_labels[i], key="sb_ckpt_sel")
        if st.button("♻️ Load Checkpoint", width="stretch", key="sb_load_ckpt_btn"):
            if load_state_from_file(ckpts[int(sel_ckpt_idx)]["path"]):
                st.success("Checkpoint restored.")
                st.rerun()

    st.divider()
    if st.button("🧹 Clear Rendered Clips Only", width="stretch", key="clear_clips_safe_btn"):
        clear_rendered_clips_only()
        st.rerun()

    render_storage_panel()

    wipe_confirm = st.checkbox("Confirm full session wipe (deletes uploaded videos & clips)", key="confirm_wipe_ws")
    if st.button("🗑️ Wipe Entire Session", width="stretch", disabled=not wipe_confirm, key="clear_cur_ws_btn"):
        clear_workspace_data(st.session_state["workspace_key"], reset_session=True)
        st.session_state["confirm_wipe_ws"] = False
        st.rerun()

    st.divider()
    st.metric("Loaded Videos", f"{len(slots_now)}/{MAX_SOURCE_VIDEOS}")
    st.metric("Go-Ahead Status", "Approved" if st.session_state.go_ahead_clips else "Pending Review")
    st.metric("Broken Parts Ready", len(st.session_state.broken_parts))
    st.metric("Generated Clips", len(st.session_state.clips))


# ----------------------------- PAGE 1: CAMPAIGN & AUTO-CLIPPER --------
if page == "Quick Mode":
    render_quick_mode()

elif page == "Campaign & Auto-Clipper":
    if not slots_now and not st.session_state.get("clips"):
        render_landing()
    _steps = [
        ("Load videos", f"{len(slots_now)}/{MAX_SOURCE_VIDEOS} loaded", bool(slots_now)),
        ("Add brief", "optional", bool((st.session_state.get("brief") or "").strip())),
        ("Analyse", "fit check", bool(st.session_state.get("brief_analysis"))),
        ("Go-ahead", "unlock mixer", bool(st.session_state.get("go_ahead_clips"))),
        ("Clips made", f"{len(st.session_state.get('clips') or [])} ready", bool(st.session_state.get("clips"))),
    ]
    st.markdown(
        '<div class="stepper">' + "".join(
            f'<div class="step{" done" if d else ""}"><div class="n">{"✓" if d else i + 1}</div>'
            f'<div><div class="t">{html.escape(t)}</div><div class="s">{html.escape(sub)}</div></div></div>'
            for i, (t, sub, d) in enumerate(_steps)
        ) + "</div>",
        unsafe_allow_html=True,
    )
    st.subheader(f"Step 1 · Up to {MAX_SOURCE_VIDEOS} Videos + Live % + 3/5-Part Breaker + Campaign Requirements")
    left_col, right_col = st.columns([1.15, 1], gap="large")

    with left_col:
        st.text_input("Project / Campaign Name", key="project_name")
        attach_uploader_percentage_bar(MAX_UPLOAD_MB)
        video_ups = st.file_uploader(
            f"Upload up to {MAX_SOURCE_VIDEOS} campaign videos",
            type=["mp4", "mov", "mkv", "webm", "m4v"],
            accept_multiple_files=True,
            key="wf_video_up",
        )
        if video_ups:
            oversized = [f.name for f in video_ups if getattr(f, "size", 0) > MAX_UPLOAD_MB * 1024 * 1024]
            if oversized:
                st.error(f"Exceeds {MAX_UPLOAD_MB} MB limit: {', '.join(oversized)}")
            if len(video_ups) > MAX_SOURCE_VIDEOS:
                st.warning(f"Only the first {MAX_SOURCE_VIDEOS} selected files will be loaded ({len(video_ups)} selected).")

        remaining_slots = MAX_SOURCE_VIDEOS - len(slots_now)
        if video_ups and st.button(
            f"Load Video(s) ({min(len(video_ups), max(1, remaining_slots))} slot(s) available)",
            type="primary",
            disabled=remaining_slots <= 0,
            key="wf_load_video",
        ):
            try:
                loaded_count = 0
                for f_item in list(video_ups)[:remaining_slots]:
                    if getattr(f_item, "size", 0) > MAX_UPLOAD_MB * 1024 * 1024:
                        continue
                    vpath = save_upload(f_item, show_progress=(len(video_ups) == 1))
                    with st.spinner(f"Inspecting {f_item.name}..."):
                        vinfo = probe_video(str(vpath))
                        new_slot = _make_video_slot(name=f_item.name, path=str(vpath), info=vinfo)
                        slots_now.append(new_slot)
                        loaded_count += 1
                if loaded_count > 0:
                    st.session_state["source_videos"] = slots_now[:MAX_SOURCE_VIDEOS]
                    st.session_state["active_video_idx"] = len(st.session_state["source_videos"]) - 1
                    sync_active_video_to_legacy_keys()
                    st.session_state["campaign_feedback"] = None
                    save_workspace_state(checkpoint_label="videos_loaded")
                    st.success(f"Loaded {loaded_count} video(s). Total in workspace: {len(st.session_state['source_videos'])}/{MAX_SOURCE_VIDEOS}.")
                    st.rerun()
            except Exception as exc:
                st.error(f"Video error: {exc}")

        render_drive_import()

        if slots_now:
            st.markdown("#### Loaded Videos (Up to 3)")
            slot_tabs = st.tabs([f"Video {i+1}: {s['name'][:22]}" for i, s in enumerate(slots_now)])
            for s_idx, s_tab in enumerate(slot_tabs):
                with s_tab:
                    sl_obj = slots_now[s_idx]
                    sl_info = sl_obj.get("info") or {}
                    sl_mb = round((sl_info.get("size") or (Path(sl_obj["path"]).stat().st_size if Path(sl_obj["path"]).exists() else 0)) / (1024 * 1024), 1)
                    st.caption(
                        f"Duration: **{fmt_time(sl_info.get('duration', 0))}** ({float(sl_info.get('duration', 0)):.1f}s) · "
                        f"Resolution: **{sl_info.get('width', 0)}x{sl_info.get('height', 0)}** · "
                        f"Size: **{sl_mb} MB** · "
                        f"Broken parts: **{len(sl_obj.get('broken_parts') or [])}**"
                    )
                    act_c1, act_c2 = st.columns([1.4, 1.0])
                    with act_c1:
                        is_active = (int(st.session_state.get("active_video_idx", 0)) == s_idx)
                        if st.button(
                            "✅ Active Video" if is_active else f"🎯 Set Video {s_idx+1} Active",
                            disabled=is_active,
                            width="stretch",
                            key=f"set_active_vid_{s_idx}",
                        ):
                            set_active_video_index(s_idx)
                            save_workspace_state(checkpoint_label="switched_video")
                            st.rerun()
                    with act_c2:
                        if st.button(f"✖ Remove #{s_idx+1}", width="stretch", key=f"remove_vid_{s_idx}"):
                            remove_video_slot(s_idx)
                            save_workspace_state(checkpoint_label="removed_video")
                            st.rerun()

        if st.session_state.video_info and st.session_state.source_video and Path(st.session_state.source_video).exists():
            vi = st.session_state.video_info
            size_mb = round((vi.get("size") or Path(st.session_state.source_video).stat().st_size) / (1024 * 1024), 1)
            st.markdown(f"#### Active Video Preview — `{st.session_state.video_name or 'Video'}`")
            if size_mb < 50:
                st.video(st.session_state.source_video)
            else:
                st.info(f"Large file ({size_mb} MB) saved to disk—inline preview paused to save RAM. Break into 3 or 5 parts below.")
            m1, m2, m3 = st.columns(3)
            m1.metric("Duration", fmt_time(vi["duration"]))
            m2.metric("Resolution", f"{vi['width']}x{vi['height']}")
            m3.metric("File Size", f"{size_mb} MB")

            st.divider()
            render_srt_and_logo_beside(key_prefix="main_beside", title="SRT & Logo Side-by-Side")

            if ffmpeg_ready() and float(vi["duration"]) >= 1.5:
                st.radio("Break active video into how many parts?", [3, 5], horizontal=True, key="breaker_part_count")
                if st.button(f"✂️ Break Active Video into {st.session_state.breaker_part_count} Parts", width="stretch", key="break_3_5_parts_btn"):
                    try:
                        st.session_state.broken_parts = break_video_into_parts(
                            st.session_state.source_video,
                            float(vi["duration"]),
                            int(st.session_state.breaker_part_count),
                        )
                        sync_legacy_keys_to_active_video()
                        save_workspace_state(checkpoint_label="parts_broken")
                        st.success(f"Created {len(st.session_state.broken_parts)} parts! Clip any part in Manual Clipper anytime.")
                    except Exception as exc:
                        st.error(f"Break error: {exc}")

            if st.session_state.broken_parts:
                with st.expander(f"Broken Parts Ready ({len(st.session_state.broken_parts)} parts) — Download or Clip Later"):
                    zip_items = [
                        (f"{safe_name(st.session_state.video_name or 'video')}_part{p['part_num']}{Path(p['path']).suffix}", p["path"])
                        for p in st.session_state.broken_parts if Path(p["path"]).exists()
                    ]
                    if zip_items:
                        _lazy_zip_button(f"📦 Download All {len(zip_items)} Parts (.ZIP)", zip_items, f"{safe_name(st.session_state.video_name or 'video')}_{len(zip_items)}_parts.zip", "wf_dl_all_parts_zip", width="stretch")
                    for p in st.session_state.broken_parts:
                        p_mb = round(p["info"]["size"] / (1024 * 1024), 1)
                        st.write(f"**{p['label']}**: {fmt_time(p['start_in_source'])} – {fmt_time(p['end_in_source'])} ({fmt_time(p['info']['duration'])} · {p_mb} MB)")
                        if Path(p["path"]).exists():
                            _safe_download_button(f"⬇ Download {p['label']}", p["path"], Path(p["path"]).name,
                                                  "video/mp4", f"wf_dl_part_{p['part_num']}")

    with right_col:
        brief_files = st.file_uploader(
            "Optional brief files (PDF, DOCX, TXT, MD, CSV, images)",
            type=["pdf", "docx", "txt", "md", "csv", "png", "jpg", "jpeg", "webp"],
            accept_multiple_files=True,
            key="wf_brief_files",
        )
        if brief_files and st.button("Extract Brief Files", key="wf_extract_brief_files"):
            extracted = []
            for bf in brief_files:
                try:
                    extracted.append(f"--- {bf.name} ---\n{extract_document_text(bf)}")
                except Exception as exc:
                    st.warning(f"{bf.name}: {exc}")
            if extracted:
                st.session_state.brief = (st.session_state.brief + "\n\n" + "\n\n".join(extracted)).strip()
                save_workspace_state(checkpoint_label="brief_extracted")

        st.text_area(
            "Paste campaign requirements",
            key="brief",
            height=175,
            placeholder="Example: Post across YouTube Shorts, Instagram Reels & Facebook. Use standard corner logo watermark (not everywhere), stitch peak moments, fit 9:16 cleanly.",
        )
        render_campaign_rules_panel()

        p_col, c_col, min_col = st.columns(3)
        with p_col:
            st.selectbox(
                "Target channels",
                ["YouTube + IG + Facebook", "YouTube Shorts / Video", "Instagram Reels / Feed", "Facebook Reels / Post"],
                key="target_platform_choice",
            )
        with c_col:
            st.number_input(
                "Auto-clip count",
                min_value=1,
                max_value=6,
                value=int(st.session_state.get("auto_clip_count", 2)),
                step=1,
                key="auto_clip_count_top",
                on_change=sync_auto_clip_count,
                args=("auto_clip_count_top",),
            )
        with min_col:
            st.number_input(
                "Clip length (seconds)",
                min_value=MIN_CLIP_SECONDS,
                max_value=MAX_CLIP_SECONDS,
                step=1.0,
                key="desired_clip_seconds",
                help="Type seconds directly, e.g. 10 = a 10-second clip. If your loaded videos are shorter in total, the clip is capped to what you have.",
            )

        st.selectbox(
            "Hook strategy",
            ["Standard Clip Length (Exact Minutes)", "8-Second Hook Banner (0–8s)", "Video Hook (Opening / Highlight)"],
            key="hook_mode_choice",
        )

        pending_scope = st.session_state.get("pending_hook_banner_scope")
        if pending_scope in {"8-Second Top Banner (0–8s)", "Full Clip Top Banner"}:
            st.session_state["hook_banner_scope"] = pending_scope
            st.session_state["pending_hook_banner_scope"] = None

        st.selectbox(
            "Hook banner placement timing",
            ["3-Second Hook Banner (0–3s)", "8-Second Top Banner (0–8s)", "Full Clip Top Banner"],
            key="hook_banner_scope",
        )

        st.selectbox(
            "Logo watermark style (standard corner, not everywhere)",
            LOGO_WATERMARK_MODES,
            key="logo_watermark_mode",
        )

        hk_c1, hk_c2 = st.columns([1.6, 1.0])
        with hk_c1:
            st.text_input(
                "Your custom hook (used if auto-hook is weak or forced)",
                key="custom_hook_fallback",
                max_chars=64,
                placeholder="e.g. Watch what happens in the final seconds...",
            )
        with hk_c2:
            st.write("")
            st.checkbox("Always use my hook", key="force_custom_hook")

        if st.button("🧠 Analyse Campaign & Video Fit", type="primary", width="stretch", key="wf_analyse_btn"):
            if not (st.session_state.brief or "").strip():
                st.error("Enter campaign requirements first.")
            else:
                try:
                    with st.spinner("Analysing campaign requirements and inspecting videos..."):
                        analysis = ai_campaign_analysis(st.session_state.brief, st.session_state.project_name)
                        st.session_state.brief_analysis = analysis
                        st.session_state.auto_clip_seconds = _clamp_secs(st.session_state.desired_clip_seconds, 30.0)

                        if analysis.get("requires_8s_hook"):
                            st.session_state["pending_hook_banner_scope"] = "8-Second Top Banner (0–8s)"
                        elif analysis.get("requires_video_hook"):
                            st.session_state["pending_hook_banner_scope"] = "Full Clip Top Banner"

                        if analysis.get("prefers_standard_watermark") and st.session_state.get("logo_watermark_mode") == "Solid Corner":
                            st.session_state["logo_watermark_mode"] = "Standard Corner (Subtle)"

                        if st.session_state.source_video and st.session_state.video_info and Path(st.session_state.source_video).exists():
                            ensure_transcripts()
                            with st.spinner("Picking fresh peak moments across all videos..."):
                                refresh_auto_candidates("replan")
                            st.session_state.campaign_feedback = evaluate_video_against_campaign(
                                analysis, st.session_state.video_info, st.session_state.transcript, total_videos=len(slots_now)
                            )
                        else:
                            st.session_state.campaign_feedback = {
                                "ready": False,
                                "verdict": "Campaign Analysed — Upload Up to 3 Videos to Check Fit & Auto-Clip",
                                "strengths": [],
                                "gaps": ["Upload a campaign video on the left to pick peak moments and stitch clips."],
                                "warnings": analysis.get("prohibited_content", []) or [],
                            }
                    sync_legacy_keys_to_active_video()
                    save_workspace_state(checkpoint_label="analysed")
                    st.success("Campaign feedback ready and saved.")
                except Exception as exc:
                    st.error(f"Analysis failed: {exc}")

    # Step 2: Campaign Feedback + Go-Ahead
    if st.session_state.brief_analysis:
        st.divider()
        st.subheader("Step 2 · Campaign Feedback & Go-Ahead")
        an = st.session_state.brief_analysis if isinstance(st.session_state.brief_analysis, dict) else {}
        fb = st.session_state.campaign_feedback if isinstance(st.session_state.campaign_feedback, dict) else {}

        st.info(f"**{an.get('campaign_name', 'Campaign')}:** {an.get('plain_english_summary', '')}")
        if fb.get("verdict"):
            st.success(f"**Fit Verdict:** {fb['verdict']}")

        f1, f2, f3 = st.columns(3)
        with f1:
            st.markdown("**What the Campaign Wants**")
            for item in (an.get("must_include") or an.get("deliverables") or [])[:5]:
                st.markdown(f"- {item}")
            for s_item in (fb.get("strengths") or [])[:4]:
                st.caption(f"✓ {s_item}")
        with f2:
            st.markdown("**YouTube · IG · Facebook Requirements**")
            cap_reqs = list(an.get("caption_requirements") or []) + [f"Tag: {t}" for t in (an.get("hashtags") or [])[:5]]
            for c_item in cap_reqs[:5]:
                st.markdown(f"- {c_item}")
            for g_item in (fb.get("gaps") or [])[:3]:
                st.caption(f"• {g_item}")
        with f3:
            st.markdown("**Restrictions & Checklist**")
            for w_item in (an.get("prohibited_content") or an.get("pre_publish_checklist") or [])[:5]:
                st.markdown(f"- {w_item}")

        go_col1, go_col2 = st.columns([1.2, 2])
        with go_col1:
            if st.button(
                "✅ Give Go-Ahead to Auto-Clip",
                type="primary",
                disabled=not bool(st.session_state.get("video_info")),
                width="stretch",
                key="wf_go_ahead_btn",
            ):
                try:
                    st.session_state["auto_clip_seconds"] = _clamp_secs(st.session_state.get("desired_clip_seconds"), 30.0)
                    ensure_transcripts()
                    refresh_auto_candidates("replan")
                    st.session_state["go_ahead_clips"] = True
                    sync_legacy_keys_to_active_video()
                    save_workspace_state(checkpoint_label="go_ahead")
                    st.rerun()
                except Exception as go_exc:
                    st.error(f"Could not prepare auto-clip candidates: {go_exc}")

        with go_col2:
            if st.session_state.get("go_ahead_clips"):
                st.success(
                    f"Go-ahead granted! Section 3 will mix moments from {len(_mix_slots())} loaded video(s) "
                    f"into clips of ~{float(st.session_state.auto_clip_seconds):.0f}s each."
                )

    # Section 3: Auto-Clipper (Generate / Stitch Clips)
    if st.session_state.get("go_ahead_clips") and st.session_state.get("video_info") and ffmpeg_ready():
        st.divider()
        st.subheader("Section 3 · Generate & Mix Peak-Moment Clips From All Your Videos")
        vi = st.session_state.video_info
        dur = max(1.0, float(vi.get("duration") or 10.0))
        mix_slots_now = _mix_slots()
        n_mix = max(1, len(mix_slots_now))
        total_avail = max(1.0, loaded_total_duration())

        top_c1, top_c2 = st.columns([1.4, 1.0])
        with top_c1:
            st.checkbox(
                f"Mix ALL loaded videos into every clip ({len(slots_now)} loaded)",
                key="mix_all_videos",
                help="On: each clip takes moments from different videos. Off: only the active video is used.",
            )
        with top_c2:
            st.checkbox(
                "♻️ Allow reusing used footage", key="allow_overlap_windows",
                help="Off (recommended): a moment is never used twice, inside one clip or across clips. "
                     "On: when unused footage runs out, clips may reuse footage from other clips. A clip never repeats itself either way.")
            st.checkbox(
                "✂️ Smart cuts (whole sentences)", key="smart_cuts",
                help="Starts and ends every moment on a sentence, keeps questions with their answers and trims dead air. "
                     "Needs a transcript (OPENAI_API_KEY).")

        mp_c1, mp_c2 = st.columns([1.1, 1.0])
        with mp_c1:
            st.number_input(
                "Moments per clip (0 = Auto)",
                min_value=0, max_value=12, step=1, key="moments_per_clip",
                help="How many different spots are stitched into each clip, e.g. 2, 6 or 10. They are spread across your videos.",
            )
        with mp_c2:
            st.selectbox("Moment order", MOMENT_ORDERS, key="moment_order")
        ctrl1, ctrl2, ctrl3, ctrl4 = st.columns([1.1, 1.0, 1.2, 1.0])
        with ctrl1:
            st.number_input(
                "Clip length (seconds)",
                min_value=MIN_CLIP_SECONDS, max_value=MAX_CLIP_SECONDS, step=1.0,
                key="auto_clip_seconds",
            )
        with ctrl2:
            st.number_input(
                "How many mixed clips",
                min_value=1,
                max_value=6,
                value=int(st.session_state.get("auto_clip_count", 2)),
                step=1,
                key="auto_clip_count_step3",
                on_change=sync_auto_clip_count,
                args=("auto_clip_count_step3",),
            )
        active_seconds = _clamp_secs(st.session_state.get("auto_clip_seconds"), 30.0)
        active_count = max(1, min(6, int(st.session_state.get("auto_clip_count", 2) or 2)))
        exact_target_sec = round(min(total_avail, active_seconds), 1)
        mpc_req = int(st.session_state.get("moments_per_clip") or 0)
        mpc_eff = _choose_part_count(exact_target_sec, mpc_req, n_mix)
        if active_seconds > total_avail:
            st.warning(
                f"You asked for {active_seconds:.0f}s but your loaded videos only hold {total_avail:.1f}s in total, "
                f"so each clip will be {exact_target_sec:.1f}s. Load more footage or lower the length."
            )
        if mpc_req and mpc_eff < mpc_req:
            st.warning(
                f"A {exact_target_sec:.0f}s clip fits only **{mpc_eff}** moment(s) of 1s+ (you asked for {mpc_req}). "
                "Raise the clip length or lower the moments."
            )
        else:
            st.caption(
                f"Each clip = **{mpc_eff} moments** from **{n_mix} video(s)** · about **{exact_target_sec / max(1, mpc_eff):.1f}s** per moment · "
                f"total **{exact_target_sec:.1f}s**."
            )

        with ctrl3:
            if st.button("🔄 Pick Different Peak Spots", width="stretch", key="pick_fresh_spots_btn"):
                refresh_auto_candidates("pick_new")
                save_workspace_state(checkpoint_label="fresh_spots")
        with ctrl4:
            if st.button("🧹 Reset Used Spots", width="stretch", key="reset_used_ranges_btn"):
                refresh_auto_candidates("reset")
                save_workspace_state(checkpoint_label="reset_windows")

        default_asp = default_aspect_for_platform(st.session_state.target_platform_choice)
        st.caption(
            f"Videos mixed: **{', '.join(s.get('name', 'video')[:20] for s in mix_slots_now)}** · "
            f"Aspect: **{default_asp}** · Watermark: **{st.session_state.get('logo_watermark_mode', 'Standard Corner (Subtle)')}**."
        )

        cands = list(st.session_state.auto_candidates or [])
        plan_now = _plan_key()
        exhausted = st.session_state.get("plan_exhausted_for") == plan_now
        plan_ok = (
            all(c.get("plan_key") == plan_now for c in cands)
            and all(c.get("cid") for c in cands)
            and all(c.get("moments") for c in cands)
            and ((bool(cands) and len(cands) == active_count) or (exhausted and len(cands) <= active_count))
        )
        if not plan_ok:
            cands = refresh_auto_candidates("replan")
        cands = cands[:active_count]

        render_plan_report(cands, active_count)
        stats_now = footage_stats()
        used_map = st.session_state.get("mix_used_windows") or {}
        offered_map = st.session_state.get("mix_offered_windows") or {}
        n_used = sum(len(v) for v in used_map.values())
        n_shown = sum(len(v) for v in offered_map.values())
        with st.expander(f"🗺️ Footage map · {n_used} used range(s) · {n_shown} previewed", expanded=True):
            render_footage_map(stats_now, cands)
            st.caption("Used footage is skipped on every new pick. Press *Pick Different Peak Spots* to see other unused moments, "
                       "or *Reset Used Spots* to start over.")
            for s_m in stats_now:
                u_l = _dedupe_windows(used_map.get(s_m["path"], []))
                o_l = _dedupe_windows(offered_map.get(s_m["path"], []))
                if u_l or o_l:
                    st.markdown(f"**{html.escape(s_m['name'])}**")
                if u_l:
                    st.markdown("Used: " + " · ".join(f"`{a:.1f}–{b:.1f}s`" for a, b in sorted(u_l)[:60]))
                if o_l:
                    st.markdown("Previewed, not rendered: " + " · ".join(f"`{a:.1f}–{b:.1f}s`" for a, b in sorted(o_l)[:60]))
        render_candidate_table(cands)

        render_overlay_options("s3")
        render_src_hook_panel("s3", mix_slots_now)
        with st.expander("🎨 Look Studio · logo, hook banner & captions (size, position, bold, colours, preview)", expanded=False):
            render_look_studio("s3")
        with st.expander("🧩 Quick presets · hooks, text watermark, Instagram-safe text, names", expanded=False):
            render_presets_studio("s3")
        with st.expander("🎵 Background track (added to every clip while rendering)", expanded=False):
            render_music_panel("s3", clip_len=exact_target_sec)
        q_col1, q_col2, q_col3, q_col4 = st.columns(4)
        with q_col1:
            sharp_res = st.selectbox(
                "Output Resolution",
                ["720p HD", "1080p Full HD", "4K Ultra Sharp", "Match Source (Zero Resize Loss)"],
                key="wf_sharp_res",
            )
        with q_col2:
            render_category_picker("wf")
            fit_mode = st.selectbox("9:16 Frame Fit", FIT_MODES, key="vertical_fit_mode")
            st.checkbox("🧼 Auto-clean black bars", key="auto_clean_bars",
                        help="Finds black bars in the source (a Short inside a 16:9 frame, letterboxing...), trims them, reshapes the clip "
                             "so no black shows, and re-checks every cut. Recommended.")
        with q_col3:
            sharp_crf = st.slider("Quality CRF (18–26)", 18, 26, 22, key="wf_sharp_crf")
        with q_col4:
            encode_preset = st.selectbox("Encode speed", ["ultrafast", "veryfast", "fast"], key="wf_encode_preset")

        for idx, cand in enumerate(cands):
            if not (cand.get("moments") or []):
                continue
            render_candidate_card(cand, idx, exact_target_sec)

        if st.button("⚡ Generate / Mix Clips in Section 3", type="primary", width="stretch", key="wf_extract_clips_btn"):
            save_named_checkpoint("Before Section 3 Stitch")
            use_subs_any = any(bool(c.get("subs_on", subs_wanted())) for c in cands)
            if use_subs_any:
                ensure_transcripts()
            transcripts_map = all_transcripts()

            active_vo_path: str | None = None
            if st.session_state.get("voiceover_source_mode") == "Uploaded Voice Track":
                p_vo = st.session_state.get("voiceover_audio_path")
                if p_vo and Path(p_vo).exists():
                    active_vo_path = p_vo
            else:
                script_src = (st.session_state.get("voiceover_script_text") or "").strip()
                if script_src:
                    gen_vo = synthesize_voiceover_file(script_src)
                    if gen_vo and gen_vo.exists():
                        active_vo_path = str(gen_vo)

            ws_dir = workspace_dir(st.session_state.get("workspace_key", "default"))
            rendered_now: list[dict] = []
            failed_msgs: list[str] = []
            tally_msgs: list[str] = []
            banner_dur = hook_banner_seconds(st.session_state.hook_banner_scope)
            wm_mode_now = st.session_state.get("logo_watermark_mode", "Standard Corner (Subtle)")
            render_prog = st.progress(0, text=f"Generating clips in Section 3: 0/{len(cands)}")
            status_slot = st.empty()
            cap_font = int(st.session_state.get("onscreen_caption_size", 32))
            t0 = time.time()

            for idx, cand in enumerate(cands):
                moments = cand.get("moments") or []
                if not moments:
                    continue
                clip_num_global = len(st.session_state.clips) + 1
                status_slot.caption(f"Clip {idx + 1}/{len(cands)} · checking the footage for repeats...")
                try:
                    gate = verify_before_render(moments, float(cand.get("stitched_duration") or 0.0) or None)
                except Exception as gate_exc:
                    failed_msgs.append(f"Clip {clip_num_global}: footage check failed ({str(gate_exc)[-200:]}), so it was not rendered.")
                    continue
                for _iss in gate["issues"]:
                    tally_msgs.append(f"Clip {clip_num_global}: {_iss}")
                if not gate["moments"]:
                    failed_msgs.append(f"Clip {clip_num_global}: skipped. All of its footage was already used and no unused footage is left. "
                                       "Load more video, or switch on 'Allow reusing used footage'.")
                    continue
                if gate["issues"]:
                    moments = gate["moments"]
                    cand["moments"] = moments
                    refresh_candidate_fields(cand)
                if gate["shortfall_s"]:
                    tally_msgs.append(f"Clip {clip_num_global}: {gate['shortfall_s']:.1f}s shorter than asked, because that is all the unused footage that was left.")
                base_stem = f"{safe_name(cand.get('title', f'Mix_Stitch_{clip_num_global}'))}_stitch{clip_num_global}_{uuid.uuid4().hex[:4]}"
                out_file = ws_dir / f"{base_stem}.mp4"
                srt_file = ws_dir / f"{base_stem}.srt"

                try:
                    stitched_sec = round(sum(max(0.1, float(m["end"]) - float(m["start"])) for m in moments), 1)
                    all_spoken = normalize_english_subtitle_text(" ".join(
                        m.get("text") or transcript_slice(transcripts_map.get(m.get("source")), float(m["start"]), float(m["end"]))
                        for m in moments
                    ))
                    use_subs_now = bool(cand.get("subs_on", subs_wanted()))
                    hook_on_now = bool(cand.get("hook_on", hook_wanted()))
                    raw_cand_hook = (st.session_state.get(cand_hook_key(cand, idx)) or cand.get("hook") or "").strip()
                    if st.session_state.get("force_custom_hook") and (st.session_state.get("custom_hook_fallback") or "").strip():
                        raw_cand_hook = st.session_state.get("custom_hook_fallback", "").strip()
                    final_hook = normalize_english_subtitle_text(raw_cand_hook) or pick_good_hook(
                        all_spoken,
                        brief=str(st.session_state.brief or ""),
                        analysis=st.session_state.brief_analysis,
                        clip_index=clip_num_global - 1,
                        custom_hook=str(st.session_state.get("custom_hook_fallback") or ""),
                        force_custom=bool(st.session_state.get("force_custom_hook", False)),
                    )
                    if not hook_on_now:
                        final_hook = ""
                    rules_begin_clip()
                    final_hook = rules_localize_hook(final_hook)

                    wrap_chars = 26 if default_asp in {"9:16 Vertical", "4:5 Portrait", "1:1 Square"} else 36
                    if not use_subs_now:
                        cues = []
                    elif st.session_state.get("full_srt_cues"):
                        cues = srt_cues_for_stitched_clip(
                            st.session_state.full_srt_cues, moments, max_chars=wrap_chars,
                            active_path=st.session_state.source_video,
                        )
                    else:
                        cues = build_stitched_caption_cues(
                            transcript=st.session_state.transcript,
                            moments=moments,
                            max_chars=wrap_chars,
                            fallback_text=all_spoken or final_hook or str(cand.get("title") or ""),
                            clip_duration=stitched_sec,
                            transcripts=transcripts_map,
                        )
                    cues = rules_localize_cues(cues, wrap_chars)

                    def _on_stage_msg(msg: str, c_idx: int = clip_num_global):
                        elapsed = time.time() - t0
                        status_slot.caption(f"Clip {c_idx}/{len(cands)} · {msg} ({elapsed:.1f}s elapsed)")

                    saved_srt = render_stitched_clip(
                        clean_output_path=str(out_file.with_name(out_file.stem + "_clean.mp4")),
                        source=st.session_state.source_video,
                        output=str(out_file),
                        moments=moments,
                        aspect=default_asp,
                        resolution=sharp_res,
                        crf=sharp_crf,
                        logo=st.session_state.logo_path,
                        cues=cues if cues else None,
                        hook_banner_text=final_hook,
                        hook_banner_duration=banner_dur,
                        src_w=int(vi.get("width") or 1280),
                        src_h=int(vi.get("height") or 720),
                        caption_font_size=cap_font,
                        encode_preset=encode_preset,
                        srt_output_path=str(srt_file) if use_subs_now else None,
                        fit_mode=fit_mode,
                        mute_original=bool(st.session_state.get("mute_original_audio", False)),
                        voiceover_path=active_vo_path,
                        subtitle_accent_colour=st.session_state.get("subtitle_accent_colour", "Creator Yellow"),
                        logo_watermark_mode=wm_mode_now,
                        status_cb=_on_stage_msg,
                    )
                    for _cn in st.session_state.pop("_clean_notes", []) or []:
                        tally_msgs.append(f"Clip {clip_num_global}: {_cn}")

                    ledger_record(moments)

                    try:
                        actual_sec = float(probe_video(str(out_file)).get("duration") or stitched_sec)
                    except Exception:
                        actual_sec = stitched_sec
                    tally_msgs.append(f"Clip {clip_num_global}: planned {stitched_sec:.1f}s → file is {actual_sec:.1f}s")

                    clip_meta = {
                        **cand,
                        "mode": "Auto Peak Stitch",
                        "source_video_name": cand.get("source_video_name") or (st.session_state.video_name or "Video"),
                        "title": cand.get("title", f"Mix Stitch #{clip_num_global}"),
                        "moments": moments,
                        "start": float(moments[0]["start"]),
                        "end": round(float(moments[0]["start"]) + stitched_sec, 1),
                        "aspect": default_asp,
                        "fit_mode": fit_mode,
                        "logo_watermark_mode": wm_mode_now,
                        "muted": bool(st.session_state.get("mute_original_audio", False)),
                        "subtitles_burned_en": bool(use_subs_now and saved_srt),
                        "logo_burned": bool(st.session_state.logo_path and Path(st.session_state.logo_path).exists()),
                        "hook": final_hook,
                        "hook_enabled": bool(final_hook),
                        "transcript_excerpt": all_spoken,
                        "actual_seconds": round(actual_sec, 1),
                    }
                    copy_pack = generate_multi_platform_copy(
                        brief=str(st.session_state.brief or ""),
                        analysis=st.session_state.brief_analysis,
                        clip_info=clip_meta,
                        transcript_text=all_spoken,
                        custom_instructions=str(st.session_state.caption_instructions or ""),
                        clip_index=clip_num_global - 1,
                        caption_style="Hook / Viral",
                    ) if copy_wanted() else empty_copy_pack()
                    copy_pack = rules_finish_copy(copy_pack)
                    clip_meta["rules"] = rules_snapshot(clip_meta)
                    rec = {
                        "name": f"{clip_meta['title']} ({default_asp})",
                        "path": str(out_file),
                        "clean_path": str(out_file.with_name(out_file.stem + "_clean.mp4")),
                        "srt_path": saved_srt,
                        "start": float(moments[0]["start"]),
                        "end": round(float(moments[0]["start"]) + stitched_sec, 1),
                        "aspect": default_asp,
                        "resolution": sharp_res,
                        "meta": clip_meta,
                        "caption_style": copy_pack["caption_style"],
                        "youtube": copy_pack["youtube"],
                        "instagram": copy_pack["instagram"],
                        "facebook": copy_pack["facebook"],
                        "caption": copy_pack["caption"],
                        "description": copy_pack["description"],
                    }
                    rec, _mus_msg = maybe_apply_music(rec)
                    rec.setdefault("meta", {}).update(snapshot_preset_meta())
                    rec["meta"]["wm_enabled"] = wm_active()
                    _lw = cr_length_warning(actual_sec, f"Clip {clip_num_global}")
                    if _lw:
                        tally_msgs.append(_lw)
                    if rules_translation_failed():
                        tally_msgs.append(f"Clip {clip_num_global}: could not translate to {st.session_state.get('cr_lang')} (add an OpenAI key or install deep-translator).")
                    if _mus_msg:
                        tally_msgs.append(f"Clip {clip_num_global}: {_mus_msg}")
                    rendered_now.append(rec)
                    st.session_state.clips.append(rec)
                    save_workspace_state(checkpoint_label="section3_clip")
                except Exception as clip_exc:
                    out_file.unlink(missing_ok=True)
                    failed_msgs.append(f"Clip {clip_num_global}: {clip_exc}")

                render_prog.progress(
                    int(((idx + 1) / max(1, len(cands))) * 100),
                    text=f"Generating clips in Section 3: {idx + 1}/{len(cands)}",
                )

            status_slot.empty()
            if rendered_now:
                refresh_auto_candidates("replan")
                sync_legacy_keys_to_active_video()
                save_workspace_state(checkpoint_label="section3_rendered")
                st.success(
                    f"Generated {len(rendered_now)} clip(s) in {time.time() - t0:.1f}s. "
                    "Open **Videos Extracted** to download, stamp logo, or generate captions."
                )
                for t_msg in tally_msgs:
                    st.caption(f"⏱ {t_msg}")

            for f_msg in failed_msgs:
                st.error(f_msg)


# ----------------------------- PAGE 2: MANUAL CLIPPER (START -> END) --
elif page == "Manual Clipper (Start → End)":
    st.subheader("Manual Clipper — Clip From Any Loaded Video or Broken Part")
    sync_legacy_keys_to_active_video()
    render_srt_and_logo_beside(key_prefix="manual_beside", title="SRT & Logo Side-by-Side")
    st.divider()

    part_sources: list[tuple[str, str, float, int, int, float, dict | None, str]] = []
    for v_i, sl in enumerate(slots_now):
        v_path = sl.get("path") or ""
        v_name = sl.get("name") or f"Video {v_i+1}"
        v_inf = sl.get("info") or {}
        if v_path and Path(v_path).exists():
            part_sources.append((
                f"[Video {v_i+1}] Full: {v_name} ({fmt_time(v_inf.get('duration', 0))})",
                v_path,
                max(1.0, float(v_inf.get("duration") or 1.0)),
                int(v_inf.get("width") or 1280),
                int(v_inf.get("height") or 720),
                0.0,
                sl.get("transcript"),
                v_name,
            ))
        for bp in sl.get("broken_parts") or []:
            bp_path = bp.get("path") or ""
            if bp_path and Path(bp_path).exists():
                bp_info = bp.get("info") or {}
                part_sources.append((
                    f"[Video {v_i+1}] {bp.get('label', 'Part')} of {v_name} ({fmt_time(bp_info.get('duration', 0))})",
                    bp_path,
                    max(1.0, float(bp_info.get("duration") or 1.0)),
                    int(bp_info.get("width") or 1280),
                    int(bp_info.get("height") or 720),
                    float(bp.get("start_in_source", 0.0) or 0.0),
                    sl.get("transcript"),
                    v_name,
                ))

    if not part_sources:
        st.info("Upload and load up to 3 videos in 'Campaign & Auto-Clipper' first.")
    else:
        sel_src_idx = st.selectbox(
            "Choose any loaded video or broken part to manually clip",
            options=list(range(len(part_sources))),
            format_func=lambda i: part_sources[i][0],
            key="ed_source_choice",
        )
        src_label, active_src_path, dur_ed, src_w_ed, src_h_ed, src_offset_ed, src_transcript, src_vid_name = part_sources[int(sel_src_idx)]

        a, b = st.columns(2)
        with a:
            start = st.number_input("Start timestamp (seconds)", min_value=0.0, max_value=max(0.5, dur_ed - 0.5), value=0.0, step=0.5, key="ed_start_sec")
            end = st.number_input("End timestamp (seconds)", min_value=0.5, max_value=dur_ed, value=min(30.0, dur_ed), step=0.5, key="ed_end_sec")
            st.caption(f"Manual span: **{fmt_time(start)} → {fmt_time(end)}** (**{max(0.0, round(float(end) - float(start), 1)):.1f}s**)")
            clip_name = st.text_input("Clip name", value=safe_name(Path(src_vid_name).stem + "_manual"), key="ed_clip_name")
            spoken_ed = transcript_slice(
                src_transcript,
                float(start) + float(src_offset_ed),
                float(end) + float(src_offset_ed),
            )
            ed_hook_on = st.checkbox("🪝 Add a hook banner to this clip", value=hook_wanted(),
                                     key=f"ed_hook_on_{int(hook_wanted())}")
            hook_line = st.text_input(
                "Your hook for this clip (leave blank for no hook)",
                value=str(st.session_state.get("custom_hook_fallback") or ""),
                max_chars=64,
                key=f"ed_hook_line_{st.session_state.get('text_owner_id')}",
                disabled=not ed_hook_on,
            )
            hook_dur_opt = st.selectbox("Top hook duration", ["3s Hook (first 3 seconds)", "8s Banner", "Full Clip Banner"], key="ed_hook_dur",
                                        disabled=not ed_hook_on)
        with b:
            aspect = st.selectbox("Aspect ratio", ["9:16 Vertical", "16:9 Landscape", "1:1 Square", "4:5 Portrait", "Keep original"], key="ed_aspect")
            fit_mode_ed = st.selectbox("9:16 Frame Fit", FIT_MODES, key="ed_fit_mode")
            st.checkbox("🧼 Auto-clean black bars", key="auto_clean_bars",
                        help="Finds black bars in the source, trims them and reshapes the clip so no black shows. Recommended.",
                        )
            resolution = st.selectbox("Output Resolution", ["720p HD", "1080p Full HD", "4K Ultra Sharp", "Match Source (Zero Resize Loss)"], key="ed_resolution")
            crf = st.slider("Quality CRF (18–26, 22 = fast & crisp)", 18, 26, 22, key="ed_crf")
            add_logo = st.checkbox("Include standard corner logo watermark", value=bool(st.session_state.logo_path), key="ed_add_logo")
            wm_mode_ed = st.selectbox("Logo watermark style", LOGO_WATERMARK_MODES, key="logo_watermark_mode")
            add_sub = st.checkbox("💬 Subtitles on this clip (optional)", value=subs_wanted(), key=f"ed_add_sub_{int(subs_wanted())}",
                                  help="Uses your SRT if one is loaded, otherwise the speech transcript.")
            mute_ed = st.checkbox("Stage 6: Mute original video audio", value=bool(st.session_state.get("mute_original_audio", False)), key="ed_mute_orig")

        render_overlay_options("man", show=("wm", "copy"))
        with st.expander("🧩 Quick presets · hooks, text watermark, Instagram-safe text, names", expanded=False):
            render_presets_studio("man")
        with st.expander("🎵 Background track", expanded=False):
            render_music_panel("man", clip_len=max(1.0, float(end) - float(start)))
        if st.button("Render Manual Clip (Start → End)", type="primary", width="stretch", key="ed_render_btn"):
            if end <= start:
                st.error("End timestamp must be greater than start timestamp.")
            elif ffmpeg_ready():
                try:
                    ws_dir = workspace_dir(st.session_state.get("workspace_key", "default"))
                    clip_idx = len(st.session_state.clips) + 1
                    base_stem = f"{safe_name(clip_name)}_manual{clip_idx}"
                    out = ws_dir / f"{base_stem}.mp4"
                    srt_out = ws_dir / f"{base_stem}.srt"
                    spoken_now = normalize_english_subtitle_text(
                        transcript_slice(
                            src_transcript,
                            float(start) + float(src_offset_ed),
                            float(end) + float(src_offset_ed),
                        )
                    )
                    final_hook = normalize_english_subtitle_text((hook_line or "").strip()) if ed_hook_on else ""
                    wrap_chars = 26 if aspect in {"9:16 Vertical", "4:5 Portrait", "1:1 Square"} else 36
                    cues = []
                    if add_sub:
                        if st.session_state.get("full_srt_cues"):
                            cues = srt_cues_for_clip(
                                st.session_state.full_srt_cues,
                                float(start) + float(src_offset_ed),
                                float(end) + float(src_offset_ed),
                                max_chars=wrap_chars,
                            )
                        else:
                            cues = build_caption_cues(
                                transcript=src_transcript,
                                start=float(start) + float(src_offset_ed),
                                end=float(end) + float(src_offset_ed),
                                fallback_text=spoken_now or final_hook,
                                max_chars=wrap_chars,
                            )
                    rules_begin_clip()
                    final_hook = rules_localize_hook(final_hook)
                    cues = rules_localize_cues(cues, wrap_chars)
                    vo_ed_path = st.session_state.get("voiceover_audio_path")
                    with st.spinner(f"Rendering manual clip ({start:.1f}s → {end:.1f}s) from {src_label}..."):
                        saved_srt = render_video(
                            active_src_path, str(out), start, end,
                            aspect, resolution, crf,
                            logo=st.session_state.logo_path if add_logo else None,
                            cues=cues if cues else None,
                            hook_banner_text=final_hook,
                            hook_banner_duration=3.0 if hook_dur_opt.startswith("3s") else (8.0 if hook_dur_opt.startswith("8s") else 9999.0),
                            src_w=src_w_ed,
                            src_h=src_h_ed,
                            caption_font_size=int(st.session_state.onscreen_caption_size),
                            normalize_audio=False,
                            clip_index=clip_idx - 1,
                            srt_output_path=str(srt_out) if add_sub else None,
                            fit_mode=fit_mode_ed,
                            mute_original=bool(mute_ed),
                            voiceover_path=vo_ed_path if (vo_ed_path and Path(vo_ed_path).exists()) else None,
                            subtitle_accent_colour=st.session_state.get("subtitle_accent_colour", "Creator Yellow"),
                            logo_watermark_mode=wm_mode_ed,
                        )
                        clean_out = out.with_name(out.stem + "_clean.mp4")
                        try:
                            render_video(
                                active_src_path, str(clean_out), start, end, aspect, resolution, crf,
                                logo=None, cues=None, hook_banner_text="", hook_banner_duration=8.0,
                                src_w=src_w_ed, src_h=src_h_ed,
                                caption_font_size=int(st.session_state.onscreen_caption_size),
                                normalize_audio=False, clip_index=clip_idx - 1, srt_output_path=None,
                                fit_mode=fit_mode_ed, mute_original=bool(mute_ed), voiceover_path=None,
                            )
                        except Exception:
                            clean_out.unlink(missing_ok=True)
                    _owner = _owner_video_path(active_src_path)
                    _abs_a, _abs_b = float(start) + float(src_offset_ed), float(end) + float(src_offset_ed)
                    ledger_record([{"source": _owner, "start": _abs_a, "end": _abs_b}])
                    c_meta = {
                        "source_path": _owner, "abs_start": _abs_a, "abs_end": _abs_b,
                        "mode": "Manual Clip",
                        "source_video_name": src_vid_name,
                        "title": clip_name,
                        "source": src_label,
                        "start": start,
                        "end": end,
                        "source_offset": float(src_offset_ed),
                        "aspect": aspect,
                        "fit_mode": fit_mode_ed,
                        "logo_watermark_mode": wm_mode_ed if add_logo else "None",
                        "muted": bool(mute_ed),
                        "subtitles_burned_en": bool(add_sub and saved_srt),
                        "logo_burned": bool(add_logo and st.session_state.logo_path and Path(st.session_state.logo_path).exists()),
                        "hook": final_hook,
                        "hook_enabled": bool(final_hook),
                        "transcript_excerpt": spoken_now,
                    }
                    copy_pack = generate_multi_platform_copy(
                        brief=str(st.session_state.brief or ""),
                        analysis=st.session_state.brief_analysis,
                        clip_info=c_meta,
                        transcript_text=c_meta["transcript_excerpt"],
                        custom_instructions=str(st.session_state.caption_instructions or ""),
                        clip_index=clip_idx - 1,
                        caption_style="Hook / Viral",
                    ) if copy_wanted() else empty_copy_pack()
                    copy_pack = rules_finish_copy(copy_pack)
                    c_meta["rules"] = rules_snapshot(c_meta)
                    st.session_state.clips.append({
                        "name": f"{clip_name} ({aspect})", "path": str(out), "clean_path": str(out.with_name(out.stem + "_clean.mp4")), "srt_path": saved_srt,
                        "start": start, "end": end, "source_offset": float(src_offset_ed), "aspect": aspect, "resolution": resolution,
                        "meta": c_meta,
                        "caption_style": copy_pack["caption_style"],
                        "youtube": copy_pack["youtube"],
                        "instagram": copy_pack["instagram"],
                        "facebook": copy_pack["facebook"],
                        "caption": copy_pack["caption"],
                        "description": copy_pack["description"],
                    })
                    save_workspace_state(checkpoint_label="manual_clip_rendered")
                    st.success("Manual clip rendered and saved.")
                    _i_new = len(st.session_state.clips) - 1
                    st.session_state.clips[_i_new], _mm = maybe_apply_music(st.session_state.clips[_i_new])
                    st.session_state.clips[_i_new].setdefault("meta", {}).update(snapshot_preset_meta())
                    save_workspace_state(checkpoint_label="manual_clip_music")
                    if _mm:
                        st.info(_mm)
                    st.video(st.session_state.clips[_i_new]["path"])
                except Exception as exc:
                    st.error(f"Render error: {exc}")


# ----------------------------- PAGE 3: BRAND KIT & SETTINGS ------------
elif page == "Brand Kit & Settings":
    st.subheader("Brand Kit, Workspace Code, Save/Load Project State & System Health")

    h1, h2, h3 = st.columns(3)
    h1.metric("FFmpeg / FFprobe", "Ready" if ffmpeg_ready() else "Missing")
    h2.metric("Free Temp Disk", f"{avail_mb_now:.0f} MB" if avail_mb_now >= 0 else "Unknown")
    h3.metric("OpenAI Key", "Active" if get_openai_client() else "Fallback Mode")

    st.divider()
    st.markdown("### Load or Switch Workspace by Code")
    st.caption("Enter a Workspace Code to continue a workspace on this machine/server, or export/import the `.JSON` project state when moving across separate computers.")
    wc1, wc2 = st.columns([1.8, 1.0])
    with wc1:
        ws_code_bk = st.text_input("Workspace Code", value=st.session_state.get("workspace_key", ""), key="bk_ws_code_input")
    with wc2:
        st.write("")
        if st.button("🔑 Load Workspace Code", type="primary", width="stretch", key="bk_load_ws_code_btn"):
            ok_w, msg_w = load_workspace_by_code(ws_code_bk)
            if ok_w:
                st.success(msg_w)
                st.rerun()
            else:
                st.error(msg_w)

    st.divider()
    st.markdown("### Export & Import Project State (JSON)")
    st.caption("Save a portable JSON snapshot of your brief, analysis, clip windows, captions, looks and settings—or load one from another computer.")

    export_payload = _collect_state_payload(checkpoint_label="exported_json")
    st.download_button(
        "⬇ Export Project State (.JSON)",
        data=json.dumps(export_payload, ensure_ascii=False, indent=2).encode("utf-8"),
        file_name=f"{safe_name(st.session_state.get('project_name', 'clipstream'))}_{safe_name(st.session_state.get('workspace_key', 'ws'))}_state.json",
        mime="application/json",
        key="export_state_json_btn",
    )

    state_up = st.file_uploader("Import saved Project State (.JSON)", type=["json"], key="import_state_json_up")
    if state_up and st.button("📥 Apply Imported State", type="primary", key="apply_imported_state_btn"):
        try:
            loaded_obj = json.loads(state_up.getvalue().decode("utf-8"))
            if apply_state_payload(loaded_obj):
                save_workspace_state(checkpoint_label="imported_json")
                st.success("Project state imported and saved.")
                st.rerun()
            else:
                st.error("Invalid project state file.")
        except Exception as exc:
            st.error(f"Could not import state: {exc}")

    st.divider()
    render_srt_and_logo_beside(key_prefix="brandkit_beside", title="Brand Kit: SRT & Logo Side-by-Side")
    st.selectbox("Default Logo Watermark Mode", LOGO_WATERMARK_MODES, key="logo_watermark_mode")
    render_overlay_options("bk")
    render_look_studio("bk")
    render_presets_studio("bk")
    st.text_input("Brand Name", key="brand_name")
    st.text_input("Brand Accent Colour", key="brand_colour")


# ----------------------------- PAGE 4: SAVED WORK ----------------------
elif page == "Prompt Campaign":
    render_prompt_campaign()

elif page == "Plain Reshape":
    render_plain_reshape()

elif page == "Studio Tools":
    render_studio_tools()

elif page == "Saved Work":
    st.subheader("📁 Saved Work")
    st.caption(
        f"Everything is auto-saved in `{WORKSPACES_ROOT}`. Open any project to continue exactly where you stopped "
        "(videos, spots already used, clips, captions, settings)."
    )
    saved_items = list_saved_workspaces()
    if not saved_items:
        st.info("Nothing saved yet. Load a video and start clipping; your work is saved automatically.")
    else:
        newest_other = next((w for w in saved_items if not w["current"]), None)
        if newest_other and not slots_now and not st.session_state.get("clips"):
            if st.button(f"▶ Resume most recent: {newest_other['project_name']}", type="primary", key="sw_resume_latest_btn"):
                ok_r, msg_r = open_saved_workspace(newest_other["key"])
                if ok_r:
                    st.rerun()
                else:
                    st.error(msg_r)

        for w_item in saved_items:
            with st.container(border=True):
                info_col, act_col = st.columns([3.2, 1.2])
                with info_col:
                    tag = "  ·  🟢 **open now**" if w_item["current"] else ""
                    st.markdown(f"**{w_item['project_name']}**{tag}")
                    st.caption(
                        f"Code: `{w_item['key']}` · Saved: {w_item['saved_at'] or 'unknown'} "
                        f"({w_item['label'] or 'autosave'}) · {w_item['n_videos']} video(s) · {w_item['n_clips']} clip(s)"
                    )
                    if w_item["brief"]:
                        st.caption(f"Brief: {w_item['brief']}…")
                with act_col:
                    if st.button("📂 Open", disabled=w_item["current"], width="stretch", key=f"sw_open_{w_item['key']}"):
                        ok_o, msg_o = open_saved_workspace(w_item["key"])
                        if ok_o:
                            st.success(msg_o)
                            st.rerun()
                        else:
                            st.error(msg_o)

                if w_item["clips"]:
                    show_clips = st.toggle(
                        f"Preview & download {w_item['n_clips']} saved clip(s)",
                        key=f"sw_prev_{w_item['key']}",
                    )
                    if show_clips:
                        for c_i, sc in enumerate(w_item["clips"]):
                            st.markdown(f"**{c_i + 1}. {sc['name']}** {('· ' + sc['aspect']) if sc.get('aspect') else ''}")
                            st.video(sc["path"])
                            _safe_download_button(f"⬇ Download clip {c_i + 1}", sc["path"], Path(sc["path"]).name,
                                                  "video/mp4", f"sw_dl_{w_item['key']}_{c_i}")

                if not w_item["current"]:
                    with st.expander("Delete this saved project"):
                        sure = st.checkbox("Yes, permanently delete its videos and clips", key=f"sw_sure_{w_item['key']}")
                        if st.button("🗑️ Delete", disabled=not sure, key=f"sw_del_{w_item['key']}"):
                            shutil.rmtree(w_item["dir"], ignore_errors=True)
                            st.rerun()


# ----------------------------- SECTION 4–6: EXTRACTED CLIPS ------------
if page == "Videos Extracted":
    st.subheader("Videos Extracted")
    if st.session_state.get("ve_mode") not in (WATCH_MODE, EDIT_MODE):
        st.session_state["ve_mode"] = WATCH_MODE
    st.radio("View", [WATCH_MODE, EDIT_MODE], horizontal=True, key="ve_mode", label_visibility="collapsed")
    if st.session_state["ve_mode"] == WATCH_MODE:
        render_watch_theatre()
    else:
        st.caption("Upload SRT & logo side-by-side anytime (even after finishing a clip), stamp logo onto rendered clips, generate multi-platform captions, or burn subtitles.")
        render_import_clips_panel()
        render_srt_and_logo_beside(key_prefix="postclip_beside", title="Post-Clip SRT & Logo Upload (Side-by-Side)")

        if st.session_state.clips:
            st.divider()
            st.text_area(
                "Optional extra caption/CTA note for Section 4 captions",
                key="caption_instructions",
                height=70,
            )

            with st.expander("🧩 Quick presets · hooks, text watermark, Instagram-safe text, names", expanded=False):
                render_presets_studio("ve")
            render_caption_options_panel()
            render_qa_panel()

            sec4_style_col, sec4_gen_col, sec4_logo_btn_col, sec4_zip_col, sec4_clr_col = st.columns([1.0, 1.25, 1.15, 1.05, 0.8])
            with sec4_style_col:
                batch_cap_style = st.selectbox("Caption kind", CAPTION_STYLES, key="sec4_batch_caption_style")
            with sec4_gen_col:
                if st.button(f"✨ Generate '{batch_cap_style}' Captions for All Clips", key="gen_all_short_captions_btn", width="stretch"):
                    def write_copy(cl, i):
                        c_meta = cl.get("meta") or {"title": cl["name"], "start": cl["start"], "end": cl["end"]}
                        offset = float(c_meta.get("source_offset", 0.0) or 0.0)
                        t_seg = c_meta.get("transcript_excerpt") or transcript_slice(
                            transcript_for_clip(cl), float(cl["start"]) + offset, float(cl["end"]) + offset)
                        pack = generate_multi_platform_copy(
                            brief=str(st.session_state.brief or ""), analysis=st.session_state.brief_analysis,
                            clip_info=c_meta, transcript_text=t_seg,
                            custom_instructions=str(st.session_state.caption_instructions or ""),
                            clip_index=i, caption_style=batch_cap_style)
                        return {**cl, **pack}, "captions written"

                    run_clip_batch(range(len(st.session_state.clips)), write_copy, "Captions", "batch_captions")
                    st.rerun()
            with sec4_logo_btn_col:
                has_saved_logo = bool(st.session_state.get("logo_path") and Path(st.session_state["logo_path"]).exists())
                if st.button("🏷️ Stamp Logo on All Clips", disabled=not has_saved_logo, key="stamp_logo_all_btn", width="stretch"):
                    run_clip_batch(
                        range(len(st.session_state.clips)),
                        lambda c, _i: stamp_logo_onto_existing_clip(
                            c, st.session_state["logo_path"],
                            watermark_mode=st.session_state.get("logo_watermark_mode", "Standard Corner (Subtle)")),
                        "Logo", "logo_stamped_all")
                    st.rerun()
            with sec4_zip_col:
                short_zip_items = []
                for i, cl in enumerate(st.session_state.clips):
                    if Path(cl["path"]).exists():
                        short_zip_items.append((f"clip_{i+1}_{safe_name(cl['name'])}.mp4", clip_download_path(cl)))
                    if cl.get("srt_path") and Path(cl["srt_path"]).exists():
                        short_zip_items.append((f"clip_{i+1}_{safe_name(cl['name'])}.srt", cl["srt_path"]))
                if short_zip_items:
                    manifest_txt = build_clips_manifest_text(st.session_state.clips, st.session_state.get("project_name", "My campaign"))
                    _lazy_zip_button("📦 Download All Clips + Copy (.ZIP)", short_zip_items, f"{safe_name(st.session_state.project_name)}_clips.zip", "wf_dl_all_shorts_zip", manifest_text=manifest_txt, width="stretch")
            with sec4_clr_col:
                if st.button("🗑️ Clear All Clips", key="clear_all_clips_btn", width="stretch"):
                    clear_rendered_clips_only()
                    st.rerun()

            for idx, cl in enumerate(st.session_state.clips):
                with st.container(border=True):
                    c_vid, c_cap = st.columns([1.2, 1.4], gap="large")
                    actual_sec = round(float(cl["end"]) - float(cl["start"]), 1)
                    c_meta = cl.get("meta") or {}
                    clip_mode = c_meta.get("mode") or "Clip"
                    moments_list = c_meta.get("moments") or []
                    src_vid_tag = f" · Source: `{c_meta['source_video_name']}`" if c_meta.get("source_video_name") else ""
                    with c_vid:
                        head_c1, head_c2 = st.columns([3.2, 1.0])
                        with head_c1:
                            st.markdown(f"**Clip {idx + 1} [{clip_mode}]: {cl['name']}**")
                        with head_c2:
                            if st.button("✖ Delete", key=f"del_single_clip_{idx}", width="stretch"):
                                st.session_state.clips.pop(idx)
                                save_workspace_state(checkpoint_label="deleted_clip")
                                st.rerun()

                        mute_tag = " · Muted Audio" if c_meta.get("muted") else ""
                        sub_tag = " · EN Subtitles Burned" if c_meta.get("subtitles_burned_en") else ""
                        logo_tag = " · Logo Stamped" if c_meta.get("logo_applied_post_render") else ""
                        if moments_list:
                            m_txt = " + ".join(f"{float(m['start']):.0f}s–{float(m['end']):.0f}s" for m in moments_list)
                            st.caption(f"Stitched: {m_txt} ({actual_sec:.1f}s total) · {cl['aspect']} · {cl['resolution']}{src_vid_tag}{mute_tag}{sub_tag}{logo_tag}")
                        else:
                            st.caption(f"{fmt_time(cl['start'])} → {fmt_time(cl['end'])} ({actual_sec:.1f}s) · {cl['aspect']} · {cl['resolution']}{src_vid_tag}{mute_tag}{sub_tag}{logo_tag}")
                        if Path(cl["path"]).exists():
                            st.video(cl["path"])
                            if st.session_state.get("logo_path") and Path(st.session_state["logo_path"]).exists():
                                if st.button(f"🏷️ Stamp Uploaded Logo on Clip {idx+1}", key=f"stamp_logo_one_{idx}", width="stretch"):
                                    with st.spinner(f"Applying logo to Clip {idx+1}..."):
                                        st.session_state.clips[idx], msg_l = stamp_logo_onto_existing_clip(
                                            cl,
                                            st.session_state["logo_path"],
                                            watermark_mode=st.session_state.get("logo_watermark_mode", "Standard Corner (Subtle)"),
                                        )
                                    save_workspace_state(checkpoint_label=f"logo_clip_{idx+1}")
                                    st.success(msg_l)
                                    st.rerun()

                            with st.expander(f"Add a separate SRT for Clip {idx+1}"):
                                st.caption("Upload an SRT timed from 00:00 for this extracted clip.")
                                clip_srt_up = st.file_uploader("Clip-specific SRT", type=["srt"], key=f"clip_srt_upload_{idx}")
                                if clip_srt_up and st.button("Use SRT for This Clip", key=f"apply_clip_srt_{idx}"):
                                    try:
                                        clip_srt_path = save_upload(clip_srt_up, suffix=".srt")
                                        clip_srt_cues = parse_srt_file(clip_srt_path)
                                        clip_dur = float(probe_video(cl["path"]).get("duration") or (float(cl["end"]) - float(cl["start"])))
                                        clip_srt_cues = [(a, b, t) for a, b, t in clip_srt_cues if a < clip_dur and b > 0]
                                        if not clip_srt_cues:
                                            raise ValueError("SRT timestamps do not overlap this clip.")
                                        st.session_state.clips[idx]["external_srt_path"] = str(clip_srt_path)
                                        st.session_state.clips[idx]["external_srt_name"] = clip_srt_up.name
                                        save_workspace_state(checkpoint_label="clip_srt")
                                        st.success(f"Loaded {len(clip_srt_cues)} cues for this clip.")
                                    except Exception as exc:
                                        st.error(f"Could not load clip SRT: {exc}")
                            render_clip_sound_controls(idx, "edit")
                            render_download_center(idx, "edit")
                    with c_cap:
                        st.markdown(f"**Clip {idx+1} Captions** · Current kind: `{cl.get('caption_style', 'Hook / Viral')}`")
                        k_col, b_col = st.columns([1.2, 1.3])
                        with k_col:
                            cur_style_idx = CAPTION_STYLES.index(cl["caption_style"]) if cl.get("caption_style") in CAPTION_STYLES else 0
                            chosen_style = st.selectbox(
                                f"Caption kind (Clip {idx+1})",
                                CAPTION_STYLES,
                                index=cur_style_idx,
                                key=f"clip_cap_kind_{idx}",
                            )
                        with b_col:
                            st.write("")
                            if st.button(
                                f"✨ Generate {chosen_style}",
                                type="primary",
                                width="stretch",
                                key=f"get_cap_short_{idx}",
                            ):
                                t_seg = c_meta.get("transcript_excerpt") or transcript_slice(st.session_state.transcript, cl["start"], cl["end"])
                                with st.spinner(f"Writing {chosen_style} copy for Clip {idx+1}..."):
                                    pack = generate_multi_platform_copy(
                                        brief=str(st.session_state.brief or ""),
                                        analysis=st.session_state.brief_analysis,
                                        clip_info=c_meta,
                                        transcript_text=t_seg,
                                        custom_instructions=str(st.session_state.caption_instructions or ""),
                                        clip_index=idx,
                                        caption_style=chosen_style,
                                    )
                                    st.session_state.clips[idx].update(pack)
                                    save_workspace_state(checkpoint_label=f"clip_{idx+1}_caption")

                        t_yt, t_ig, t_fb, t_x = st.tabs(["YouTube", "Instagram", "Facebook", "X (Twitter)"])
                        with t_yt:
                            yt_val = st.text_area(
                                f"YouTube Title & Description (Clip {idx+1})",
                                value=cl.get("youtube") or cl.get("description", ""),
                                height=135,
                                key=f"yt_area_{idx}",
                            )
                            st.session_state.clips[idx]["youtube"] = yt_val
                            st.session_state.clips[idx]["description"] = yt_val
                        with t_ig:
                            ig_val = st.text_area(
                                f"Instagram Caption (Clip {idx+1})",
                                value=cl.get("instagram") or cl.get("caption", ""),
                                height=135,
                                key=f"ig_area_{idx}",
                            )
                            st.session_state.clips[idx]["instagram"] = ig_val
                            st.session_state.clips[idx]["caption"] = ig_val
                        with t_fb:
                            fb_val = st.text_area(
                                f"Facebook Caption (Clip {idx+1})",
                                value=cl.get("facebook") or cl.get("caption", ""),
                                height=135,
                                key=f"fb_area_{idx}",
                            )
                            st.session_state.clips[idx]["facebook"] = fb_val
                        with t_x:
                            x_val = st.text_area(
                                f"X (Twitter) Caption (Clip {idx+1})",
                                value=cl.get("x", ""),
                                height=135,
                                key=f"x_area_{idx}",
                            )
                            st.session_state.clips[idx]["x"] = x_val

                        render_fast_voice_reader(
                            f"YouTube: {cl.get('youtube', '')}\nInstagram: {cl.get('instagram', '')}\nFacebook: {cl.get('facebook', '')}".strip(),
                            label=f"🔊 Fast Read Clip {idx+1} Copy",
                            uid=f"short_{idx}",
                        )
        else:
            st.info("No clips have been extracted in this session yet. Go to Campaign & Auto-Clipper or Manual Clipper to create your first clip.")

        # Section 5: Subtitles
        st.divider()
        st.subheader("Section 5 · Creator-Style English Captions & Burn-In")
        st.caption("Tip: full control of caption colours, bold, position and the hook banner lives in **Look Studio** (Brand Kit & Settings, or Section 3).")
        render_overlay_options("ve")
        s5_c1, s5_c2, s5_c3, s5_c4 = st.columns([1.25, 1.0, 1.2, 1.15])
        with s5_c1:
            st.caption("Subtitles for new clips: use the switchboard above.")
        with s5_c2:
            st.selectbox("Subtitle Language", ["English (Default)"], key="subtitle_language")
        with s5_c3:
            s5_font_sz = st.slider(
                "Caption size",
                20, 48, max(20, min(48, int(st.session_state.get("onscreen_caption_size", 32)))),
                key="onscreen_caption_size",
            )
        with s5_c4:
            st.selectbox(
                "Highlight colour preset", list(SUBTITLE_ACCENT_PALETTE.keys()),
                key="subtitle_accent_colour", on_change=_sync_accent_from_preset,
            )
            st.selectbox("Caption look", CAPTION_LOOKS, key="caption_look")

        if st.session_state.clips:
            s5_target_options = ["All Extracted Clips"] + [f"Clip {i+1}: {c['name']}" for i, c in enumerate(st.session_state.clips)]
            s5_act1, s5_act2 = st.columns([1.4, 1.2])
            with s5_act1:
                s5_target = st.selectbox("Target clip(s) for burn-in", s5_target_options, key="s5_burn_target_sel")
            with s5_act2:
                st.write("")
                burn_now_clicked = st.button("🔥 Burn In Uploaded / Generated Subtitles", type="primary", width="stretch", key="s5_burn_now_btn")

            if burn_now_clicked:
                indices = list(range(len(st.session_state.clips))) if s5_target == "All Extracted Clips" else [int(s5_target.split(":")[0].replace("Clip", "").strip()) - 1]
                def burn(clip, _i):
                    ext = clip.get("external_srt_path")
                    supplied = parse_srt_file(ext) if ext and Path(ext).exists() else None
                    return burn_subtitles_into_clip(
                        clip_rec=clip, transcript=transcript_for_clip(clip), caption_font_size=int(s5_font_sz),
                        subtitle_accent_colour=st.session_state.get("subtitle_accent_colour", "Creator Yellow"),
                        supplied_cues=supplied)

                run_clip_batch(indices, burn, "Subtitle burn-in", "subtitles_burned")
                st.rerun()

        else:
            st.caption("Generate or manually render a clip first, then burn English subtitles into your clip(s) here.")

        # Stage 6: Audio & Voiceover
        st.divider()
        st.subheader("Stage 6 · Mute Video Override & Voiceover Inside")
        st.caption("Already extracted a clip? You can mute it, or turn its sound back on, any time from **Videos Extracted**.")
        s6_c1, s6_c2 = st.columns([1.0, 1.4])
        with s6_c1:
            st.checkbox("Mute original video audio", key="mute_original_audio")
            vo_mode_s6 = st.radio(
                "Voiceover source inside video",
                ["Uploaded Voice Track", "Readout Script / Hook Voiceover"],
                key="voiceover_source_mode",
            )
        with s6_c2:
            if vo_mode_s6 == "Uploaded Voice Track":
                vo_up_s6 = st.file_uploader(
                    "Upload voiceover audio (MP3, WAV, M4A, AAC, OGG)",
                    type=["mp3", "wav", "m4a", "aac", "ogg"],
                    key="s6_voiceover_up",
                )
                if vo_up_s6:
                    saved_vo = save_upload(vo_up_s6)
                    st.session_state["voiceover_audio_path"] = str(saved_vo)
                    st.session_state["voiceover_audio_name"] = vo_up_s6.name
                    save_workspace_state(checkpoint_label="vo_uploaded")
                if st.session_state.get("voiceover_audio_path") and Path(st.session_state["voiceover_audio_path"]).exists():
                    st.caption(f"Active voiceover file: **{st.session_state.get('voiceover_audio_name') or Path(st.session_state['voiceover_audio_path']).name}**")
                    st.audio(st.session_state["voiceover_audio_path"])
            else:
                vo_script_s6 = st.text_area(
                    "Voiceover script to read inside the video",
                    key="voiceover_script_text",
                    height=80,
                    placeholder="Type what you want read over the muted/clipped video...",
                )
                render_fast_voice_reader(
                    vo_script_s6 or (st.session_state.brief[:500]),
                    label="🔊 Preview Voiceover Readout",
                    uid="stage6_s6_vo",
                )

        st.divider()
        render_caption_editor()

        st.divider()
        render_pro_editor()

        st.divider()
        render_stage7_music()


render_footer()
autosave_workspace()
