"""The editor's Python side without a window: the media server, the session, the controller's
take handling, the recorder link and the API's error wrapping."""
import json
import subprocess
import sys
import urllib.error
import urllib.request

import pytest
from PIL import Image

from open_recorder import ffmpeg
from open_recorder.config import Settings
from open_recorder.core import OpError
from open_recorder.core.model import IMAGE_SECONDS
from open_recorder.editor.api import safe
from open_recorder.editor.controller import Controller
from open_recorder.editor.recorder_link import RecorderLink
from open_recorder.editor.server import Server
from open_recorder.editor.session import Session, voice_keys
from open_recorder.project import save

from test_project import make_take

needs_ffmpeg = pytest.mark.skipif(not ffmpeg.available(), reason="ffmpeg is not installed")


@pytest.fixture
def server():
    srv = Server()
    srv.start()
    yield srv
    srv.stop()


def get(url, headers=None):
    req = urllib.request.Request(url, headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status, dict(r.headers), r.read()
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers), b""


@needs_ffmpeg
def test_explorer_drop_places_a_mixed_batch_and_keeps_sources_after_undo(server, tmp_path):
    folder = tmp_path / "project"
    folder.mkdir()
    session = Session(folder, server)
    image = tmp_path / "still.png"
    Image.new("RGB", (40, 24), "blue").save(image)
    video = tmp_path / "video.mp4"
    result = ffmpeg.run([ffmpeg.FFMPEG, "-v", "error", "-f", "lavfi", "-i", "color=red:s=40x24:r=24:d=0.5",
                         "-c:v", "libx264", str(video)])
    assert result.returncode == 0, result.stderr
    unsupported = tmp_path / "notes.txt"
    unsupported.touch()

    result = session.drop_paths([str(p) for p in (video, unsupported, image, video)], 1.25, None)
    keys = [str(video), str(image)]
    assert result == {"keys": keys, "skipped": ["notes.txt"]}
    original_lane = session.project.lanes[0]
    first, second = original_lane.clips
    assert [first.media, second.media] == keys
    assert (first.start, first.end, second.start, second.duration) == (1.25, 1.75, 1.75, IMAGE_SECONDS)

    session.drop_paths([str(image)], 1.25, original_lane.id)
    assert session.project.lanes[0].clips[0].start == 1.25
    assert session.project.lanes[1] == original_lane
    assert len(session.project.media) == 2
    assert session.undo() == "Drop files"
    assert session.project.lanes == [original_lane]

    session.apply([{"op": "set_lane", "lane": original_lane.id, "locked": True}], "Lock lane")
    session.drop_paths([str(image)], 0, original_lane.id)
    assert session.project.lanes[0].clips[0].start == 0
    assert session.project.lanes[1].locked
    assert session.undo() == "Drop files"
    assert session.undo() == "Lock lane"
    old_end = session.project.duration
    session.drop_paths([str(video), str(image)], None, None)
    assert session.project.lanes[0].clips[-2].start == old_end
    assert session.undo() == "Drop files"
    assert session.undo() == "Drop files"
    assert not list(session.project.clips())
    assert set(session.project.media) == set(keys)
    assert session.redo() == "Drop files"
    assert Session(folder, server).project.lanes == [original_lane]


