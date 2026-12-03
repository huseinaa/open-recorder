"""The open project: its folder, the timeline, undo, and the media the page may play.
Every change goes through apply(), which saves at once."""
from __future__ import annotations

import copy
import math
import threading
from collections import Counter
from dataclasses import asdict
from pathlib import Path

from .. import project as files
from ..core import History, Project, apply
from ..core.model import Clip, new_id
from ..core.ops.util import MIN_CLIP, OpError, get_lane, group, place_in_gaps, r
from ..core.timeline import is_free
from ..logs import log
from ..project import ProjectFiles
from ..project.scan import to_media
from .server import Server


def voice_keys(p: Project) -> list[str]:
    """The files whose sound is speech worth transcribing: the camera half of a take (or the
    screen half when the camera was off), and other files with sound."""
    pairs = {m.recording for m in p.media.values() if m.role == "camera"}
    out = []
    for m in p.media.values():
        if not m.has_audio:
            continue
        if m.role == "camera" or (m.role == "screen" and m.recording not in pairs) or not m.recording:
            out.append(m.key)
    return out


def _drop_media(snapshot: dict, keys: set[str]) -> None:
    """Take clips of deleted files out of one saved project (a dict from Project.to_dict)."""
    for lane in snapshot.get("lanes", []):
        lane["clips"] = [c for c in lane.get("clips", []) if c.get("media") not in keys]
    for key in keys:
        snapshot.get("media", {}).pop(key, None)


