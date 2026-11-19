"""A group move preserves clip relationships and performs at most one timeline insertion."""
import copy

import pytest

from open_recorder.core import Clip, Lane, OpError, apply


@pytest.fixture
def selection_project(project):
    project.lanes = [Lane(id=f"lane_{i}", name="") for i in range(4)]
    project.lanes[0].clips = [Clip(id="a", media="broll.mp4", start=2, src_in=1, src_out=3)]
    project.lanes[2].clips = [Clip(id="b", media="logo.png", start=7, src_in=0, src_out=3)]
    project.lanes[1].clips = [Clip(id="c", media="music.mp3", start=20, src_in=0, src_out=4,
                                 video=False)]
    project.lanes[3].clips = [Clip(id="d", media="broll.mp4", start=12, src_in=0, src_out=2)]
    return project


def move(project, **options):
    return apply(project, [{"op": "move_clips", "clips": ["a", "b"], "delta": 1, **options}])[0]


def test_group_keeps_gaps_and_metadata_in_empty_space(selection_project):
    original = selection_project.to_dict()
    moved = move(selection_project, delta=3)
    assert moved.find("a")[1].start == 5
    assert moved.find("b")[1].start == 10
    for cid in ("a", "b"):
        before = copy.deepcopy(selection_project.find(cid)[1])
        after = copy.deepcopy(moved.find(cid)[1])
        after.start = before.start
        assert after == before
    for cid in ("c", "d"):
        assert moved.find(cid) == selection_project.find(cid)
    assert selection_project.to_dict() == original
    assert moved.media == selection_project.media


@pytest.mark.parametrize("offset,expected_count", [(-2, 6), (2, 5)])
def test_vertical_move_adds_lanes_and_preserves_spacing(selection_project, offset, expected_count):
    moved = move(selection_project, delta=0, lane_offset=offset)
    indices = {lane.id: i for i, lane in enumerate(moved.lanes)}
    a_lane, a = moved.find("a")
    b_lane, b = moved.find("b")
    assert len(moved.lanes) == expected_count
    assert indices[b_lane.id] - indices[a_lane.id] == 2
    assert a.start == 2 and b.start == 7
    assert moved.find("c")[1].start == 20 and moved.find("d")[1].start == 12
    assert all(not lane.name for lane in moved.lanes)


def test_vertical_move_within_existing_lanes_keeps_other_material_fixed(selection_project):
    moved = move(selection_project, delta=0, lane_offset=1)
    assert moved.find("a")[0].id == "lane_1"
    assert moved.find("b")[0].id == "lane_3"
    assert moved.find("a")[1].start == 2 and moved.find("b")[1].start == 7
    assert moved.find("c")[1].start == 20 and moved.find("d")[1].start == 12


@pytest.mark.parametrize("overlap,blocked", [(0.000001, False), (1 / 30, True)])
def test_gap_only_group_move_accepts_a_rounded_seam_but_rejects_a_real_overlap(project, overlap, blocked):
    first = Clip(id="first", media="broll.mp4", start=0, src_in=1.14, src_out=4.006667)
    second = Clip(id="second", media=first.media, start=round(first.end - overlap, 6), src_in=4, src_out=6)
    project.lanes = [Lane(id="source", name="", clips=[first, second]), Lane(id="destination", name="")]
    operation = {"op": "move_clips", "clips": [first.id, second.id], "delta": 0,
                 "lane_offset": 1, "gap_only": True}
    if blocked:
        with pytest.raises(OpError, match="enough space"):
            apply(project, [operation])
        assert not project.lanes[1].clips
    else:
        moved, _ = apply(project, [operation])
        assert not moved.lanes[0].clips
        assert moved.lanes[1].clips == [first, second]


def test_left_boundary_clamps_the_whole_group(selection_project):
    moved = move(selection_project, delta=-100)
    assert moved.find("a")[1].start == 0
    assert moved.find("b")[1].start == 5


def test_occupied_destination_inserts_group_span_once(selection_project):
    p = selection_project
    p.lanes[0].clips.append(Clip(id="blocker", media="broll.mp4", start=6, src_in=0, src_out=2))
    moved = move(p, delta=4)
    assert moved.find("a")[1].start == 6 and moved.find("b")[1].start == 11
    assert moved.find("blocker")[1].start == 14
    assert moved.find("c")[1].start == 28 and moved.find("d")[1].start == 20
    assert not any(2 <= c.start < 6 for c in moved.lane("lane_0").clips)
    assert len(list(moved.clips())) == 5


def test_insert_splits_crossing_material_and_preserves_its_source(selection_project):
    p = selection_project
    p.lanes[0].clips.append(Clip(id="blocker", media="music.mp3", start=10, src_in=0, src_out=20,
                                video=False))
    moved = move(p, delta=10)
    pieces = sorted((c for c in moved.lane("lane_0").clips if c.media == "music.mp3"), key=lambda c: c.start)
    assert [(c.start, c.end) for c in pieces] == [(10, 12), (20, 38)]
    assert [(c.src_in, c.src_out) for c in pieces] == [(0, 2), (2, 20)]


def test_locked_source_stays_fixed_and_locked_destination_rejects_everything(selection_project):
    p = selection_project
    p.lanes[2].locked = True
    locked = copy.deepcopy(p.lanes[2])
    moved = move(p, delta=1)
    assert moved.find("a")[1].start == 3
    assert moved.lane(locked.id) == locked
    p.lanes[1].locked = True
    before = p.to_dict()
    with pytest.raises(OpError, match="destination lane is locked"):
        move(p, delta=1, lane_offset=1)
    assert p.to_dict() == before


def test_linked_partners_move_by_the_same_lane_and_time_offset(with_recording):
    p = with_recording
    face_lane = p.lane_by_role("face")
    face = face_lane.clips[0]
    screen = p.lane_by_role("screen").clips[0]
    moved, _ = apply(p, [{"op": "move_clips", "clips": [face.id], "delta": 4, "lane_offset": 1}])
    a_lane, a = moved.find(face.id)
    b_lane, b = moved.find(screen.id)
    assert (a.start, b.start) == (4, 4.5)
    assert moved.lanes.index(b_lane) - moved.lanes.index(a_lane) == 1
    assert (a.link, a.transform, b.transform) == (face.link, face.transform, screen.transform)
    independent, _ = apply(p, [{"op": "move_clips", "clips": [face.id], "delta": 30, "link": False}])
    assert independent.find(screen.id)[1] == screen


@pytest.mark.parametrize("options", [{"delta": float("nan")}, {"delta": float("inf")},
                                     {"lane_offset": 0.5}, {"lane_offset": float("inf")}])
def test_invalid_group_move_is_atomic(selection_project, options):
    before = selection_project.to_dict()
    with pytest.raises(OpError):
        move(selection_project, **options)
    assert selection_project.to_dict() == before


def test_noop_and_duplicate_ids_preserve_the_selection(selection_project):
    moved = move(selection_project, delta=0)
    assert moved.to_dict() == selection_project.to_dict()
    moved = move(selection_project, clips=["a", "b", "a"], delta=1)
    assert moved.find("a")[1].start == 3 and len(list(moved.clips())) == 4


def test_explicit_overwrite_keeps_selected_clips_intact(selection_project):
    p = selection_project
    p.lanes[0].clips.append(Clip(id="blocker", media="broll.mp4", start=6, src_in=0, src_out=2))
    moved = move(p, delta=4, insert=False)
    assert moved.find("blocker")[1] is None
    assert moved.find("a")[1].start == 6 and moved.find("b")[1].start == 11
    assert moved.find("c")[1].start == 20
