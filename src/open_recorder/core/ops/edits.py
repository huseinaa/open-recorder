"""Cutting ops: split, delete, ripple delete, cut a range, trim and move."""
from __future__ import annotations

import math

from ..model import Project
from ..timeline import EPS, is_free
from .registry import OpError, op
from .lanes import make_lane
from .util import (MIN_CLIP, clear_range, get, get_lane, group, insert as insert_clip, media_limit, place_in_gaps, r,
                   shift_after, splice_time, split_clip, unlocked)


@op("split")
def split(p: Project, t: float, clips=None, link: bool = True):
    """Cut at time t: the named clips (and their linked clips), or everything under t."""
    t = float(t)
    if clips:
        targets = [(lane, c) for lane, c in group(p, clips, link) if not lane.locked]
    else:
        targets = [(lane, c) for lane in unlocked(p) for c in list(lane.clips)]
    links: dict[str, str] = {}
    made = sum(1 for lane, c in targets if split_clip(lane, c, t, links))
    return f"split {made} clip(s) at {t:.2f}s" if made else None


@op("delete")
def delete(p: Project, clips, link: bool = True):
    targets = group(p, clips, link)
    for lane, clip in targets:
        if lane.locked:
            raise OpError("This lane is locked")
        lane.clips.remove(clip)
    return f"deleted {len(targets)} clip(s)"


@op("ripple_delete")
def ripple_delete(p: Project, clips, link: bool = True):
    """Delete and close the gap, but only when closing it cannot pull other lanes out of sync."""
    targets = group(p, clips, link)
    start = min(c.start for _, c in targets)
    end = max(c.end for _, c in targets)
    delete(p, [c.id for _, c in targets], link=False)
    lanes = unlocked(p)
    if all(is_free(lane, start, end) for lane in lanes):
        shift_after(lanes, end, -(end - start))
        return f"deleted {len(targets)} clip(s) and closed the {end - start:.2f}s gap"
    return f"deleted {len(targets)} clip(s); the gap stays because other lanes have clips there"


@op("cut_range")
def cut_range(p: Project, start: float, end: float, lanes=None, ripple: bool = True):
    """Remove a stretch of time. With ripple, everything after it moves left to close it."""
    start, end = float(start), float(end)
    if end - start < 0.01:
        raise OpError("cut_range needs end after start")
    targets = unlocked(p, lanes)
    links: dict[str, str] = {}
    for lane in targets:
        clear_range(lane, start, end, links)
    if ripple:
        shift_after(targets, end, -(end - start))
    return f"cut {start:.2f}s to {end:.2f}s ({end - start:.2f}s)"


def _edge_room(p: Project, clip, lane, edge: str, ripple: bool = False) -> tuple[float, float]:
    """How far an edge can move (negative = left, positive = right) for one clip."""
    others = [c for c in lane.clips if c.id != clip.id]
    limit = media_limit(p, clip)
    if ripple:
        if edge == "start":
            return -clip.src_in, clip.duration - MIN_CLIP
        return MIN_CLIP - clip.duration, limit - clip.src_out if limit is not None else float("inf")
    if edge == "start":
        prev_end = max((c.end for c in others if c.end <= clip.start + EPS), default=0.0)
        lo = max(prev_end - clip.start, -clip.start, -clip.src_in if limit is not None else -float("inf"))
        hi = clip.duration - MIN_CLIP
    else:
        next_start = min((c.start for c in others if c.start >= clip.end - EPS), default=float("inf"))
        lo = MIN_CLIP - clip.duration
        hi = next_start - clip.end
        if limit is not None:
            hi = min(hi, limit - clip.src_out)
    return lo, hi


@op("trim")
def trim(p: Project, clip: str, start: float | None = None, end: float | None = None,
         link: bool = True, ripple: bool = False):
    """Trim source handles. With ripple, the left edge stays anchored and all unlocked lanes shift."""
    lane, main = get(p, clip)
    if lane.locked:
        raise OpError("This lane is locked")
    targets = [(ln, c) for ln, c in group(p, clip, link) if not ln.locked]
    for edge, value in (("start", start), ("end", end)):
        if value is None:
            continue
        want = float(value) - (main.start if edge == "start" else main.end)
        lo, hi = -float("inf"), float("inf")
        for ln, c in targets:
            a, b = _edge_room(p, c, ln, edge, ripple)
            lo, hi = max(lo, a), min(hi, b)
        delta = min(max(want, lo), hi)
        if abs(delta) < EPS:
            continue
        if ripple:
            # Each linked lane uses its own boundary so recording offsets survive the edit.
            change = -delta if edge == "start" else delta
            boundaries = {}
            for ln, c in targets:
                pivot = c.start if edge == "start" else c.end
                a = pivot if edge == "start" or change > 0 else pivot + change
                b = a + max(0.0, -change)
                boundaries[ln.id] = (a, b)
            a, b = boundaries[lane.id]
            splice_time(p, a, b, max(0.0, change), {c.id for _, c in targets}, boundaries)
        for _, c in targets:
            if edge == "start":
                if not ripple:
                    c.start = r(c.start + delta)
                c.src_in = r(c.src_in + delta)
            else:
                c.src_out = r(c.src_out + delta)
    return f"trimmed {len(targets)} clip(s)"


