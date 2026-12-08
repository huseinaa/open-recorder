"""Where a layer goes by default, for each canvas shape.

16:9  the screen fills the frame; the face is a circle bottom-left, 300 px at 1080p, 25 px in
9:16  the split: the screen fits across the top, the face sits in a tall rounded rectangle under it, its
      bottom on the line a phone app's caption area starts. A camera-only recording fills the frame.
1:1, 4:5  the screen fits; the face is a circle bottom-left

named() gives the other layouts the AI (and the user) can switch to for a stretch of time: face, split,
screen_first, hard, default."""
from __future__ import annotations

from .model import Media, Sequence, Transform

FACE_FRACTION_LANDSCAPE = 300 / 1080   # of the canvas height
FACE_FRACTION_PORTRAIT = 0.40          # of the canvas width
MARGIN_FRACTION = 25 / 1080            # of the shorter side
PORTRAIT_SCREEN_TOP = 0.14             # below the part a phone app covers
SAFE_BOTTOM = 0.75                     # 9:16: below this a phone app's caption and buttons cover the picture
FACE_RECT = 600 / 780                  # the face rectangle's width / height (a wide square crops a face badly)
FACE_RADIUS = 0.075                    # its corner, as a fraction of its shorter side
GAP = 0.015                            # between the screen and the face rectangle, of the canvas height
CORNER_X, CORNER_Y = 0.07, 0.15        # screen first: the face top left, inside the edges a phone app hides
CORNER_W = 0.26                        # its width, of the canvas width
LAYOUTS = ("default", "face", "split", "screen_first", "hard")


def _portrait(seq: Sequence) -> bool:
    w, h = seq.size
    return h > w


def _tall(seq: Sequence) -> bool:
    """9:16 (not 4:5): the canvases that get the split with the face rectangle."""
    w, h = seq.size
    return h / w > 1.5


def _rect(seq: Sequence, x: float, y: float, height: float) -> Transform:
    """A face rectangle of this height (fraction of the canvas height) at x, y; x None = centered."""
    w, h = seq.size
    width = height * h * FACE_RECT / w
    return Transform(x=(1 - width) / 2 if x is None else x, y=y, w=width, h=height,
                     fit="cover", mask="square", radius=FACE_RADIUS)


def face(seq: Sequence, with_screen: bool = True, screen_media: Media | None = None) -> Transform:
    w, h = seq.size
    if _tall(seq):
        if not with_screen:
            return Transform(fit="cover")
        top = screen(seq, screen_media)
        y0 = top.y + top.h + GAP
        return _rect(seq, None, y0, SAFE_BOTTOM - y0)
    side = FACE_FRACTION_PORTRAIT * w if _portrait(seq) else FACE_FRACTION_LANDSCAPE * min(w, h)
    margin = MARGIN_FRACTION * min(w, h)
    return Transform(x=margin / w, y=(h - side - margin) / h, w=side / w, h=side / h,
                     fit="cover", mask="circle")


def screen(seq: Sequence, media: Media | None = None) -> Transform:
    w, h = seq.size
    if not _portrait(seq):
        return Transform(fit="contain")
    aspect = media.aspect if media else 16 / 9
    box_h = w / aspect
    return Transform(x=0.0, y=PORTRAIT_SCREEN_TOP, w=1.0, h=box_h / h, fit="contain")


def full(seq: Sequence) -> Transform:
    return Transform(fit="contain")


def picture(t: Transform, mw: float, mh: float, bw: float, bh: float) -> tuple[float, float, float, float]:
    """Where the picture sits inside its box (x, y, w, h in box pixels), crop included. The same
    sums run in the page (store.js picture), so the preview and the export agree."""
    base = max(bw / mw, bh / mh) if t.fit == "cover" else min(bw / mw, bh / mh)
    pw, ph = mw * base * t.zoom, mh * base * t.zoom
    return (bw - pw) * t.pan_x, (bh - ph) * t.pan_y, pw, ph


def for_media(seq: Sequence, media: Media, role: str = "", with_screen: bool = True) -> Transform:
    """The default box for a clip of this media on a lane with this role."""
    if role == "face" or media.role == "camera":
        return face(seq, with_screen)
    if role == "screen" or media.role == "screen":
        return screen(seq, media)
    return full(seq)


def named(seq: Sequence, name: str, role: str, media: Media | None = None, with_screen: bool = True) -> Transform:
    """The box of a face or screen clip in one of the LAYOUTS.
    face          the face fills the frame, the screen is hidden under it
    split         9:16: the screen across the top, the face rectangle under it (elsewhere: the default)
    screen_first  the screen matters most: 9:16 the face small at the top left with the screen under it;
                  elsewhere the default (the screen full, the face in its bubble)
    hard          the face and the screen edge to edge, half the frame each (9:16 screen on top), no mask
    default       the canvas default (for_media)"""
    if name not in LAYOUTS:
        raise ValueError(f"layout must be one of {', '.join(LAYOUTS)}")
    is_face = role == "face" or (media is not None and media.role == "camera")
    tall = _tall(seq)
    if name == "face":
        return Transform(fit="cover") if is_face else Transform(**{**screen(seq, media).__dict__, "opacity": 0.0})
    if name == "hard":
        if tall:
            return Transform(y=0.5, h=0.5, fit="cover") if is_face else Transform(h=0.5, fit="cover")
        return Transform(x=0.5, w=0.5, fit="cover") if is_face else Transform(w=0.5, fit="cover")
    if name == "screen_first" and tall:
        w, h = seq.size
        fh = CORNER_W * w / FACE_RECT / h
        if is_face:
            return _rect(seq, CORNER_X, CORNER_Y, fh)
        aspect = media.aspect if media else 16 / 9
        return Transform(x=0.0, y=CORNER_Y + fh + 0.02, w=1.0, h=w / aspect / h, fit="contain")
    if name == "split" and tall:
        return face(seq, True, None) if is_face else screen(seq, media)
    if media is None:
        return face(seq, with_screen) if is_face else screen(seq)
    return for_media(seq, media, role, with_screen)


def blur_box() -> Transform:
    """A blur clip starts as a box in the middle of the frame for the user to drag."""
    return Transform(x=0.35, y=0.35, w=0.3, h=0.3, fit="cover")


def refit(t: Transform, old: Sequence, new: Sequence) -> Transform:
    """Keep a box's shape and centre when the canvas changes shape, scaled to still fit."""
    ow, oh = old.size
    nw, nh = new.size
    if (ow, oh) == (nw, nh):
        return t
    bw, bh = t.w * ow, t.h * oh
    cx, cy = t.x + t.w / 2, t.y + t.h / 2
    scale = min(nw / ow, nh / oh)
    if t.w >= 0.999 and t.h >= 0.999:  # a full-frame layer stays full frame
        return Transform(**{**t.__dict__})
    w, h = bw * scale / nw, bh * scale / nh
    x = min(max(cx - w / 2, 0.0), 1.0 - w)
    y = min(max(cy - h / 2, 0.0), 1.0 - h)
    return Transform(**{**t.__dict__, "x": x, "y": y, "w": w, "h": h})