def test_clipboard_preserves_edits_links_and_track_spacing(server, tmp_path, project):
    for key in ("broll.mp4", "logo.png"):
        path = tmp_path / key
        path.touch()
        project.media[key].path = str(path)
    save(tmp_path, project)
    session = Session(tmp_path, server)
    session.apply([{"op": "add_lane", "index": i} for i in range(3)], "Add lanes")
    top, middle, lower = [lane.id for lane in session.project.lanes]
    session.apply([
        {"op": "add_clip", "media": "broll.mp4", "lane": top, "start": 1,
         "src_in": 2, "src_out": 4, "x": 0.25, "w": 0.5},
        {"op": "add_blur", "lane": lower, "start": 4, "end": 5, "strength": 37},
        {"op": "add_clip", "media": "logo.png", "lane": lower, "start": 12, "src_out": 1},
    ], "Add clips")
    first = session.project.lane(top).clips[0]
    second = session.project.lane(lower).clips[0]
    clips = [first.id, second.id]
    session.apply([{"op": "link", "clips": clips}, {"op": "set_volume", "clips": [first.id], "volume": 0.4}], "Edit clips")
    session.copy_clips(clips)
    before = session.project.to_dict()
    history = session.history.labels()
    for start, lane, message in [(8 + 1 / 30, None, "enough space"), (8, middle, "enough destination lanes")]:
        with pytest.raises(OpError, match=message):
            session.paste_clips(start, lane)
        assert session.project.to_dict() == before and session.history.labels() == history
    pasted = session.paste_clips(8, top)["clips"]
    assert set(pasted).isdisjoint(clips)
    a, b = [session.project.find(cid)[1] for cid in pasted]
    assert (a.start, b.start, b.end) == (8, 11, 12)
    assert a.link == b.link and a.explicit_link and b.explicit_link and a.link != session.project.find(first.id)[1].link
    assert (a.src_in, a.src_out, a.transform.x, a.transform.w, a.volume, b.strength) == (2, 4, 0.25, 0.5, 0.4, 37)
    assert session.project.lane(middle).clips == []
    assert session.undo() == "Paste clips" and session.project.to_dict() == before
    assert session.redo() == "Paste clips" and session.project.find(a.id)[1] == a
    assert len(session.paste_clips(20, None)["clips"]) == 2
    session.apply([{"op": "set_lane", "lane": lower, "locked": True}], "Lock lane")
    before = session.project.to_dict()
    with pytest.raises(OpError, match="No unlocked destination"):
        session.paste_clips(30, None)
    with pytest.raises(OpError, match="locked"):
        session.paste_clips(30, top)
    with pytest.raises(OpError, match="locked"):
        session.copy_clips([second.id], cut=True)
    assert session.project.to_dict() == before
    session.apply([{"op": "set_lane", "lane": lower, "locked": False}], "Unlock lane")
    session.copy_clips(clips, cut=True)
    assert all(session.project.find(cid) == (None, None) for cid in clips)
    assert session.project.lane(lower).clips[0].start == 11
    assert session.undo() == "Cut clips"
    reopened = Session(tmp_path, server)
    assert reopened.project.linked(reopened.project.find(a.id)[1]) == [a, b]
    assert not reopened.state()["clipboard"]


def test_paste_searches_from_the_lowest_lane_and_preserves_group_spacing(server, tmp_path):
    session = Session(tmp_path, server)
    session.apply([{"op": "add_lane", "index": i} for i in range(5)], "Add lanes")
    lanes = [lane.id for lane in session.project.lanes]
    session.apply([
        {"op": "add_blur", "lane": lanes[0], "start": 1, "end": 3},
        {"op": "add_blur", "lane": lanes[2], "start": 4, "end": 5},
        {"op": "add_blur", "lane": lanes[4], "start": 13, "end": 14},
    ], "Add clips")
    first, second = [session.project.lane(lanes[i]).clips[0].id for i in (0, 2)]
    session.copy_clips([first, second])

    def paste(start):
        ids = session.paste_clips(start, None)["clips"]
        return [(lane.id, clip.start) for lane, clip in (session.project.find(cid) for cid in ids)]

    assert paste(10) == [(lanes[1], 10), (lanes[3], 13)]
    assert paste(20) == [(lanes[2], 20), (lanes[4], 23)]
    session.copy_clips([first])
    session.apply([{"op": "set_lane", "lane": lanes[4], "locked": True}], "Lock lowest lane")
    assert paste(30) == [(lanes[3], 30)]


