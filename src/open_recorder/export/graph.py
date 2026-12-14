"""Turn a project into one ffmpeg command. Pure: no files are touched here, so the whole graph is
unit-tested. The runner writes the masks and the graph file, then runs it.

How the picture is built: a black canvas, then every lane from the bottom up, each clip trimmed
by input seeking (-ss/-t), scaled into its box, cut to its mask, and laid over the canvas from its
start to its end. A blur clip blurs what is already drawn inside its box. The sound of every clip
is delayed to its start and mixed."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from ..core import Clip, Media, Project
from ..core import text as texts
from ..core.layout import picture
from .masks import MaskSpec
from .. import ffmpeg as _ff

_ALPHA_DECODER: dict[str, list[str]] = {}


def decoder_args(path: str) -> list[str]:
    """A WebM made with transparency (VP8/VP9 + alpha) keeps it only through libvpx: ffmpeg's own
    decoders drop the alpha, so the layer would cover what is under it. Other files: no change."""
    if not path.lower().endswith(".webm"):
        return []
    if path not in _ALPHA_DECODER:
        args: list[str] = []
        try:
            import json, subprocess
            r = subprocess.run([_ff.FFPROBE, "-v", "error", "-select_streams", "v:0", "-show_entries",
                                "stream=codec_name:stream_tags", "-of", "json", path],
                               capture_output=True, text=True, timeout=20,
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            st = (json.loads(r.stdout or "{}").get("streams") or [{}])[0]
            tags = {k.lower(): v for k, v in (st.get("tags") or {}).items()}
            if str(tags.get("alpha_mode", "")) == "1":
                args = ["-c:v", {"vp9": "libvpx-vp9", "vp8": "libvpx"}.get(st.get("codec_name", ""), "libvpx-vp9")]
        except Exception:
            args = []
        _ALPHA_DECODER[path] = args
    return _ALPHA_DECODER[path]

GRAPH_TOKEN = "{GRAPH}"


@dataclass
class Plan:
    args: list[str]               # the ffmpeg command, GRAPH_TOKEN where the graph file goes
    graph: str
    masks: list[MaskSpec] = field(default_factory=list)
    duration: float = 0.0


@dataclass
class Layer:
    scale: str
    w: int
    h: int
    x: int
    y: int


def even(v: float) -> int:
    return max(2, int(round(v / 2)) * 2)


def frame_at(seconds: float, fps: int) -> int:
    """Round to the nearest frame, using the saved edit precision and rounding ties forward."""
    return (round(seconds * 1_000_000) * fps + 500_000) // 1_000_000


# Non-square pixels made square first, so the picture's own shape is what the fit below keeps
# (a no-op for square pixels: scale passes the frame through untouched).
SQUARE = "scale=trunc(iw*sar/2)*2:ih,setsar=1"


def place(clip: Clip, media: Media, cw: int, ch: int) -> Layer:
    """The clip's box on a cw × ch canvas, and the scale that fills (cover) or fits (contain) it.
    Both keep the decoded picture's own shape, so a stale or wrong size in the project (a rotated
    phone video probed as landscape) can make the picture a little smaller but never squash it."""
    t = clip.transform
    bx, by = round(t.x * cw), round(t.y * ch)
    bw, bh = even(t.w * cw), even(t.h * ch)
    if t.cropped and media.width and media.height:
        # Scale the picture, lay it on a transparent sheet at its offset, cut the box out of it.
        ox, oy, pw, ph = picture(t, media.width, media.height, bw, bh)
        ox, oy, pw, ph = round(ox), round(oy), even(pw), even(ph)
        left, top = max(0, ox), max(0, oy)
        cx, cy = left - ox, top - oy
        sheet_w, sheet_h = max(left + pw, cx + bw), max(top + ph, cy + bh)
        return Layer(f"{SQUARE},scale={pw}:{ph},format=rgba,pad={sheet_w}:{sheet_h}:{left}:{top}:color=black@0,"
                     f"crop={bw}:{bh}:{cx}:{cy}", bw, bh, bx, by)
    if t.fit == "cover" or not (media.width and media.height):
        return Layer(f"{SQUARE},scale={bw}:{bh}:force_original_aspect_ratio=increase,crop={bw}:{bh}",
                     bw, bh, bx, by)
    s = min(bw / media.width, bh / media.height)
    sw, sh = even(media.width * s), even(media.height * s)
    return Layer(f"{SQUARE},scale={sw}:{sh}:force_original_aspect_ratio=decrease,format=rgba,"
                 f"pad={sw}:{sh}:(ow-iw)/2:(oh-ih)/2:color=black@0", sw, sh, bx + (bw - sw) // 2, by + (bh - sh) // 2)


def blur_box(clip: Clip, cw: int, ch: int) -> tuple[int, int, int, int]:
    """The blur box in pixels, kept inside the canvas (crop cannot reach outside it)."""
    t = clip.transform
    x0, y0 = max(0, round(t.x * cw)), max(0, round(t.y * ch))
    x1, y1 = min(cw, round((t.x + t.w) * cw)), min(ch, round((t.y + t.h) * ch))
    w, h = even(max(2, x1 - x0)), even(max(2, y1 - y0))
    return min(x0, cw - w), min(y0, ch - h), w, h


def build(project: Project, out: Path, video_args: list[str], masks_dir: Path,
          ffmpeg_exe: str = "ffmpeg", audio_bitrate: str = "192k", video: bool = True, audio: bool = True,
          frames: int | None = None, audio_args: list[str] | None = None, text_dir: Path | None = None) -> Plan:
    """video=False: the sound only (no canvas, no picture inputs). audio=False: the picture only.
    frames: build a picture slice of exactly this many frames. Its clips are active for the entire
    slice, even when the source trim provides slightly less footage than its assigned frames."""
    cw, ch = project.sequence.size
    fps = project.sequence.fps
    text_dir = Path(text_dir) if text_dir else Path(masks_dir).parent / "text"
    total = project.duration if frames is None else frames / fps
    if total <= 0:
        raise ValueError("there is nothing on the timeline to export")
    want_video, want_audio = video, audio
    frame_count = frames if frames is not None else max(1, frame_at(total, fps))

    inputs: list[list[str]] = []
    chains = [f"color=c=black:s={cw}x{ch}:r={fps},trim=end_frame={frame_count},format=yuv420p[base]"]
    sounds: list[str] = []
    masks: list[MaskSpec] = []
    base, n = "base", 0

    def add_input(args: list[str]) -> int:
        inputs.append(args)
        return len(inputs) - 1

    for lane in reversed(project.lanes):  # bottom lane first: the top lane is drawn last
        for clip in sorted(lane.clips, key=lambda c: c.start):
            dur, s = clip.duration, clip.start
            if dur <= 0:
                continue
            first = frame_at(s, fps)
            end = frame_count if frames is not None else frame_at(clip.end, fps)
            when = f"enable='between(n,{first},{end - 1})'"
            if clip.effect == "blur":
                if lane.hidden or not want_video or end <= first:
                    continue
                x, y, w, h = blur_box(clip, cw, ch)
                chains.append(f"[{base}]split=2[k{n}a][k{n}b];"
                              f"[k{n}b]crop={w}:{h}:{x}:{y},gblur=sigma={clip.strength / 2:.1f}[k{n}c];"
                              f"[k{n}a][k{n}c]overlay={x}:{y}:{when}[b{n}]")
                base, n = f"b{n}", n + 1
                continue
            if clip.effect == "text":
                if lane.hidden or not want_video or end <= first or not clip.text.strip():
                    continue
                png = text_dir / f"{texts.spec(clip, cw, ch)['key']}.png"
                if not png.exists():
                    raise ValueError("A text clip has not been drawn yet. Export from the Open Recorder editor, "
                                     "which draws the text first")
                idx = add_input(["-loop", "1", "-framerate", str(fps), "-t", f"{dur:.3f}", "-i", str(png)])
                t = clip.transform
                v = f"[{idx}:v]setpts=PTS-STARTPTS,fps={fps},format=rgba"
                if t.opacity < 0.999:
                    v += f",colorchannelmixer=aa={t.opacity:.3f}"
                chains.append(f"{v},settb=1/{fps},setpts=PTS+{first}[v{n}]")
                chains.append(f"[{base}][v{n}]overlay=x={round(t.x * cw)}:y={round(t.y * ch)}:eof_action=repeat:{when}[b{n}]")
                base, n = f"b{n}", n + 1
                continue
            m = project.media.get(clip.media)
            if m is None:
                continue
            video = want_video and clip.video and m.has_video and not lane.hidden and end > first
            sound = want_audio and clip.audio and m.has_audio and not lane.muted
            if not (video or sound):
                continue
            if m.kind == "image":
                idx = add_input(["-loop", "1", "-framerate", str(fps), "-t", f"{dur:.3f}", "-i", m.path])
            else:
                dec = decoder_args(m.path) if video else []
                idx = add_input([*dec, "-ss", f"{clip.src_in:.3f}", "-t", f"{dur:.3f}", "-i", m.path])
            if video:
                layer = place(clip, m, cw, ch)
                v = f"[{idx}:v]setpts=PTS-STARTPTS,fps={fps},{layer.scale},setsar=1,format=rgba"
                t = clip.transform
                if t.mask in ("circle", "square"):
                    spec = MaskSpec(t.mask, layer.w, layer.h, round(t.radius, 3))
                    if spec not in masks:
                        masks.append(spec)
                    midx = add_input(["-loop", "1", "-framerate", str(fps), "-t", f"{dur:.3f}",
                                      "-i", str(masks_dir / spec.name)])
                    v += f"[c{n}];[{midx}:v]format=gray[m{n}];[c{n}][m{n}]alphamerge"
                if t.opacity < 0.999:
                    v += f",colorchannelmixer=aa={t.opacity:.3f}"
                chains.append(f"{v},settb=1/{fps},setpts=PTS+{first}[v{n}]")
                # Hold the last decoded picture until the end of the assigned frame interval.
                chains.append(f"[{base}][v{n}]overlay=x={layer.x}:y={layer.y}:eof_action=repeat:{when}[b{n}]")
                base = f"b{n}"
            if sound:
                delay = int(round(s * 1000))
                chains.append(f"[{idx}:a]asetpts=PTS-STARTPTS,aresample=48000,"
                              f"aformat=sample_fmts=fltp:channel_layouts=stereo,volume={clip.volume:.3f},"
                              f"adelay={delay}:all=1[a{n}]")
                sounds.append(f"[a{n}]")
            n += 1

    if not want_video:
        chains = chains[1:]  # no canvas: the sound only
    else:
        chains.append(f"[{base}]format=yuv420p[vout]")
    if not want_audio:
        pass
    elif len(sounds) > 1:
        chains.append(f"{''.join(sounds)}amix=inputs={len(sounds)}:normalize=0:dropout_transition=0,"
                      f"apad,atrim=0:{total:.3f}[aout]")
    elif sounds:
        chains.append(f"{sounds[0]}apad,atrim=0:{total:.3f}[aout]")
    else:
        chains.append(f"anullsrc=r=48000:cl=stereo,atrim=0:{total:.3f}[aout]")

    args = [ffmpeg_exe, "-hide_banner", "-y", "-nostdin"]
    for item in inputs:
        args += item
    args += ["-filter_complex_script", GRAPH_TOKEN]
    if want_video:
        args += ["-map", "[vout]", *video_args]
        if frames is not None:
            args += ["-frames:v", str(frames)]
    if want_audio:
        args += ["-map", "[aout]", *(audio_args or ["-c:a", "aac", "-b:a", audio_bitrate])]
    else:
        args += ["-an"]
    if frames is None:
        args += ["-t", f"{total:.3f}"]
    if str(out).lower().endswith(".mp4"):
        args += ["-movflags", "+faststart"]
    args += ["-progress", "pipe:1", "-nostats", str(out)]
    return Plan(args=args, graph=";\n".join(chains), masks=masks, duration=total)


def slices(project: Project) -> list[tuple[int, int]]:
    """The timeline cut at every clip's start and end, in frames: inside one slice the same clips
    are on screen the whole time. A long timeline is exported slice by slice (see runner.py)."""
    fps = project.sequence.fps
    end = max(1, frame_at(project.duration, fps)) if project.duration > 0 else 0
    marks = {0, end}
    for _, c in project.clips():
        if c.duration > 0:
            marks |= {frame_at(c.start, fps), frame_at(c.end, fps)}
    marks = sorted(m for m in marks if 0 <= m <= end)
    return [(a, b) for a, b in zip(marks, marks[1:]) if b > a]


def sub_project(project: Project, a: int, b: int) -> Project:
    """The active clips in a slice from slices(), with source trims kept inside the original clips."""
    import copy
    fps = project.sequence.fps
    sub = copy.deepcopy(project)
    for lane in sub.lanes:
        kept = []
        for c in lane.clips:
            start, end = max(a, frame_at(c.start, fps)), min(b, frame_at(c.end, fps))
            if end <= start:
                continue
            c.src_in += max(0.0, start / fps - c.start)
            c.src_out = min(c.src_out, c.src_in + (end - start) / fps)
            c.start = (start - a) / fps
            kept.append(c)
        lane.clips = kept
    return sub
