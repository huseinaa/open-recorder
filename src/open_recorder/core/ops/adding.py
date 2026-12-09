"""Ops that put things on the timeline: a file, a whole recording (screen + face), a blur, and
pulling a clip's sound onto its own lane."""
from __future__ import annotations

import copy

from .. import layout
from ..model import FITS, IMAGE_SECONDS, Clip, Media, Project, Transform, new_id
from ..timeline import is_free, lane_end
from .lanes import make_lane
from .registry import OpError, op
from .util import MIN_CLIP, get, get_lane, insert as insert_clip, place_in_gaps, r, splice_time


def _media(p: Project, key: str):
    m = p.media.get(key)
    if m is None:
        raise OpError(f"no media '{key}' in this project")
    return m


def _free_lane(p: Project, kind: str, start: float, end: float):
    """The first unlocked lane with room, or a new lane."""
    for lane in p.lanes:
        if not lane.locked and is_free(lane, start, end):
            return lane
    return make_lane(p, kind)


def _file_clip(p: Project, m: Media, start: float, src_in: float, src_out: float) -> Clip:
    return Clip(id=new_id("clip"), media=m.key, start=r(max(0.0, start)), src_in=r(src_in), src_out=r(src_out),
                video=m.has_video, audio=m.has_audio, role="face" if m.role == "camera" else m.role,
                transform=layout.for_media(p.sequence, m))


@op("add_clip")
def add_clip(p: Project, media: str, lane: str | None = None, start: float | None = None,
             src_in: float = 0.0, src_out: float | None = None, x: float | None = None, y: float | None = None,
             w: float | None = None, h: float | None = None, fit: str | None = None, insert: bool = False,
             gap_only: bool = False):
    """Put a file on any lane. insert=True makes room across unlocked lanes.
    Without a start: at the end of that lane. x y w h (fractions of the canvas) place it as it lands,
    for an image that floats over the face or covers the frame."""
    m = _media(p, media)
    src_in = max(0.0, float(src_in))
    if src_out is None:
        src_out = src_in + (IMAGE_SECONDS if m.kind == "image" else max(0.0, m.duration - src_in))
    src_out = float(src_out) if m.kind == "image" else min(float(src_out), m.duration or float(src_out))
    if src_out - src_in < MIN_CLIP:
        raise OpError("the clip would be empty")
    kind = "audio" if m.kind == "audio" else "video"
    if lane:
        target = get_lane(p, lane)
    at = float(start) if start is not None else None
    if not lane:
        target = _free_lane(p, kind, at or 0.0, (at or 0.0) + (src_out - src_in)) if at is not None \
            else next((ln for ln in p.lanes if not ln.locked), None) or make_lane(p, kind)
    if at is None:
        at = lane_end(target)
    clip = _file_clip(p, m, at, src_in, src_out)
    if target.locked:
        raise OpError("This lane is locked")
    t = clip.transform
    for key, value in (("x", x), ("y", y), ("w", w), ("h", h)):
        if value is not None:
            setattr(t, key, min(max(float(value), -1.0 if key in "xy" else 0.02), 2.0 if key in "xy" else 3.0))
    if fit is not None:
        if fit not in FITS:
            raise OpError(f"fit must be one of {', '.join(FITS)}")
        t.fit = fit
    if gap_only:
        place_in_gaps([(target, clip)])
    else:
        if insert:
            splice_time(p, clip.start, clip.start, clip.duration)
        insert_clip(target, clip)
    return f"added {m.key} on {target.id} at {clip.start:.2f}s ({clip.id})"


@op("add_media_batch")
def add_media_batch(p: Project, media: list[str], lane: str | None = None, start: float | None = None,
                    fallback: bool = False):
    """Place source files end to end on one lane, optionally using a new top lane for a blocked drop."""
    if not media:
        return
    at = p.duration if start is None else r(max(0.0, start))
    clips = []
    for key in media:
        m = _media(p, key)
        duration = IMAGE_SECONDS if m.kind == "image" else m.duration
        if duration < MIN_CLIP:
            raise OpError(f"{key}: the clip would be empty")
        clip = _file_clip(p, m, at, 0.0, duration)
        clips.append(clip)
        at = clip.end

    if lane:
        target = p.lane(lane) if fallback else get_lane(p, lane)
        if fallback and (target is None or target.locked or not is_free(target, clips[0].start, at)):
            target = make_lane(p, "video", index=0)
    else:
        target = next((ln for ln in p.lanes if not ln.locked and not ln.hidden), None) if start is None else None
        if target is None:
            target = make_lane(p, "video", index=len(p.lanes))
    place_in_gaps([(target, clip) for clip in clips])
    return f"added {len(clips)} clip(s) on {target.id}"


def _role_lane(p: Project, role: str):
    lane = p.lane_by_role(role)
    if lane:
        return lane
    index = None
    if role == "screen":
        face = p.lane_by_role("face")
        index = p.lanes.index(face) + 1 if face else None
    return make_lane(p, "video", role=role, index=index)