def test_existing_recording_links_require_explicit_restore(server, tmp_path, with_recording):
    save(tmp_path, with_recording)
    session = Session(tmp_path, server)
    face, screen = [session.project.lane_by_role(role).clips[0] for role in ("face", "screen")]
    assert face.start == 0 and screen.start == 0.5
    assert face.link and face.link == screen.link and session.project.linked(face) == [face]
    original_screen = session.project.lane_by_role("screen")
    session.apply([{"op": "split", "clips": [face.id], "t": 3}], "Split")
    assert session.project.lane_by_role("screen") == original_screen
    session.apply([{"op": "restore_link", "clip": face.id}], "Restore link")
    restored = Session(tmp_path, server)
    linked = restored.project.linked(restored.project.find(face.id)[1])
    assert {c.id for c in linked} == {face.id, screen.id}
    restored.apply([{"op": "add_recording", "recording": "1", "gap_only": True}], "Add take")
    new_face = restored.project.lane_by_role("face").clips[-1]
    new_screen = restored.project.lane_by_role("screen").clips[-1]
    assert not new_face.link and not new_screen.link and new_screen.start - new_face.start == 0.5


def test_server_ranges_and_permissions(server, tmp_path):
    f = tmp_path / "clip.mp4"
    f.write_bytes(bytes(range(256)) * 4)
    url = server.media_url(f)
    assert get(url)[0] == 403  # not allowed yet
    server.allowed.file(f)
    status, headers, body = get(url, {"Range": "bytes=10-19"})
    assert status == 206 and body == bytes(range(10, 20)) and headers["Content-Range"] == "bytes 10-19/1024"
    status, _, body = get(url, {"Range": "bytes=-4"})
    assert status == 206 and body == bytes(range(252, 256))
    assert get(url, {"Range": "bytes=5000-"})[0] == 416
    assert get(url.replace(server.token, "wrong"))[0] == 403
    other = tmp_path / "secret.txt"
    other.write_text("no")
    assert get(server.media_url(other))[0] == 403


def test_server_ui_and_no_escape(server):
    status, headers, body = get(server.url)
    assert status == 200 and b"Open Recorder" in body
    assert get(server.url + "js/main.js")[1]["Content-Type"] == "text/javascript"
    assert get(server.url + "../../config.py")[0] in (403, 404)


def test_safe_wraps_errors():
    class A:
        @safe
        def good(self):
            return {"x": 1}

        @safe
        def bad(self):
            raise ValueError("nope")

        @safe
        def boom(self):
            raise RuntimeError("kaput")
    assert A().good() == {"ok": True, "x": 1}
    assert A().bad() == {"ok": False, "error": "nope"}
    assert A().boom()["ok"] is False


def test_project_panel_hides_prepared_media_and_keeps_imports(server, tmp_path, monkeypatch):
    import importlib

    from open_recorder.core import Media, Project
    from open_recorder.project import load, save

    paths = [tmp_path / "camera_take.mp4", tmp_path / "screen_take.mp4",
             tmp_path / "_edit" / "openrecorder" / "face_take.mp4",
             tmp_path / "_edit" / "openrecorder" / "slides" / "slide_take.mp4",
             tmp_path / ".openrecorder" / "cache" / "preview.mp4",
             tmp_path / "slide_intro.mp4"]
    # An old prepared project has no visibility flags. Its media must still play on the timeline.
    project = Project.from_dict({
        "media": {str(p): {"key": str(p), "path": str(p)} for p in paths},
        "lanes": [{"id": "lane", "name": "Video", "clips": [
            {"id": str(i), "media": str(p), "start": i, "src_in": 0, "src_out": 1}
            for i, p in enumerate(paths)
        ]}],
    })
    session = Session(tmp_path, server)
    session.project = project
    before = project.to_dict()
    payload = session.media_payload()
    assert {m["path"] for m in payload.values() if m["show_in_project"]} == {
        str(paths[0]), str(paths[1]), str(paths[5])}
    assert set(payload) == set(project.media)
    assert project.to_dict() == before

    # Explicit imports remain visible even if the selected file is in an edit workspace.
    monkeypatch.setattr(importlib.import_module("open_recorder.project.scan"), "to_media",
                        lambda folder, path: Media(key=str(path), path=str(path)))
    session.add_paths([str(paths[2])])
    session.project = load(tmp_path)
    assert session.media_payload()[str(paths[2])]["show_in_project"] is True
    session.project.media[str(paths[2])].show_in_project = False
    save(tmp_path, session.project)
    session.project = load(tmp_path)
    assert session.media_payload()[str(paths[2])]["show_in_project"] is False
    assert len(list(session.project.clips())) == len(paths)


