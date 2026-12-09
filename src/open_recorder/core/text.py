"""Text clips: words on the canvas, with no file behind them.

A text clip holds its words and a style. The editor page draws it (the browser shapes Arabic and
mixed scripts properly), live in the preview and as a transparent PNG for the export, cached under
.openrecorder/cache/text/<key>.png. The key covers everything that changes the picture, so an edit
draws a new image and an unchanged clip is never drawn twice.

Markup in the words: *word* colours that word with the style's accent, {word} makes it big, a new
line starts a line. With Tajawal, Latin words are set in Inter (a touch smaller) and kept in order."""
from __future__ import annotations

import hashlib
import json

FONTS = ("Tajawal", "Inter")

# Sizes are fractions of the canvas's shorter side (or of the font size), so a text keeps its look
# when the canvas shape changes. The defaults are a caption: white, bold, a thin dark outline.
DEFAULTS: dict = {
    "font": "Tajawal",        # Tajawal (Arabic and Latin) or Inter; Latin words in Arabic text use Inter
    "size": 0.054,            # font size / the canvas's shorter side (58 px on a 1080-wide canvas)
    "weight": 700,
    "color": "#ffffff",
    "accent": "#2F6BFF",      # the colour of *word*
    "outline": 0.04,          # outline width / font size; 0 = none
    "outline_color": "#000000",
    "shadow": True,
    "background": "",         # a colour for a rounded pill behind the words; empty = none
    "align": "center",        # left, center, right
    "line_height": 1.3,
    "wrap": True,             # False: always one line (captions)
}

_RANGES = {"size": (0.005, 0.5), "weight": (100, 900), "outline": (0.0, 0.3), "line_height": (0.8, 3.0)}


def _colour(value, fallback: str) -> str:
    v = str(value or "").strip()
    if v == "" and fallback == "":
        return ""
    ok = v.startswith("#") and len(v) in (4, 7, 9) and all(c in "0123456789abcdefABCDEF" for c in v[1:])
    return v if ok else fallback


def normalize(style: dict | None) -> dict:
    """The full style: defaults filled in, unknown keys dropped, numbers held in range."""
    out = dict(DEFAULTS)
    for key, value in (style or {}).items():
        if key not in DEFAULTS or value is None:
            continue
        if key in _RANGES:
            lo, hi = _RANGES[key]
            try:
                out[key] = min(max(float(value), lo), hi)
            except (TypeError, ValueError):
                continue
            if key == "weight":
                out[key] = int(round(out[key] / 100) * 100)
        elif key == "font":
            out[key] = value if value in FONTS else DEFAULTS["font"]
        elif key == "align":
            out[key] = value if value in ("left", "center", "right") else "center"
        elif key in ("shadow", "wrap"):
            out[key] = bool(value)
        elif key in ("color", "accent", "outline_color"):
            out[key] = _colour(value, DEFAULTS[key])
        elif key == "background":
            out[key] = _colour(value, "")
    return out


def box_px(transform, cw: int, ch: int) -> tuple[int, int]:
    """The text box in canvas pixels, even, as the export lays it."""
    even = lambda v: max(2, int(round(v / 2)) * 2)
    return even(transform.w * cw), even(transform.h * ch)


def key(text: str, style: dict, w: int, h: int, cw: int, ch: int) -> str:
    """What the drawn image depends on: the words, the full style, the box and the canvas size."""
    data = json.dumps({"t": text, "s": normalize(style), "w": w, "h": h, "c": [cw, ch], "v": 1},
                      sort_keys=True, ensure_ascii=False)
    return hashlib.sha1(data.encode("utf-8")).hexdigest()[:20]


def spec(clip, cw: int, ch: int) -> dict:
    """Everything the page needs to draw one text clip."""
    w, h = box_px(clip.transform, cw, ch)
    return {"key": key(clip.text, clip.style, w, h, cw, ch), "text": clip.text, "style": normalize(clip.style),
            "w": w, "h": h, "canvas": [cw, ch]}