@op("add_recording")
def add_recording(p: Project, recording: str, start: float | None = None, insert: bool = False,
                  gap_only: bool = False):
    """Add face and screen clips on separate lanes, lined up with screen_offset.
    insert=True makes room for the whole recording across all unlocked lanes."""
    parts = {m.role: m for m in p.media.values() if m.recording == recording}
    if not parts:
        raise OpError(f"no recording '{recording}'")
    cam, scr = parts.get("camera"), parts.get("screen")
    face_lane = _role_lane(p, "face") if cam else None
    screen_lane = _role_lane(p, "screen") if scr else None
    if start is None:
        start = max(lane_end(face_lane) if face_lane else 0.0, lane_end(screen_lane) if screen_lane else 0.0)
    t0 = max(0.0, float(start))
    link = new_id("link") if cam and scr and p.version < 2 else ""
    made = []
    if cam:
        made.append((face_lane, Clip(id=new_id("clip"), media=cam.key, start=r(t0), src_in=0.0,
                                     src_out=r(cam.duration), audio=cam.has_audio, link=link, role="face",
                                     transform=layout.face(p.sequence, bool(scr), scr))))
    if scr:
        offset = scr.offset if cam else 0.0  # screen time = camera time + offset
        start_at, src_in = (t0, offset) if offset >= 0 else (t0 - offset, 0.0)
        made.append((screen_lane, Clip(id=new_id("clip"), media=scr.key, start=r(start_at), src_in=r(src_in),
                                       src_out=r(scr.duration), audio=scr.has_audio and not cam, link=link, role="screen",
                                       transform=layout.screen(p.sequence, scr))))
    if any(lane.locked for lane, _ in made):
        raise OpError("a locked lane cannot change")
    if gap_only:
        place_in_gaps([(lane, clip) for lane, clip in made if clip.duration >= 0.05])
    else:
        if insert:
            splice_time(p, t0, t0, max((c.end - t0 for _, c in made), default=0.0))
        for lane, clip in made:
            if clip.duration < 0.05:
                continue
            insert_clip(lane, clip)
    return f"added recording {recording} at {t0:.2f}s"


@op("add_blur")
def add_blur(p: Project, start: float, end: float, x: float | None = None, y: float | None = None,
             w: float | None = None, h: float | None = None, strength: float = 20.0, lane: str | None = None):
    """Blur a box of the frame between start and end (the box is a fraction of the canvas)."""
    start, end = max(0.0, float(start)), float(end)
    if end - start < 0.05:
        raise OpError("add_blur needs end after start")
    box = layout.blur_box()
    for key, value in (("x", x), ("y", y), ("w", w), ("h", h)):
        if value is not None:
            setattr(box, key, min(max(float(value), 0.0), 1.0))
    target = get_lane(p, lane) if lane else _free_lane(p, "blur", start, end)
    if target.locked:
        raise OpError("a locked lane cannot change")
    clip = Clip(id=new_id("clip"), media="", start=r(start), src_in=0.0, src_out=r(end - start),
                video=True, audio=False, effect="blur", transform=box, strength=max(1.0, min(float(strength), 100.0)))
    insert_clip(target, clip)
    return f"added a blur from {start:.2f}s to {end:.2f}s ({clip.id})"


@op("add_text")
def add_text(p: Project, start: float, end: float, text: str, x: float | None = None, y: float | None = None,
             w: float | None = None, h: float | None = None, style: dict | None = None, lane: str | None = None):
    """Words on the canvas between start and end, in a box (fractions of the canvas, a band across
    the lower middle by default). *word* colours a word with the accent; style: see core/text.py."""
    from .. import text as texts
    start, end = max(0.0, float(start)), float(end)
    if end - start < 0.05:
        raise OpError("add_text needs end after start")
    box = Transform(x=0.0, y=0.62, w=1.0, h=0.1, fit="contain")
    for key, value in (("x", x), ("y", y), ("w", w), ("h", h)):
        if value is not None:
            setattr(box, key, min(max(float(value), -1.0), 2.0) if key in ("x", "y") else min(max(float(value), 0.02), 3.0))
    target = get_lane(p, lane) if lane else _free_lane(p, "text", start, end)
    if target.locked:
        raise OpError("a locked lane cannot change")
    clip = Clip(id=new_id("clip"), media="", start=r(start), src_in=0.0, src_out=r(end - start),
                video=True, audio=False, effect="text", transform=box, text=str(text),
                style={k: v for k, v in texts.normalize(style).items() if v != texts.DEFAULTS[k]})
    insert_clip(target, clip)
    return f"added text from {start:.2f}s to {end:.2f}s ({clip.id})"


@op("detach_audio")
def detach_audio(p: Project, clip: str):
    """Move a clip's sound onto a free lane as its own linked clip; the video clip goes silent."""
    lane, main = get(p, clip)
    if lane.locked:
        raise OpError("a locked lane cannot change")
    if main.effect or not main.video or not main.audio:
        raise OpError("this clip has no sound to detach")
    sound = copy.deepcopy(main)
    sound.id, sound.video, sound.audio = new_id("clip"), False, True
    main.audio = False
    if p.version < 2:
        if not main.link:
            main.link = new_id("link")
        sound.link = main.link
    else:
        sound.link, sound.explicit_link = "", False
    target = _free_lane(p, "audio", sound.start, sound.end)
    insert_clip(target, sound)
    return f"moved the sound of {main.id} to {target.id}"