def test_drag_preview_is_read_only_and_commit_is_one_undo_step(tmp_path, with_recording):
    from open_recorder.editor.api import Api

    ctl = Controller(Settings.load(tmp_path / "config.json"))
    try:
        ctl.set_root(str(tmp_path / "root"))
        ctl.create("Preview")
        s = ctl.session
        s.commit(with_recording, "Fixture")
        before = s.project.to_dict()
        saved = s.files.project.read_bytes()
        history = len(s.history._undo)
        clip = s.project.lane_by_role("face").clips[0]
        ops = [{"op": "trim", "clip": clip.id, "end": 10, "ripple": True}]
        api = Api(ctl, None)
        preview = api.preview(ops)
        assert preview["ok"] and preview["project"] != before
        assert s.project.to_dict() == before and s.files.project.read_bytes() == saved
        assert len(s.history._undo) == history
        result = api.apply(ops, "Ripple trim")
        assert result["ok"] and result["state"]["project"] == preview["project"]
        assert len(s.history._undo) == history + 1
        assert api.undo()["state"]["project"] == before
        assert api.redo()["state"]["project"] == preview["project"]
        # A drag clamped at the existing source end creates no extra undo step.
        count = len(s.history._undo)
        api.apply([{"op": "trim", "clip": clip.id, "end": 10, "ripple": True}], "No change")
        assert len(s.history._undo) == count
    finally:
        ctl.server.stop()


@needs_ffmpeg
def test_session_undo_keeps_new_media(server, tmp_path):
    make_take(tmp_path, "20260101_120000")
    s = Session(tmp_path, server)
    assert voice_keys(s.project) == ["camera_20260101_120000.mp4"]
    s.apply([{"op": "add_recording", "recording": "20260101_120000"}], "Add take")
    make_take(tmp_path, "20260101_130000")
    s.rescan()
    assert s.undo() == "Add take"
    assert not list(s.project.clips()) and len(s.project.media) == 4  # the timeline went back, the files did not
    assert s.redo() == "Add take"
    state = s.state()
    assert state["undo"] == "Add take" and all(m["url"].startswith(server.url) for m in state["media"].values())


class FakeWindow:
    def __init__(self):
        self.calls = []

    def minimize(self):
        self.calls.append("min")

    def restore(self):
        self.calls.append("restore")

    def evaluate_js(self, script):
        self.calls.append(script)


@needs_ffmpeg
def test_controller_project_and_take(tmp_path):
    cfg = Settings.load(tmp_path / "config.json")
    ctl = Controller(cfg)
    try:
        assert ctl.boot()["needs_root"]
        ctl.set_root(str(tmp_path / "root"))
        state = ctl.create("Day 1", "9:16")
        assert state["name"] == "Day 1" and state["project"]["sequence"]["aspect"] == "9:16"
        window = FakeWindow()
        ctl.window = window
        ctl.events.attach(window)
        make_take(ctl.session.folder, "20260101_120000")
        ctl._on_recorder({"event": "saved", "id": "20260101_120000", "seconds": 2, "folder": str(ctl.session.folder)})
        lanes = ctl.session.project.lanes
        assert [ln.role for ln in lanes] == ["face", "screen"] and ctl.session.history.labels()[0] == "Add take"
        assert "restore" in window.calls and any("take" in c for c in window.calls if isinstance(c, str))
        names = [p["name"] for p in ctl.projects()]
        assert "Day 1" in names and str(ctl.session.folder) in cfg.recent
    finally:
        ctl.server.stop()