class Session:
    def __init__(self, folder: Path, server: Server):
        self.folder = Path(folder).resolve()
        self.files = ProjectFiles(self.folder)
        self.server = server
        self.lock = threading.RLock()
        self.history = History()
        self.clipboard: list[tuple[int, Clip]] = []
        self.extra: dict[str, dict] = {}       # media key -> strip / poster, filled in by the jobs
        self.transcript_status = None           # set by the editor: key -> {"state", "progress"}
        self.project = files.load(self.folder)
        self.project.version = max(self.project.version, 2)
        self.rescan()

    # ---------- files ----------
    @property
    def exports(self) -> Path:
        """Where Export writes: the folder the project names (a tool that made the project can set
        it), or the project's own Exports folder."""
        return Path(self.project.export_dir) if self.project.export_dir else self.files.exports

    def allow(self) -> None:
        allowed = self.server.allowed
        allowed.reset()
        allowed.folder(self.files.cache)
        allowed.folder(self.exports)
        for m in self.project.media.values():
            allowed.file(m.path)

    def rescan(self) -> list[str]:
        with self.lock:
            new = files.scan(self.folder, self.project)
            files.save(self.folder, self.project)
            self.allow()
            if new:
                log.info(f"PROJECT {self.folder.name}: new media {new}")
            return new

    def add_paths(self, paths: list[str]) -> list[str]:
        with self.lock:
            keys = [k for k in (files.add_file(self.folder, self.project, Path(p)) for p in paths) if k]
            files.save(self.folder, self.project)
            self.allow()
            return keys

    def drop_paths(self, paths: list[str], start: float | None, lane: str | None) -> dict:
        """Import Explorer files and place all usable sources in one undoable timeline edit."""
        with self.lock:
            imported = Project.from_dict(self.project.to_dict())
            sources = {m.path.casefold(): m for m in imported.media.values()}
            keys, skipped, seen = [], [], set()
            for name in paths:
                path = Path(name).resolve()
                source = str(path).casefold()
                if source in seen:
                    continue
                seen.add(source)
                m = (sources.get(source) or to_media(self.folder, path)) if path.is_file() else None
                if (m is None or not (m.has_video or m.has_audio) or
                        (m.kind != "image" and (not math.isfinite(m.duration) or m.duration < MIN_CLIP))):
                    skipped.append(path.name)
                    continue
                m.show_in_project = True
                imported.media[m.key] = m
                keys.append(m.key)
            if keys:
                edited, _ = apply(imported, [{"op": "add_media_batch", "media": keys,
                                              "start": start, "lane": lane, "fallback": True}])
                self.commit(edited, "Drop files")
                self.allow()
            return {"keys": keys, "skipped": skipped}

    def delete_media(self, keys: list[str]) -> dict:
        """Files in the project folder go to the Recycle Bin; files linked from elsewhere are only
        taken out of the project. Their clips leave the timeline and every undo step with them."""
        from ..win32 import recycle
        with self.lock:
            keys = [k for k in dict.fromkeys(keys) if k in self.project.media]
            if not keys:
                raise ValueError("That file is no longer in the project")
            gone, failed = set(), []
            for key in keys:
                path = Path(self.project.media[key].path)
                if not Path(key).is_absolute() and path.exists():  # inside the project folder
                    try:
                        recycle(path)
                    except OSError:
                        failed.append(path.name)
                        continue
                gone.add(key)
            clips = sum(1 for _, c in self.project.clips() if c.media in gone)
            for lane in self.project.lanes:
                lane.clips = [c for c in lane.clips if c.media not in gone]
            for key in gone:
                del self.project.media[key]
                self.extra.pop(key, None)
            self.history.scrub(lambda snap: _drop_media(snap, gone))
            files.save(self.folder, self.project)
            self.allow()
            if gone:
                log.info(f"PROJECT {self.folder.name}: deleted {sorted(gone)}, {clips} clip(s) with them")
            if failed and not gone:
                raise ValueError(f"Windows could not delete {', '.join(failed)}. It may be open somewhere, close it and try again")
            return {"deleted": sorted(gone), "clips": clips, "failed": failed}

    # ---------- edits ----------
    def apply(self, ops: list[dict], label: str) -> list[str]:
        with self.lock:
            edited, notes = apply(self.project, ops)
            if edited.to_dict() != self.project.to_dict():
                self.commit(edited, label)
            return notes

    def commit(self, edited: Project, label: str) -> None:
        with self.lock:
            files.save(self.folder, edited)
            self.history.push(self.project.to_dict(), label)
            self.project = edited

    def copy_clips(self, clips: list[str], cut: bool = False) -> dict:
        with self.lock:
            targets = group(self.project, clips, link=False)
            if not targets:
                return {"clipboard": bool(self.clipboard)}
            indices = {lane.id: i for i, lane in enumerate(self.project.lanes)}
            first = min(indices[lane.id] for lane, _ in targets)
            snapshot = []
            for lane, clip in targets:
                saved = copy.deepcopy(clip)
                saved.link = self.project.active_link(clip)
                snapshot.append((indices[lane.id] - first, saved))
            if cut:
                self.apply([{"op": "delete", "clips": clips, "link": False}], "Cut clips")
            self.clipboard = snapshot
            return {"state": self.state()} if cut else {"clipboard": True}

    def paste_clips(self, start: float, lane: str | None) -> dict:
        with self.lock:
            if not self.clipboard:
                return {"state": self.state(), "clips": []}
            start = float(start)
            if not math.isfinite(start) or start < 0:
                raise OpError("Choose a valid time to paste")
            edited = copy.deepcopy(self.project)
            first = min(c.start for _, c in self.clipboard)
            counts = Counter(c.link for _, c in self.clipboard if c.link)
            links = {key: new_id("link") for key, count in counts.items() if count > 1}
            copies = []
            for offset, saved in self.clipboard:
                if saved.media and saved.media not in edited.media:
                    raise OpError("A copied clip's source is no longer in this project")
                clip = copy.deepcopy(saved)
                clip.id = new_id("clip")
                clip.start = r(start + (clip.start - first))
                clip.link = links.get(clip.link, "")
                clip.explicit_link = bool(clip.link)
                copies.append((offset, clip))

            lanes = edited.lanes
            last_anchor = len(lanes) - 1 - max(offset for offset, _ in copies)
            if lane is not None:
                anchor = lanes.index(get_lane(edited, lane))
                if anchor > last_anchor:
                    raise OpError("There aren't enough destination lanes for these clips")
            else:
                # Lanes are stored top first. Search from the bottom while keeping the copied spacing.
                for anchor in range(last_anchor, -1, -1):
                    if all(not lanes[anchor + offset].locked
                           and is_free(lanes[anchor + offset], clip.start, clip.end)
                           for offset, clip in copies):
                        break
                else:
                    raise OpError("No unlocked destination has enough space at the playhead")
            placements = [(lanes[anchor + offset], clip) for offset, clip in copies]
            place_in_gaps(placements)
            self.commit(edited, "Paste clips")
            return {"state": self.state(), "clips": [clip.id for _, clip in placements]}

    def undo(self) -> str | None:
        return self._step(self.history.undo)

    def redo(self) -> str | None:
        return self._step(self.history.redo)

    def _step(self, fn) -> str | None:
        with self.lock:
            result = fn(self.project.to_dict())
            if result is None:
                return None
            label, data = result
            media = self.project.media  # the media list follows the folder, not the undo history
            self.project = Project.from_dict(data)
            self.project.media = {**self.project.media, **media}
            files.save(self.folder, self.project)
            return label

    # ---------- what the page gets ----------
    def media_payload(self) -> dict:
        status = self.transcript_status or (lambda key: None)
        voices = set(voice_keys(self.project))
        out = {}
        for key, m in self.project.media.items():
            item = asdict(m)
            item["url"] = self.server.media_url(m.path)
            item["name"] = Path(m.path).name
            item["source_path"] = str(Path(m.path).resolve()).casefold()
            item["show_in_project"] = m.show_in_project
            if m.show_in_project is None:
                path = Path(m.path).resolve()
                item["show_in_project"] = not any(
                    path.is_relative_to(self.folder / internal) for internal in ("_edit", ".openrecorder")
                )
            item["voice"] = key in voices
            item["transcript"] = status(key)
            extra = self.extra.get(key) or {}
            if extra.get("poster"):
                item["poster"] = self.server.media_url(extra["poster"])
            if extra.get("strip"):
                strip = dict(extra["strip"])
                strip["url"] = self.server.media_url(strip.pop("path"))
                item["strip"] = strip
            out[key] = item
        return out

    def state(self) -> dict:
        with self.lock:
            undo, redo = self.history.labels()
            return {"folder": str(self.folder), "name": self.project.name, "project": self.project.to_dict(),
                    "media": self.media_payload(), "undo": undo, "redo": redo,
                    "exports": str(self.exports), "clipboard": bool(self.clipboard)}
