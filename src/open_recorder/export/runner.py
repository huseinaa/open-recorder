"""Run an export: draw the masks, write the graph file, run ffmpeg, report progress, allow cancel."""
from __future__ import annotations

import subprocess
import tempfile
import threading
from collections import deque
from pathlib import Path
from typing import Callable

from .. import ffmpeg
from ..core import Project
from ..logs import log
from . import masks as mask_files
from .graph import GRAPH_TOKEN, Plan, build, slices, sub_project

QUALITY = {"high": 17, "normal": 21, "small": 26}  # lower = better and bigger
# One graph decodes every clip from the first frame and holds what it decodes until the clip's
# turn comes, so memory grows with the number of clips: a 5-minute lecture cut into 75 clips
# filled 15 GB and stalled. Above this many clips the picture is rendered slice by slice
# (only the clips on screen in each slice) and the sound in one pass of its own.
SLICE_ABOVE = 12


class ExportJob:
    def __init__(self, project: Project, out: Path, work_dir: Path, encoder: str = "auto",
                 quality: str = "normal", on_progress: Callable[[float], None] | None = None,
                 on_done: Callable[[bool, str], None] | None = None):
        self.project, self.out, self.work_dir = project, Path(out), Path(work_dir)
        self.encoder, self.quality = encoder, quality
        self.on_progress = on_progress or (lambda f: None)
        self.on_done = on_done or (lambda ok, msg: None)
        self.proc: subprocess.Popen | None = None
        self.cancelled = False
        self._errors: deque[str] = deque(maxlen=30)

    def start(self) -> None:
        threading.Thread(target=self._run, daemon=True).start()

    def cancel(self) -> None:
        self.cancelled = True
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()

    def _run(self) -> None:
        try:
            ok, message = self._export()
        except Exception as e:  # anything unexpected still reaches the UI
            log.exception(f"EXPORT crashed: {e!r}")
            ok, message = False, str(e)
        self.on_done(ok, message)

    def _export(self) -> tuple[bool, str]:
        encoder = ffmpeg.pick_encoder(self.encoder)
        q = QUALITY.get(self.quality, QUALITY["normal"])
        video_args = ffmpeg.video_args(encoder, q, self.project.sequence.fps)
        self.work_dir.mkdir(parents=True, exist_ok=True)
        self.out.parent.mkdir(parents=True, exist_ok=True)
        if sum(1 for _ in self.project.clips()) > SLICE_ABOVE:
            return self._export_sliced(encoder, video_args)
        plan = build(self.project, self.out, video_args, self.work_dir / "masks", ffmpeg_exe=ffmpeg.FFMPEG)
        log.info(f"EXPORT {self.out.name}  {plan.duration:.1f}s  encoder {encoder}  {len(plan.masks)} mask(s)")
        error = self._run_plan(plan, 0.0, 1.0)
        if error:
            self.out.unlink(missing_ok=True)
            return False, error
        self.on_progress(1.0)
        return True, str(self.out)

    def _export_sliced(self, encoder: str, video_args: list[str]) -> tuple[bool, str]:
        """The picture slice by slice, the sound in one pass, then both joined without encoding the
        picture again. Every slice is cut to its exact frame count, so the sound stays in sync."""
        import shutil
        p, fps = self.project, self.project.sequence.fps
        parts = slices(p)
        total = sum(b - a for a, b in parts) or 1
        tmp = Path(tempfile.mkdtemp(prefix="export-", dir=self.work_dir))
        log.info(f"EXPORT {self.out.name}  {p.duration:.1f}s  encoder {encoder}  sliced: {len(parts)} slices")
        try:
            sound = tmp / "sound.wav"
            has_sound = any(c.audio and not lane.muted and (p.media.get(c.media) or None) is not None
                            and p.media[c.media].has_audio for lane, c in p.clips())
            if has_sound:
                plan = build(p, sound, [], self.work_dir / "masks", ffmpeg_exe=ffmpeg.FFMPEG, video=False,
                             audio_args=["-c:a", "pcm_s16le"])
                error = self._run_plan(plan, 0.0, 0.1)
                if error:
                    return False, error
            done, files = 0, []
            w, h = p.sequence.size
            for i, (a, b) in enumerate(parts):
                out = tmp / f"slice_{i:04d}.mp4"
                n, secs = b - a, (b - a) / fps
                sub = sub_project(p, a, b)
                plan = None
                if any(lane.clips for lane in sub.lanes):
                    try:
                        plan = build(sub, out, video_args, self.work_dir / "masks", ffmpeg_exe=ffmpeg.FFMPEG,
                                     audio=False, frames=n)
                        # the canvas and the cut are the slice's length, whatever the clips in it
                        plan.args[plan.args.index("-t") + 1] = f"{secs:.3f}"
                        plan.graph = plan.graph.replace(f":d={sub.duration:.3f}", f":d={secs + 1:.3f}", 1)
                        plan.duration = secs
                    except ValueError:
                        plan = None
                if plan is None:  # a gap in the timeline: black
                    plan = Plan(args=[ffmpeg.FFMPEG, "-hide_banner", "-y", "-nostdin", "-f", "lavfi", "-i",
                                      f"color=c=black:s={w}x{h}:r={fps}", "-vf", "format=yuv420p", *video_args,
                                      "-frames:v", str(n), "-an", "-progress", "pipe:1", "-nostats", str(out)],
                                graph="", duration=secs)
                error = self._run_plan(plan, 0.1 + 0.85 * done / total, 0.85 * n / total)
                if error:
                    return False, error
                files.append(out)
                done += n
            listing = tmp / "slices.txt"
            listing.write_text("".join(f"file '{f.as_posix()}'\n" for f in files), encoding="utf-8")
            args = [ffmpeg.FFMPEG, "-hide_banner", "-y", "-nostdin", "-f", "concat", "-safe", "0", "-i", str(listing)]
            if has_sound:
                args += ["-i", str(sound)]
            else:
                args += ["-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo"]
            args += ["-map", "0:v", "-map", "1:a", "-c:v", "copy", "-c:a", "aac", "-b:a", "192k",
                     "-t", f"{total / fps:.3f}", "-movflags", "+faststart", "-progress", "pipe:1", "-nostats",
                     str(self.out)]
            error = self._run_plan(Plan(args=args, graph="", duration=total / fps), 0.95, 0.05)
            if error:
                self.out.unlink(missing_ok=True)
                return False, error
            self.on_progress(1.0)
            return True, str(self.out)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def _run_plan(self, plan: Plan, base: float, share: float) -> str | None:
        """Run one ffmpeg command, with progress mapped onto base..base+share. An error message, or None."""
        if self.cancelled:
            return "Export cancelled"
        for spec in plan.masks:
            mask_files.make(spec, self.work_dir / "masks")
        graph_file, args = None, plan.args
        if GRAPH_TOKEN in args:
            graph_file = Path(tempfile.mkstemp(suffix=".txt", prefix="graph-", dir=self.work_dir)[1])
            graph_file.write_text(plan.graph, encoding="utf-8")
            args = [str(graph_file) if a == GRAPH_TOKEN else a for a in args]
        self._errors.clear()
        self.proc = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                     encoding="utf-8", errors="replace", creationflags=ffmpeg.NO_WINDOW)
        reader = threading.Thread(target=self._read_errors, daemon=True)
        reader.start()
        for line in self.proc.stdout:
            key, _, value = line.strip().partition("=")
            if key == "out_time_us" and value.isdigit() and plan.duration > 0:
                self.on_progress(base + share * min(1.0, int(value) / 1e6 / plan.duration))
        code = self.proc.wait()
        reader.join(timeout=2)
        if graph_file:
            try:
                graph_file.unlink()
            except OSError:
                pass
        if self.cancelled:
            return "Export cancelled"
        if code != 0:
            detail = " ".join(self._errors)[-400:]
            log.error(f"EXPORT failed ({code}): {detail}")
            return f"ffmpeg stopped with an error: {detail or code}"
        return None

    def _read_errors(self) -> None:
        for line in self.proc.stderr:
            line = line.strip()
            if line:
                self._errors.append(line)