def test_recorder_link_reads_events(tmp_path):
    got = []
    link = RecorderLink(got.append)
    link.folder = tmp_path
    script = ("import json\nprint('noise')\nprint(json.dumps({'event': 'recording', 'id': 'a'}))\n"
              "print(json.dumps({'event': 'saved', 'id': 'a', 'files': []}))\n")
    proc = subprocess.Popen([sys.executable, "-c", script], stdout=subprocess.PIPE, text=True)
    link._read(proc)
    assert [e["event"] for e in got] == ["recording", "saved", "exited"]
    assert got[1]["folder"] == str(tmp_path)


@needs_ffmpeg
def test_delete_media_takes_clips_and_undo_steps_with_it(server, tmp_path, monkeypatch):
    sent = []
    monkeypatch.setattr("open_recorder.win32.recycle", lambda p: (sent.append(p.name), p.unlink()))
    make_take(tmp_path, "20260101_120000")
    make_take(tmp_path, "20260101_130000")
    s = Session(tmp_path, server)
    s.apply([{"op": "add_recording", "recording": "20260101_120000"}], "Add take")
    s.apply([{"op": "add_recording", "recording": "20260101_130000"}], "Add take")
    result = s.delete_media(["screen_20260101_120000.mp4", "camera_20260101_120000.mp4"])
    assert sorted(sent) == ["camera_20260101_120000.mp4", "screen_20260101_120000.mp4"]
    assert result["clips"] == 2 and len(s.project.media) == 2
    assert all("120000" not in c.media for _, c in s.project.clips())
    while s.undo():  # no step can bring a deleted file's clips back
        assert all("120000" not in c.media for _, c in s.project.clips())
    linked = tmp_path.parent / "elsewhere.mp4"
    linked.write_bytes((tmp_path / "screen_20260101_130000.mp4").read_bytes())
    key = s.add_paths([str(linked)])[0]
    s.delete_media([key])
    assert linked.exists() and key not in s.project.media  # linked files only leave the project


@needs_ffmpeg
def test_open_at_start_lands_in_the_project(tmp_path):
    """--open DIR: the project is open before the page asks boot(), so the page skips the start screen."""
    cfg = Settings.load(tmp_path / "config.json")
    ctl = Controller(cfg)
    try:
        ctl.set_root(str(tmp_path / "root"))
        folder = tmp_path / "elsewhere" / "Lecture"
        folder.mkdir(parents=True)
        assert not ctl.open_at_start(str(folder))  # not a project yet: start screen
        assert ctl.boot()["open"] is None
        from open_recorder.project import store
        from open_recorder.core import Project
        store.save(folder, Project(name="AIC D1 1 - Test"))
        assert ctl.open_at_start(str(folder))
        boot = ctl.boot()
        assert boot["open"]["name"] == "AIC D1 1 - Test"
        assert str(folder.resolve()) in cfg.recent  # listed on the start screen next time
    finally:
        ctl.server.stop()


def test_open_flag_is_parsed(monkeypatch):
    seen = {}
    import open_recorder.editor.window as window
    monkeypatch.setattr(window, "run_editor", lambda config, debug=False, open_folder=None: seen.update(f=open_folder) or 0)
    from open_recorder.__main__ import main
    assert main(["--open", "C:/x/y"]) == 0 and seen["f"] == "C:/x/y"


def test_project_can_name_its_export_folder(server, tmp_path):
    """A tool that builds a project (a video skill) can send its exports somewhere else."""
    from open_recorder.core import Project
    from open_recorder.project import store
    folder, out = tmp_path / "proj", tmp_path / "finished"
    folder.mkdir()
    store.save(folder, Project(name="Lecture"))
    s = Session(folder, server)
    assert s.exports == folder / "Exports" and s.state()["exports"] == str(folder / "Exports")
    store.save(folder, Project(name="Lecture", export_dir=str(out)))
    s = Session(folder, server)
    assert s.exports == out and s.project.export_dir == str(out)
