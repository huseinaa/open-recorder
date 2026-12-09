"""Ops on how a clip looks and sounds: its box on the canvas, mask, opacity, volume, blur
strength, links, and the canvas shape itself."""
from __future__ import annotations

from .. import layout
from .. import layout as _layouts
from ..layout import LAYOUTS
from ..model import ASPECTS, FITS, MASKS, Project, Sequence, new_id
from ..timeline import EPS
from .registry import OpError, op
from .util import get, ids, split_clip


def _clamp(v, lo, hi):
    return min(max(float(v), lo), hi)


@op("set_transform")
def set_transform(p: Project, clips, x: float | None = None, y: float | None = None, w: float | None = None,
                  h: float | None = None, fit: str | None = None, opacity: float | None = None,
                  zoom: float | None = None, pan_x: float | None = None, pan_y: float | None = None):
    """Place a clip's box: x, y, w, h are fractions of the canvas (0 to 1, the box may hang off).
    zoom, pan_x, pan_y crop the picture inside the box without moving the box."""
    for cid in ids(clips):
        _, clip = get(p, cid)
        t = clip.transform
        for key, value in (("x", x), ("y", y)):
            if value is not None:
                setattr(t, key, _clamp(value, -1.0, 2.0))
        for key, value in (("w", w), ("h", h)):
            if value is not None:
                setattr(t, key, _clamp(value, 0.02, 3.0))
        if fit is not None:
            if fit not in FITS:
                raise OpError(f"fit must be one of {', '.join(FITS)}")
            t.fit = fit
        if opacity is not None:
            t.opacity = _clamp(opacity, 0.0, 1.0)
        if zoom is not None:
            t.zoom = _clamp(zoom, 0.2, 20.0)
        for key, value in (("pan_x", pan_x), ("pan_y", pan_y)):
            if value is not None:
                setattr(t, key, _clamp(value, 0.0, 1.0))
    return None


@op("set_mask")
def set_mask(p: Project, clips, mask: str, radius: float | None = None):
    """circle or square makes the box square (same centre, same height on screen)."""
    if mask not in MASKS:
        raise OpError(f"mask must be one of {', '.join(MASKS)}")
    cw, ch = p.sequence.size
    for cid in ids(clips):
        _, clip = get(p, cid)
        t = clip.transform
        t.mask = mask
        if radius is not None:
            t.radius = _clamp(radius, 0.0, 0.5)
        if mask != "none":
            side = min(t.w * cw, t.h * ch)
            cx, cy = t.x + t.w / 2, t.y + t.h / 2
            t.w, t.h = side / cw, side / ch
            t.x, t.y = cx - t.w / 2, cy - t.h / 2
            t.fit = "cover"
    return f"mask {mask} on {len(ids(clips))} clip(s)"


def has_screen(p: Project) -> bool:
    return any(p.clip_role(c) == "screen" and c.video for _, c in p.clips())


@op("set_layout")
def set_layout(p: Project, start: float, end: float, layout: str = "split"):
    """One of the named layouts (face, split, screen_first, hard, default) for the face and screen clips
    between start and end: they are split at both times (linked halves stay linked) and the pieces inside
    get that layout's boxes."""
    name = layout
    if name not in LAYOUTS:
        raise OpError(f"layout must be one of {', '.join(LAYOUTS)}")
    start, end = float(start), float(end)
    if end - start < 0.05:
        raise OpError("set_layout needs end after start")
    lanes = [ln for ln in p.lanes if any(p.clip_role(c) in ("face", "screen") and c.video for c in ln.clips)]
    if not lanes:
        raise OpError("no face or screen lane to lay out")
    for lane in lanes:
        if lane.locked:
            raise OpError("This lane is locked")
    for t in (start, end):
        links: dict[str, str] = {}
        for lane in lanes:
            for clip in list(lane.clips):
                if p.clip_role(clip) in ("face", "screen") and clip.video:
                    split_clip(lane, clip, t, links)
            lane.clips.sort(key=lambda c: c.start)
    screens, n = has_screen(p), 0
    for lane in lanes:
        for clip in lane.clips:
            if (p.clip_role(clip) in ("face", "screen") and clip.video
                    and clip.start >= start - EPS and clip.end <= end + EPS):
                clip.transform = _layouts.named(p.sequence, name, p.clip_role(clip), p.media.get(clip.media), screens)
                n += 1
    return f"layout {name} on {n} clip(s) from {start:.2f}s to {end:.2f}s"


