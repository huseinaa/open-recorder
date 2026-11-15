"""The 9:16 split default, the named layouts, set_layout, placing an image as it lands, and the user's own
editing rules riding along with every AI request."""
import pytest

from open_recorder.ai import Router, ask
from open_recorder.ai.base import Provider
from open_recorder.ai.context import system
from open_recorder.ai.guide import GUIDE
from open_recorder.ai.rules import MAX_CHARS, load_rules, save_rules
from open_recorder.core import OpError, Sequence, apply
from open_recorder.core import layout


def lane(p, role):
    return next(ln for ln in p.lanes if ln.role == role)


def px(t, seq):
    w, h = seq.size
    return t.x * w, t.y * h, t.w * w, t.h * h


# ---------- the 9:16 default ----------
def test_portrait_face_is_a_tall_rectangle_under_the_screen():
    seq = Sequence("9:16")
    x, y, w, h = px(layout.face(seq), seq)
    sx, sy, sw, sh = px(layout.screen(seq), seq)
    assert h > w and y >= sy + sh                       # under the screen, taller than wide
    assert y + h == pytest.approx(layout.SAFE_BOTTOM * 1920)   # bottom on the safe line
    assert x + w / 2 == pytest.approx(540)              # centered
    assert layout.face(seq).mask == "square"


def test_camera_only_recording_fills_a_portrait_frame():
    t = layout.face(Sequence("9:16"), with_screen=False)
    assert (t.x, t.y, t.w, t.h, t.mask) == (0, 0, 1, 1, "none")


def test_landscape_keeps_the_round_bubble():
    assert layout.face(Sequence("16:9")).mask == "circle"


def test_add_recording_in_portrait_gets_the_split(project):
    p, _ = apply(project, [{"op": "set_sequence", "aspect": "9:16"}, {"op": "add_recording", "recording": "1"}])
    t = lane(p, "face").clips[0].transform
    assert t.mask == "square" and t.h * 1920 > t.w * 1080


# ---------- named layouts ----------
@pytest.mark.parametrize("name", layout.LAYOUTS)
@pytest.mark.parametrize("aspect", ["16:9", "9:16"])
def test_every_layout_gives_a_box_for_face_and_screen(name, aspect):
    seq = Sequence(aspect)
    for role in ("face", "screen"):
        t = layout.named(seq, name, role)
        assert 0 < t.w <= 1 and 0 < t.h <= 1


def test_screen_first_face_is_inside_the_safe_edges():
    t = layout.named(Sequence("9:16"), "screen_first", "face")
    assert t.x >= 0.06 and t.y >= 0.14 and t.x + t.w < 0.5 and t.h > t.w * 1080 / 1920


def test_unknown_layout_is_refused():
    with pytest.raises(ValueError):
        layout.named(Sequence("9:16"), "flipped", "face")


# ---------- set_layout ----------
def test_set_layout_splits_and_lays_out_only_the_stretch(project):
    p, _ = apply(project, [{"op": "set_sequence", "aspect": "9:16"}, {"op": "add_recording", "recording": "1"}])
    p, notes = apply(p, [{"op": "set_layout", "start": 4, "end": 8, "layout": "hard"}])
    face, screen = lane(p, "face"), lane(p, "screen")
    inside = [c for c in face.clips if c.start >= 4 - 1e-6 and c.end <= 8 + 1e-6]
    assert len(inside) == 1 and inside[0].transform.y == 0.5 and inside[0].transform.mask == "none"
    outside = [c for c in face.clips if c not in inside]
    assert outside and all(c.transform.mask == "square" for c in outside)
    # the screen was split at the same times, and the pieces stay linked to the face's pieces
    s_inside = [c for c in screen.clips if c.start >= 4 - 1e-6 and c.end <= 8 + 1e-6]
    assert len(s_inside) == 1 and s_inside[0].transform.h == 0.5
    assert {c.link for c in face.clips} == {c.link for c in screen.clips}
    assert "hard" in notes[0]


def test_set_layout_needs_a_real_stretch(with_recording):
    with pytest.raises(OpError):
        apply(with_recording, [{"op": "set_layout", "start": 5, "end": 5, "layout": "face"}])
    with pytest.raises(OpError):
        apply(with_recording, [{"op": "set_layout", "start": 1, "end": 3, "layout": "flipped"}])


# ---------- add_clip with a box ----------
def test_add_clip_places_the_box_as_it_lands(with_recording):
    key = next(k for k, m in with_recording.media.items() if m.kind == "image") if any(
        m.kind == "image" for m in with_recording.media.values()) else None
    if key is None:
        pytest.skip("the sample project has no image")
    p, _ = apply(with_recording, [{"op": "add_clip", "media": key, "start": 1, "x": 0.3, "y": 0.15, "w": 0.4, "h": 0.2}])
    clip = next(c for _, c in p.clips() if c.media == key)
    assert (clip.transform.x, clip.transform.y, clip.transform.w, clip.transform.h) == (0.3, 0.15, 0.4, 0.2)


# ---------- the user's own rules ----------
def test_rules_round_trip_and_cap(tmp_path):
    f = tmp_path / "rules.md"
    assert load_rules(f) == ""
    assert save_rules("  - cut long pauses\r\n- keep demos  ", f) == "- cut long pauses\n- keep demos"
    assert load_rules(f) == "- cut long pauses\n- keep demos\n"
    assert len(save_rules("x" * (MAX_CHARS + 50), f)) == MAX_CHARS


def test_system_prompt_has_the_guide_then_the_users_rules():
    plain = system("")
    assert GUIDE in plain and "THE USER'S OWN RULES" not in plain
    mine = system("- keep every pause")
    assert mine.index(GUIDE) < mine.index("THE USER'S OWN RULES") < mine.index("- keep every pause")


class Spy(Provider):
    def __init__(self):
        self.name, self.label, self.systems = "claude", "Claude", []

    def run(self, system, prompt, schema, model="", effort="", timeout=0):
        self.systems.append(system)
        return {"reply": "ok", "ops": []}


def test_ask_sends_the_rules_with_the_request(with_recording):
    spy = Spy()
    ask(Router({"claude": spy}), with_recording, "tidy it", rules="- never cut my jokes")
    assert "- never cut my jokes" in spy.systems[0] and GUIDE in spy.systems[0]
