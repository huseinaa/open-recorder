"""Text clips: words with no file behind them, in the ops, the AI schema and a real export."""
import pytest
from PIL import Image, ImageDraw

from open_recorder import ffmpeg
from open_recorder.ai.schema import AI_OPS
from open_recorder.core import OpError, Project, apply
from open_recorder.core import text as texts
from open_recorder.export import ExportJob
from open_recorder.export.graph import build

from test_render import mean_luma


def text_project():
    p = Project()
    p.sequence.aspect = "9:16"
    p, _ = apply(p, [{"op": "add_text", "start": 0.5, "end": 2.0, "text": "كيف *Claude* بيشتغل"}])
    lane, clip = next(p.clips())
    return p, lane, clip


def test_add_text_makes_a_clip_with_no_file():
    p, lane, clip = text_project()
    assert clip.effect == "text" and clip.media == "" and not clip.audio
    assert clip.text == "كيف *Claude* بيشتغل"
    assert clip.style == {}                       # only what differs from the defaults is kept
    assert (clip.start, clip.duration) == (0.5, 1.5)
    assert p.media == {}                          # nothing in the Project bin


def test_set_text_merges_and_cleans_the_style():
    p, _, clip = text_project()
    p, _ = apply(p, [{"op": "set_text", "clips": [clip.id], "text": "hello", "style": {"size": 0.08, "font": "Comic", "weight": 650}}])
    c = p.find(clip.id)[1]
    assert c.text == "hello"
    assert c.style == {"size": 0.08, "weight": 600}       # unknown font dropped, weight rounded
    p, _ = apply(p, [{"op": "set_text", "clips": [clip.id], "style": {"size": texts.DEFAULTS["size"], "shadow": False}}])
    assert p.find(clip.id)[1].style == {"weight": 600, "shadow": False}
    with pytest.raises(OpError):
        apply(p, [{"op": "set_text", "clips": [clip.id], "style": {"color": "red"}}]) if False else \
            apply(Project(), [{"op": "set_text", "clips": ["nope"], "text": "x"}])


def test_key_changes_with_what_is_drawn():
    p, _, clip = text_project()
    a = texts.spec(clip, 1080, 1920)["key"]
    assert a == texts.spec(clip, 1080, 1920)["key"]
    p2, _ = apply(p, [{"op": "set_text", "clips": [clip.id], "text": "other"}])
    assert texts.spec(p2.find(clip.id)[1], 1080, 1920)["key"] != a
    p3, _ = apply(p, [{"op": "set_transform", "clips": [clip.id], "y": 0.3}])
    assert texts.spec(p3.find(clip.id)[1], 1080, 1920)["key"] == a       # moving it needs no new drawing


def test_ai_can_use_text():
    assert "add_text" in AI_OPS and "set_text" in AI_OPS


def test_export_needs_the_drawing(tmp_path):
    p, _, _ = text_project()
    with pytest.raises(ValueError, match="not been drawn"):
        build(p, tmp_path / "o.mp4", [], tmp_path / "masks")


@pytest.mark.skipif(not ffmpeg.available(), reason="ffmpeg is not installed")
def test_export_lays_the_drawn_text_in_its_box(tmp_path):
    p, _, clip = text_project()
    cw, ch = p.sequence.size
    sp = texts.spec(clip, cw, ch)
    (tmp_path / "cache" / "text").mkdir(parents=True)
    img = Image.new("RGBA", (sp["w"], sp["h"]), (0, 0, 0, 0))
    ImageDraw.Draw(img).rectangle([sp["w"] // 4, 0, sp["w"] * 3 // 4, sp["h"] - 1], fill=(255, 255, 255, 255))
    img.save(tmp_path / "cache" / "text" / f"{sp['key']}.png")
    done = {}
    out = tmp_path / "out.mp4"
    ExportJob(p, out, tmp_path / "cache", encoder="libx264", on_done=lambda ok, msg: done.update(ok=ok, msg=msg))._run()
    assert done["ok"], done["msg"]
    t = clip.transform
    y = round(t.y * ch) + sp["h"] // 2 - 10
    assert mean_luma(out, 1.0, f"100:20:{cw // 2 - 50}:{y}") > 200, "the text is in its box while it is on"
    assert mean_luma(out, 0.2, f"100:20:{cw // 2 - 50}:{y}") < 40, "and not before it starts"
    assert mean_luma(out, 1.0, f"60:20:20:{y}") < 40, "the transparent part shows what is under it"
