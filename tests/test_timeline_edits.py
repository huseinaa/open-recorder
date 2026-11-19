"""Editing regressions: restore source handles, insert time, and mix clip types on any lane."""
import copy

import pytest

from open_recorder.core import OpError, Project, apply
from open_recorder.export.graph import build


def edit(project, **operation):
    return apply(project, [operation])[0]


def recording_middle(project):
    p, _ = apply(project, [{"op": "add_recording", "recording": "1"},
                           {"op": "split", "t": 5}, {"op": "split", "t": 10}])
    face = p.lane_by_role("face")
    middle = next(c for c in face.clips if c.start == 5)
    later = next(c for c in face.clips if c.start == 10)
    return p, middle.id, later.id


@pytest.mark.parametrize("edge,value,source", [("end", 8, (5, 8)), ("start", 7, (7, 10))])
def test_ripple_trim_shorten_and_restore(project, edge, value, source):
    p, middle, later = recording_middle(project)
    original_sources = copy.deepcopy(p.media)
    shorter = edit(p, op="trim", clip=middle, ripple=True, **{edge: value})
    c = shorter.find(middle)[1]
    assert c.start == 5
    assert (c.src_in, c.src_out) == source
    assert shorter.find(later)[1].start == 8
    restored = edit(shorter, op="trim", clip=middle, ripple=True,
                    **{edge: 10 if edge == "end" else 3})
    c = restored.find(middle)[1]
    assert (c.start, c.src_in, c.src_out) == (5, 5, 10)
    assert restored.find(later)[1].start == 10
    assert restored.media == original_sources


def test_ripple_restore_keeps_linked_recording_offsets(with_recording):
    p = edit(with_recording, op="add_recording", recording="1")
    face = p.lane_by_role("face").clips[0]
    screen = p.lane_by_role("screen").clips[0]
    later = {c.id: c.start for _, c in p.clips() if c.start >= 21}
    p = edit(p, op="trim", clip=face.id, start=2, ripple=True)
    assert p.find(face.id)[1].start == 0
    assert p.find(screen.id)[1].start == 0.5
    assert p.find(screen.id)[1].src_in == 2
    for cid, start in later.items():
        assert p.find(cid)[1].start == start - 2
    p = edit(p, op="trim", clip=face.id, start=-2, ripple=True)
    assert p.find(face.id)[1].src_in == p.find(screen.id)[1].src_in == 0
    for cid, start in later.items():
        assert p.find(cid)[1].start == start


def test_ripple_trim_skips_locked_linked_lane_and_respects_source_limits(project):
    p, middle, _ = recording_middle(project)
    screen = p.lane_by_role("screen")
    screen.locked = True
    locked = copy.deepcopy(screen)
    p = edit(p, op="trim", clip=middle, end=1000, ripple=True)
    assert p.find(middle)[1].src_out == 20
    assert p.lane(screen.id) == locked
    p = edit(p, op="trim", clip=middle, start=-1000, ripple=True)
    assert p.find(middle)[1].src_in == 0
    p = edit(p, op="trim", clip=middle, end=-1000, ripple=True)
    assert p.find(middle)[1].duration == pytest.approx(0.05)
    assert p.lane(screen.id) == locked
    with pytest.raises(OpError):
        edit(p, op="trim", clip=locked.clips[0].id, end=1, ripple=True)


def test_insert_splits_crossing_clips_and_shifts_unlocked_lanes(project):
    p, _ = apply(project, [{"op": "add_recording", "recording": "1"},
                           {"op": "add_lane"}])
    destination = p.lanes[0]
    p = edit(p, op="add_clip", media="logo.png", lane=destination.id, start=5, src_out=2, insert=True)
    for role in ("face", "screen"):
        clips = sorted(p.lane_by_role(role).clips, key=lambda c: c.start)
        assert clips[0].end == 5
        assert clips[1].start == 7
        assert clips[1].src_in == pytest.approx(5 if role == "face" else 4.5)
    right_face = p.lane_by_role("face").clips[1]
    right_screen = p.lane_by_role("screen").clips[1]
    assert right_face.link == right_screen.link
    assert len(p.media) == len(project.media)


def test_insert_recording_shifts_once_and_preserves_locked_lane(with_recording):
    p = copy.deepcopy(with_recording)
    old_screen_id = p.lane_by_role("screen").id
    p.lane_by_role("screen").role = ""
    p.lane_by_role("face").role = ""
    p.lanes[0].locked = True
    locked = copy.deepcopy(p.lanes[0])
    p = edit(p, op="add_recording", recording="1", start=5, insert=True)
    assert p.lane(locked.id) == locked
    old_screen = p.lane(old_screen_id).clips
    assert sum(c.duration for c in old_screen) == pytest.approx(20.5)
    assert max(c.end for c in old_screen) == pytest.approx(42)