@op("reset_layout")
def reset_layout(p: Project, clips=None):
    """Put clips back in their default place for this canvas shape (all face and screen clips
    when none are named)."""
    targets = [get(p, cid) for cid in ids(clips)] if clips else \
        [(lane, c) for lane, c in p.clips() if p.clip_role(c) in ("face", "screen") and c.video]
    screens = has_screen(p)
    for lane, clip in targets:
        m = p.media.get(clip.media)
        if clip.effect in ("blur", "text") or m is None:
            continue
        clip.transform = layout.for_media(p.sequence, m, p.clip_role(clip), screens)
    return f"reset the layout of {len(targets)} clip(s)"


@op("set_volume")
def set_volume(p: Project, clips, volume: float):
    for cid in ids(clips):
        _, clip = get(p, cid)
        clip.volume = _clamp(volume, 0.0, 2.0)
    return None


@op("set_text")
def set_text(p: Project, clips, text: str | None = None, style: dict | None = None):
    """Change a text clip's words and/or style (the style keys given are merged into its own)."""
    from .. import text as texts
    for cid in ids(clips):
        lane, clip = get(p, cid)
        if clip.effect != "text":
            raise OpError(f"{cid} is not a text clip")
        if lane.locked:
            raise OpError("a locked lane cannot change")
        if text is not None:
            clip.text = str(text)
        if style:
            full = texts.normalize({**clip.style, **style})
            clip.style = {k: v for k, v in full.items() if v != texts.DEFAULTS[k]}
    return None


@op("set_blur")
def set_blur(p: Project, clips, strength: float):
    for cid in ids(clips):
        lane, clip = get(p, cid)
        if clip.effect != "blur":
            raise OpError(f"{cid} is not a blur")
        clip.strength = _clamp(strength, 1.0, 100.0)
    return None


@op("link")
def link(p: Project, clips):
    targets = {c.id: c for cid in ids(clips) for c in p.linked(get(p, cid)[1])}
    if len(targets) < 2:
        raise OpError("link needs two clips or more")
    shared = new_id("link")
    for clip in targets.values():
        clip.link = shared
        clip.explicit_link = True
    return f"linked {len(targets)} clips"


@op("restore_link")
def restore_link(p: Project, clip: str):
    _, selected = get(p, clip)
    if not selected.link or selected.explicit_link:
        raise OpError("This clip has no saved link to restore")
    return link(p, [c.id for _, c in p.clips() if c.link == selected.link and not c.explicit_link])


@op("unlink")
def unlink(p: Project, clips):
    for cid in ids(clips):
        for clip in p.linked(get(p, cid)[1]):
            clip.link = ""
            clip.explicit_link = False
    return None


@op("set_sequence")
def set_sequence(p: Project, aspect: str | None = None, fps: int | None = None, relayout: bool = False):
    """Change the canvas shape. Boxes keep their shape and centre; relayout puts the face and
    screen back in this shape's default place."""
    old = Sequence(p.sequence.aspect, p.sequence.fps)
    if aspect is not None:
        if aspect not in ASPECTS:
            raise OpError(f"aspect must be one of {', '.join(ASPECTS)}")
        p.sequence.aspect = aspect
    if fps is not None:
        p.sequence.fps = int(_clamp(fps, 10, 60))
    for _, clip in p.clips():
        clip.transform = layout.refit(clip.transform, old, p.sequence)
    if relayout:
        reset_layout(p)
    return f"canvas {p.sequence.aspect}"