@op("move")
def move(p: Project, clip: str, start: float, lane: str | None = None, link: bool = True,
         insert: bool = False):
    """Move clips to a new start, optionally to another lane. insert=True makes room across
    unlocked lanes and leaves the source gap; the default overwrites the destination."""
    src_lane, main = get(p, clip)
    if src_lane.locked:
        raise OpError("a locked lane cannot change")
    targets = group(p, clip, link)
    if insert:
        targets = [(ln, c) for ln, c in targets if not ln.locked]
    delta = float(start) - main.start
    delta = max(delta, -min(c.start for _, c in targets))
    dest = get_lane(p, lane) if lane else src_lane
    if src_lane.locked or dest.locked or any(ln.locked for ln, _ in targets):
        raise OpError("a locked lane cannot change")
    if abs(delta) < EPS and dest.id == src_lane.id:
        return None
    links: dict[str, str] = {}
    for ln, c in targets:
        ln.clips.remove(c)
        c.start = r(c.start + delta)
    if insert:
        a = min(c.start for _, c in targets)
        b = max(c.end for _, c in targets)
        splice_time(p, a, a, b - a)
    for ln, c in targets:
        target = dest if c.id == main.id else ln
        if c.id != main.id and target.id == dest.id and c.start < main.end - EPS and c.end > main.start + EPS:
            target = make_lane(p, "video", index=p.lanes.index(dest) + 1)
        insert_clip(target, c, links)
    return f"moved {len(targets)} clip(s) by {delta:+.2f}s"


@op("move_clips")
def move_clips(p: Project, clips, delta: float, lane_offset: int = 0,
               link: bool = True, insert: bool = True, gap_only: bool = False):
    """Move a selection by shared time and lane offsets, creating lanes at either edge.

    Gap-only moves reject occupied destinations and locked sources. The legacy insert mode
    makes room across unlocked lanes. Empty destinations accept the group directly.
    """
    delta = float(delta)
    lane_offset = float(lane_offset)
    if not math.isfinite(delta) or not math.isfinite(lane_offset) or not lane_offset.is_integer():
        raise OpError("move_clips needs a finite time delta and a whole lane offset")
    offset = int(lane_offset)
    targets = group(p, clips, link)
    if gap_only and any(lane.locked for lane, _ in targets):
        raise OpError("The selection includes a locked lane")
    targets = [(lane, c) for lane, c in targets if not lane.locked]
    if not targets:
        return None
    delta = max(delta, -min(c.start for _, c in targets))
    if abs(delta) < EPS and offset == 0:
        return None

    indices = {lane.id: i for i, lane in enumerate(p.lanes)}
    destinations = [indices[lane.id] + offset for lane, _ in targets]
    for index in destinations:
        if 0 <= index < len(p.lanes) and p.lanes[index].locked:
            raise OpError("The destination lane is locked")
    prepend = max(0, -min(destinations))
    append = max(0, max(destinations) - len(p.lanes) + 1)
    for _ in range(prepend):
        make_lane(p, "video", index=0)
    for _ in range(append):
        make_lane(p, "video", index=len(p.lanes))
    placed = [(p.lanes[index + prepend], c) for index, (_, c) in zip(destinations, targets)]

    # Remove the whole selection before checking collisions, including its linked partners.
    for lane, c in targets:
        lane.clips.remove(c)
        c.start = r(c.start + delta)
    if gap_only:
        place_in_gaps(placed)
        return f"moved {len(placed)} clip(s)"
    collision = any(not is_free(lane, c.start, c.end) for lane, c in placed)
    if insert and collision:
        start = min(c.start for _, c in placed)
        end = max(c.end for _, c in placed)
        splice_time(p, start, start, end - start)
    if not insert:
        links: dict[str, str] = {}
        for lane, c in placed:
            clear_range(lane, c.start, c.end, links)
    # Append together so clips within the selection can never overwrite one another.
    for lane, c in placed:
        lane.clips.append(c)
    for lane in p.lanes:
        lane.clips.sort(key=lambda c: c.start)
    return f"moved {len(placed)} clip(s) by {delta:+.2f}s and {offset:+d} lane(s)"
