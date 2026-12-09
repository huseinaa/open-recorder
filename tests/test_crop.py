"""The crop: a picture zoomed and slid inside its box, in the project, the ops and a real export."""
import pytest

from open_recorder import ffmpeg
from open_recorder.core import Clip, Lane, Media, Project, Transform, apply
from open_recorder.core.layout import picture
from open_recorder.export import ExportJob
from open_recorder.export.graph import place

from test_render import mean_luma


def test_old_projects_load_uncropped():
    t = Transform.from_dict({"x": 0.1, "y": 0.2, "w": 0.3, "h": 0.3, "fit": "cover"})
    assert (t.zoom, t.pan_x, t.pan_y) == (1.0, 0.5, 0.5)
    assert not t.cropped


def test_picture_matches_fit_and_fill_when_uncropped():
    # A 2:1 picture in a 100 x 100 box.
    assert picture(Transform(fit="cover"), 200, 100, 100, 100) == (-50.0, 0.0, 200.0, 100.0)
    assert picture(Transform(fit="contain"), 200, 100, 100, 100) == (0.0, 25.0, 100.0, 50.0)
    # Zoomed twice, shown from its top-left corner.
    assert picture(Transform(fit="cover", zoom=2, pan_x=0, pan_y=0), 200, 100, 100, 100) == (0.0, 0.0, 400.0, 200.0)
    # Zoomed out: smaller than the box, held at the bottom right.
    assert picture(Transform(fit="cover", zoom=0.5, pan_x=1, pan_y=1), 200, 100, 100, 100) == (0.0, 50.0, 100.0, 50.0)


def test_set_transform_crops_without_moving_the_box():
    clip = Clip(id="c1", media="m", start=0, src_in=0, src_out=2, transform=Transform(x=0.1, y=0.1, w=0.3, h=0.3))
    p = Project(lanes=[Lane(id="l1", name="Face", clips=[clip])],
                media={"m": Media(key="m", path="m.mp4", width=1920, height=1080, duration=2)})
    p, _ = apply(p, [{"op": "set_transform", "clips": ["c1"], "zoom": 0.7, "pan_x": 0.4, "pan_y": 1.5}])
    t = p.find("c1")[1].transform
    assert (t.x, t.y, t.w, t.h) == (0.1, 0.1, 0.3, 0.3)
    assert (t.zoom, t.pan_x, t.pan_y) == (0.7, 0.4, 1.0)       # pan is held inside 0 to 1
    p, _ = apply(p, [{"op": "set_transform", "clips": ["c1"], "zoom": 50}])
    assert p.find("c1")[1].transform.zoom == 20.0


def test_uncropped_graph_is_unchanged():
    m = Media(key="m", path="m.mp4", width=1920, height=1080)
    clip = Clip(id="c", media="m", start=0, src_in=0, src_out=1, transform=Transform(w=0.5, h=0.5, fit="cover"))
    assert "pad=" not in place(clip, m, 1920, 1080).scale


def half_and_half(path):
    """A 400 x 200 picture: white on the left half, black on the right."""
    ffmpeg.run([ffmpeg.FFMPEG, "-v", "error", "-y", "-f", "lavfi", "-i", "color=white:s=200x200:d=1",
                "-f", "lavfi", "-i", "color=black:s=200x200:d=1", "-filter_complex", "[0][1]hstack",
                "-frames:v", "1", str(path)], check=True)


@pytest.mark.skipif(not ffmpeg.available(), reason="ffmpeg is not installed")
@pytest.mark.parametrize("crop,left,right", [
    ({}, "white", "black"),                                # filled: the middle of the picture
    ({"pan_x": 0.0}, "white", "white"),                    # slid to show its left part
    ({"pan_x": 1.0}, "black", "black"),                    # and its right part
    ({"zoom": 0.5, "pan_y": 0.0}, "white", "black"),       # zoomed out to the whole picture, at the top
])
def test_export_shows_the_cropped_part(tmp_path, crop, left, right):
    img = tmp_path / "half.png"
    half_and_half(img)
    t = Transform(x=0, y=0, w=1, h=1, fit="cover", **crop)
    clip = Clip(id="c", media="img", start=0, src_in=0, src_out=1, transform=t)
    p = Project(lanes=[Lane(id="l", name="Pic", clips=[clip])],
                media={"img": Media(key="img", path=str(img), kind="image", width=400, height=200, duration=1)})
    p.sequence.aspect = "1:1"
    done = {}
    out = tmp_path / "out.mp4"
    ExportJob(p, out, tmp_path / "cache", encoder="libx264", on_done=lambda ok, msg: done.update(ok=ok, msg=msg))._run()
    assert done["ok"], done["msg"]
    tone = {"white": lambda v: v > 200, "black": lambda v: v < 40}
    # Sample a band at the top (inside the picture even when zoomed out).
    assert tone[left](mean_luma(out, 0.3, "200:100:100:60")), "left"
    assert tone[right](mean_luma(out, 0.3, "200:100:780:60")), "right"
    if crop.get("zoom") == 0.5:
        assert mean_luma(out, 0.3, "200:100:440:900") < 40, "zoomed out: empty below the picture"
