"""What a file is: video, image or sound, its size, frame rate, length, and whether it has sound."""
from __future__ import annotations

import json
from pathlib import Path

from .. import ffmpeg
from ..logs import log

VIDEO_EXT = {".mp4", ".mov", ".mkv", ".webm", ".avi", ".m4v"}
IMAGE_EXT = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif"}
AUDIO_EXT = {".mp3", ".wav", ".m4a", ".aac", ".ogg", ".flac", ".opus"}
MEDIA_EXT = VIDEO_EXT | IMAGE_EXT | AUDIO_EXT


def kind_of(path: Path) -> str | None:
    ext = path.suffix.lower()
    if ext in VIDEO_EXT:
        return "video"
    if ext in IMAGE_EXT:
        return "image"
    if ext in AUDIO_EXT:
        return "audio"
    return None


def _rate(text: str) -> float:
    try:
        num, _, den = (text or "0/1").partition("/")
        return round(float(num) / float(den or 1), 3) if float(den or 1) else 0.0
    except ValueError:
        return 0.0


def _rotation(stream: dict) -> int:
    """The turn a player applies (a phone keeps a portrait video as landscape pixels + a rotation)."""
    for side in stream.get("side_data_list") or []:
        if "rotation" in side:
            try:
                return int(round(float(side["rotation"]))) % 360
            except (TypeError, ValueError):
                pass
    try:
        return int(round(float((stream.get("tags") or {}).get("rotate") or 0))) % 360
    except (TypeError, ValueError):
        return 0


def display_size(stream: dict) -> tuple[int, int]:
    """The picture's size as it is shown, which is what ffmpeg decodes: non-square pixels widened,
    then turned by the rotation (ffmpeg rotates on decode, so a 90 degree phone video is portrait)."""
    w, h = int(stream.get("width") or 0), int(stream.get("height") or 0)
    num, _, den = str(stream.get("sample_aspect_ratio") or "1:1").partition(":")
    try:
        sar = float(num) / float(den)
    except (TypeError, ValueError, ZeroDivisionError):
        sar = 1.0
    if w and sar > 0 and abs(sar - 1) > 1e-3:
        w = int(round(w * sar / 2)) * 2
    if _rotation(stream) in (90, 270):
        w, h = h, w
    return w, h


def probe(path: Path) -> dict:
    """{kind, duration, width, height, fps, has_video, has_audio, tags}. Empty when unreadable.
    width × height is the size as shown (rotation and pixel shape applied), not as stored."""
    kind = kind_of(path)
    if kind is None:
        return {}
    r = ffmpeg.run([ffmpeg.FFPROBE, "-v", "error", "-show_entries",
                    "format=duration:format_tags:stream=codec_type,width,height,avg_frame_rate,duration,"
                    "sample_aspect_ratio:stream_side_data=rotation:stream_tags=rotate",
                    "-of", "json", str(path)], encoding="utf-8", errors="replace")
    try:
        data = json.loads(r.stdout or "{}")
    except ValueError:
        data = {}
    streams = data.get("streams") or []
    if r.returncode != 0 or not streams:
        log.warning(f"PROBE could not read {path.name}: {(r.stderr or '').strip()[-200:]}")
        return {}
    video = next((s for s in streams if s.get("codec_type") == "video"), None)
    audio = next((s for s in streams if s.get("codec_type") == "audio"), None)
    try:
        duration = float((data.get("format") or {}).get("duration") or (video or audio or {}).get("duration") or 0)
    except ValueError:
        duration = 0.0
    width, height = display_size(video) if video else (0, 0)
    return {
        "kind": kind,
        "duration": 0.0 if kind == "image" else round(duration, 3),
        "width": width,
        "height": height,
        "fps": _rate(video.get("avg_frame_rate")) if video and kind == "video" else 0.0,
        "has_video": video is not None and kind != "audio",
        "has_audio": audio is not None,
        "tags": (data.get("format") or {}).get("tags") or {},
    }