def test_insert_move_leaves_source_gap_and_keeps_destination_material(project):
    p, _ = apply(project, [{"op": "add_lane"}, {"op": "add_lane", "kind": "audio"}])
    src, dst = p.lanes
    p = edit(p, op="add_clip", media="broll.mp4", lane=src.id, start=0)
    moving = p.lane(src.id).clips[0]
    p = edit(p, op="add_clip", media="music.mp3", lane=dst.id, start=0, src_out=10)
    p = edit(p, op="move", clip=moving.id, lane=dst.id, start=4, insert=True)
    assert not p.lane(src.id).clips
    clips = sorted(p.lane(dst.id).clips, key=lambda c: c.start)
    assert [(c.start, c.end) for c in clips] == [(0, 4), (4, 12), (12, 18)]
    assert [(c.src_in, c.src_out) for c in clips if c.media == "music.mp3"] == [(0, 4), (4, 10)]
    assert p.find(moving.id)[1].video


def test_every_clip_type_works_on_one_legacy_lane(project, tmp_path):
    p = edit(project, op="add_lane", kind="audio")
    destination = p.lanes[0].id
    p, _ = apply(p, [{"op": "add_clip", "media": "broll.mp4", "lane": destination, "start": 0},
                     {"op": "add_clip", "media": "logo.png", "lane": destination, "start": 8},
                     {"op": "add_clip", "media": "music.mp3", "lane": destination, "start": 13, "src_out": 2},
                     {"op": "add_blur", "lane": destination, "start": 15, "end": 17}])
    clips = p.lane(destination).clips
    assert [c.video for c in clips] == [True, True, False, True]
    assert clips[-1].effect == "blur"
    graph = build(p, tmp_path / "out.mp4", ["-c:v", "libx264"], tmp_path).graph
    assert "gblur" in graph and "overlay" in graph and "amix" in graph
    assert Project.from_dict(p.to_dict()).to_dict() == p.to_dict()


def test_load_legacy_lanes_preserves_audio_only_and_blur_behavior():
    raw = {"id": "clip1", "media": "source", "start": 0, "src_in": 0, "src_out": 5}
    p = Project.from_dict({"lanes": [
        {"id": "a", "name": "Sound", "kind": "audio", "clips": [raw]},
        {"id": "b", "name": "Effect", "kind": "blur", "clips": [{**raw, "id": "clip2", "media": ""}]},
        {"id": "c", "name": "Face", "role": "face", "clips": [{**raw, "id": "clip3"}]},
    ]})
    assert not p.lanes[0].clips[0].video
    assert p.lanes[1].clips[0].effect == "blur"
    assert p.clip_role(p.lanes[2].clips[0]) == "face"
    assert Project.from_dict(p.to_dict()).to_dict() == p.to_dict()


def test_layout_follows_clips_moved_to_generic_lanes(with_recording):
    p = edit(with_recording, op="add_lane")
    face = p.lane_by_role("face").clips[0]
    destination = p.lanes[0].id
    p = edit(p, op="move", clip=face.id, lane=destination, start=0)
    p = edit(p, op="set_layout", start=2, end=4, layout="face")
    changed = [c for c in p.lane(destination).clips if c.start == 2]
    assert len(changed) == 1 and changed[0].transform.w == changed[0].transform.h == 1


def test_linked_move_onto_peer_lane_keeps_both_clips(with_recording):
    face = with_recording.lane_by_role("face").clips[0]
    screen_lane = with_recording.lane_by_role("screen")
    screen = screen_lane.clips[0]
    p = edit(with_recording, op="move", clip=face.id, lane=screen_lane.id, start=0, insert=True)
    face_lane, moved_face = p.find(face.id)
    other_lane, moved_screen = p.find(screen.id)
    assert face_lane.id != other_lane.id
    assert moved_face.link == moved_screen.link
    assert moved_face.start == 0 and moved_screen.start == 0.5
    assert moved_face.duration == face.duration and moved_screen.duration == screen.duration


def test_noop_insert_move_does_not_shift_other_material(with_recording):
    face = with_recording.lane_by_role("face").clips[0]
    p = edit(with_recording, op="move", clip=face.id, start=face.start, insert=True)
    assert p.to_dict() == with_recording.to_dict()
