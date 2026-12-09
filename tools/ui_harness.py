"""Drive the editor's real back end and page in a headless browser, with no window on screen.

    python tools/ui_harness.py OUT_DIR            # builds a demo project, walks the UI, saves screenshots

The page talks to the real Controller and Api through a Playwright-exposed function instead of
pywebview, and the events Python pushes are pumped into the page. Needs `pip install playwright`
and Microsoft Edge (the same engine as the editor's WebView2)."""
from __future__ import annotations

import copy
import json
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from playwright.sync_api import sync_playwright  # noqa: E402

from open_recorder import ffmpeg  # noqa: E402
from open_recorder.core import History, Project, apply  # noqa: E402
from open_recorder.config import Settings  # noqa: E402
from open_recorder.editor.api import Api  # noqa: E402
from open_recorder.editor.assistant import Assistant  # noqa: E402
from open_recorder.editor.controller import Controller  # noqa: E402
from open_recorder.editor.window import _on_drop  # noqa: E402
from open_recorder.export import ExportJob  # noqa: E402
from open_recorder.project import add_file  # noqa: E402

SHIM = """
window.pywebview = { api: new Proxy({}, { get: (_, name) => (...args) =>
  window.__rpc(String(name), JSON.stringify(args)).then(r => JSON.parse(r)) }) };
window.addEventListener('DOMContentLoaded', () => setTimeout(() => window.dispatchEvent(new Event('pywebviewready')), 50));
"""


class FakeWindow:
    """Stands in for the pywebview window: collects pushed events, ignores minimize/restore."""

    def __init__(self):
        self.scripts: list[str] = []
        self.lock = threading.Lock()
        self.width, self.height = 1440, 900

    def evaluate_js(self, script):
        with self.lock:
            self.scripts.append(script)

    def take(self):
        with self.lock:
            out, self.scripts = self.scripts, []
        return out

    def minimize(self):
        pass

    def restore(self):
        pass

    def create_file_dialog(self, *a, **k):
        return None


def make_take(folder: Path, rid: str, seconds: int, offset: float, tone_gap: bool = True) -> None:
    """A screen file (moving test card) and a camera file (another card + a tone with pauses)."""
    for kind in ("screen", "camera"):
        src = "testsrc2=size=1920x1080:rate=30" if kind == "screen" else "smptebars=size=1280x720:rate=30"
        cmd = [ffmpeg.FFMPEG, "-y", "-v", "error", "-f", "lavfi", "-i", f"{src}:duration={seconds}"]
        if kind == "camera":
            expr = "sin(2*PI*220*t)*0.4*(lt(mod(t,4),2.5))" if tone_gap else "sin(2*PI*220*t)*0.4"
            cmd += ["-f", "lavfi", "-i", f"aevalsrc='{expr}':s=48000:d={seconds}", "-c:a", "aac"]
        cmd += ["-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p"]
        if kind == "screen":
            cmd += ["-metadata", f"screen_offset={offset}", "-movflags", "+use_metadata_tags"]
        subprocess.run(cmd + [str(folder / f"{kind}_{rid}.mp4")], check=True)



def verify_timeline_gestures(page, ctl, pump, shot):
    """Real pointer events through the page, preview API, edit engine and undo history."""
    original = ctl.session.project.to_dict()
    sources = len(original['media'])

    def show(project):
        ctl.session.project = project
        ctl.session.history = History()
        ctl.session.allow()
        page.evaluate("""async payload => {
            const { loadState, set } = await import('./js/store.js');
            loadState(payload);
            set({ tool: 'select', snap: false, link: true, pps: 45, playhead: 0, selection: [], focus: null });
        }""", ctl.session.state())
        pump(250)
        page.locator('.tl-scroll').evaluate('(el) => { el.scrollLeft = 0; el.scrollTop = 0; }')

    def snapshot():
        return ctl.session.project.to_dict()

    def drag_edge(cid, edge, seconds, cancel=None):
        edge_el = page.locator(f'.clip[data-clip="{cid}"] .edge.{edge}')
        edge_el.scroll_into_view_if_needed()
        box = edge_el.bounding_box()
        x, y = box['x'] + box['width'] / 2, box['y'] + box['height'] / 2
        page.mouse.move(x, y)
        page.mouse.down()
        page.mouse.move(x + seconds * 45, y, steps=8)
        pump(300)
        if cancel == 'escape':
            page.keyboard.press('Escape')
        elif cancel == 'pointer':
            page.dispatch_event('.tl-lanes', 'pointercancel', {'pointerId': 1})
        elif cancel == 'blur':
            page.evaluate("window.dispatchEvent(new Event('blur'))")
        preview = page.evaluate("async () => (await import('./js/store.js')).state.timelinePreview")
        page.mouse.up()
        pump(350)
        return preview

    base = Project.from_dict({**original, 'lanes': []})
    base, _ = apply(base, [{'op': 'add_recording', 'recording': '20261112_101500'},
                           {'op': 'split', 't': 4}, {'op': 'split', 't': 8}])
    face = base.lane_by_role('face')
    middle = next(c for c in face.clips if c.start == 4).id
    later = next(c for c in face.clips if c.start == 8).id
    show(base)
    verify_timeline_zoom(page, pump)
    show(base)
    first = face.clips[0]
    row = page.locator(f'.lane[data-lane="{face.id}"]')
    clip = row.locator(f'.clip[data-clip="{first.id}"]')
    assert abs(clip.bounding_box()['x'] - row.bounding_box()['x']) < 1
    assert page.locator('.playhead').evaluate('(el) => el.style.left') == '0px'
    page.keyboard.press('b')
    before = snapshot()
    preview = drag_edge(middle, 'r', -1)
    assert preview is not None
    assert snapshot() == preview
    assert ctl.session.project.find(middle)[1].src_out == 7
    assert ctl.session.project.find(later)[1].start == 7
    assert len(ctl.session.history._undo) == 1
    page.keyboard.press('Control+z')
    pump(300)
    assert snapshot() == before
    page.keyboard.press('Control+y')
    pump(300)
    assert ctl.session.project.find(later)[1].start == 7
    assert not page.locator('.toast').count()
    drag_edge(middle, 'r', 1)
    assert ctl.session.project.find(middle)[1].src_out == 8
    assert ctl.session.project.find(later)[1].start == 8
    drag_edge(middle, 'l', 1)
    assert ctl.session.project.find(middle)[1].src_in == 5
    assert ctl.session.project.find(middle)[1].start == 4
    drag_edge(middle, 'l', -1)
    assert ctl.session.project.find(middle)[1].src_in == 4
    assert ctl.session.project.find(later)[1].start == 8
    assert page.locator('.bin-item').count() == sources

    for cancel in ('escape', 'pointer', 'blur'):
        before, history = snapshot(), len(ctl.session.history._undo)
        drag_edge(middle, 'r', -1, cancel=cancel)
        assert snapshot() == before and len(ctl.session.history._undo) == history
        assert page.evaluate("async () => (await import('./js/store.js')).state.timelinePreview === null")

    # A rejected commit restores the saved timeline and clears the preview.
    page.evaluate("""() => {
        window.savedApi = window.pywebview.api;
        window.pywebview.api = new Proxy({}, { get: (_, name) => name === 'apply'
            ? async () => ({ ok: false, error: 'Harness rejected edit' }) : window.savedApi[name] });
    }""")
    before, history = snapshot(), len(ctl.session.history._undo)
    drag_edge(middle, 'r', -1)
    assert snapshot() == before and len(ctl.session.history._undo) == history
    assert page.evaluate("async () => !(await import('./js/store.js')).state.editing")
    page.evaluate('() => { window.pywebview.api = window.savedApi; }')
    page.locator('.toast').filter(has_text='Harness rejected edit').locator('button').click()

    # A locked lane stays fixed while the other lane ripples.
    locked = Project.from_dict(snapshot())
    locked.lane_by_role('screen').locked = True
    show(locked)
    page.keyboard.press('b')
    screen_snapshot = snapshot()['lanes'][1]
    drag_edge(middle, 'r', -1)
    assert snapshot()['lanes'][1] == screen_snapshot

    # Project media can be dropped in a gap, and an occupied destination preserves the timeline.
    show(base)
    before = snapshot()
    destination = page.locator(f'.lane[data-lane="{face.id}"]').bounding_box()
    source = page.locator('.bin-item').filter(has_text='camera_20261112_102200.mp4').bounding_box()
    page.mouse.move(source['x'] + 30, source['y'] + 30)
    page.mouse.down()
    page.mouse.move(destination['x'] + 6 * 45, destination['y'] + 25, steps=15)
    pump(250)
    assert page.locator('.tl-feedback:visible').count() == 1
    page.mouse.up()
    pump(350)
    assert snapshot() == before and not ctl.session.history.can_undo
    page.locator('.toast').filter(has_text="enough space").locator('button').click()
    page.mouse.move(source['x'] + 30, source['y'] + 30)
    page.mouse.down()
    page.mouse.move(destination['x'] + 13 * 45, destination['y'] + 25, steps=15)
    page.mouse.up()
    pump(350)
    clips = ctl.session.project.lane(face.id).clips
    assert any(c.start == 13 and '102200' in c.media for c in clips)
    assert ctl.session.project.find(later)[1].start == 8
    assert page.locator('.bin-item').count() == sources
    assert len(ctl.session.history._undo) == 1
    shot('04b-gap-placement')

    # A move into occupied space shows its blocked position and preserves the entire timeline.
    show(base)
    before = snapshot()
    box = page.locator(f'.clip[data-clip="{middle}"]').bounding_box()
    page.mouse.move(box['x'] + 30, box['y'] + 25)
    page.mouse.down()
    page.mouse.move(box['x'] + 30 + 2 * 45, box['y'] + 25, steps=10)
    pump(300)
    assert page.locator('.blocked-clip:visible').count() == 1
    page.mouse.up()
    pump(350)
    assert snapshot() == before and not ctl.session.history.can_undo
    page.locator('.toast').filter(has_text="enough space").locator('button').click()

    verify_group_gestures(page, ctl, pump, show)
    shot('04d-group-selection')

    # Duplicate aliases of a source produce one original-file entry.
    dedup = Project.from_dict(original)
    first = next(iter(dedup.media.values()))
    alias = copy.deepcopy(first)
    alias.key = 'source-alias'
    dedup.media[alias.key] = alias
    show(dedup)
    assert page.locator('.bin-item').count() == sources
    page.reload()
    pump(600)
    assert page.locator('.bin-item').count() == sources

    # All four clip types preview and export together on one legacy audio lane.
    from PIL import Image

    assets = Path(tempfile.mkdtemp(prefix='or-mixed-media-'))
    Image.new('RGB', (320, 180), '#32a852').save(assets / 'slide.png')
    subprocess.run([ffmpeg.FFMPEG, '-v', 'error', '-f', 'lavfi', '-i', 'sine=duration=1',
                    str(assets / 'sound.wav')], check=True)
    mixed = Project.from_dict({**original, 'lanes': []})
    image = add_file(ctl.session.folder, mixed, assets / 'slide.png')
    sound = add_file(ctl.session.folder, mixed, assets / 'sound.wav')
    verify_slide_clipboard(page, ctl, pump, show, base, mixed.media[image])
    mixed, _ = apply(mixed, [{'op': 'add_lane', 'kind': 'audio'}])
    target = mixed.lanes[0].id
    mixed, _ = apply(mixed, [
        {'op': 'add_clip', 'media': 'camera_20261112_101500.mp4', 'lane': target, 'start': 0, 'src_out': 1},
        {'op': 'add_clip', 'media': image, 'lane': target, 'start': 1, 'src_out': 1},
        {'op': 'add_clip', 'media': sound, 'lane': target, 'start': 2, 'src_out': 1},
        {'op': 'add_blur', 'lane': target, 'start': 3, 'end': 4},
    ])
    show(mixed)
    assert page.locator('.stage video').count() == 1
    assert page.locator('.stage img').count() == 1
    assert page.locator('.mon-body > .hidden audio').count() == 1
    assert page.locator('.stage .blur').count() == 1
    page.evaluate("async () => { (await import('./js/actions.js')).seek(1.2); }")
    pump(200)
    assert page.locator('.stage .layer:visible img').count() == 1
    shot('04c-mixed-media-lane')
    result = {}
    job = ExportJob(mixed, assets / 'mixed.mp4', assets / 'cache', encoder='libx264',
                    on_done=lambda ok, msg: result.update(ok=ok, msg=msg))
    job._run()
    assert result['ok'], result['msg']
    verify_project_media_drops(page, ctl, pump, show, assets)
    show(Project.from_dict(original))
    print('timeline pointer checks passed')


def verify_project_media_drops(page, ctl, pump, show, assets):
    from PIL import Image

    still = assets / '01-drop.png'
    video = assets / '02-drop.mp4'
    Image.new('RGB', (96, 54), 'green').save(still)
    subprocess.run([ffmpeg.FFMPEG, '-v', 'error', '-f', 'lavfi', '-i', 'color=white:s=96x54:r=24:d=0.5',
                    '-c:v', 'libx264', str(video)], check=True)
    still, video = still.resolve(), video.resolve()
    current = ctl.session.project.to_dict()
    show(Project.from_dict({**current, 'lanes': []}))
    surface = page.locator('.tl-scroll').bounding_box()
    x, y = int(surface['x'] + 90), int(surface['y'] + 48)
    row = page.locator('.bin-item')
    still_row, video_row = row.filter(has_text=still.name), row.filter(has_text=video.name)

    def drop(paths, x, y):
        _on_drop(ctl)({'dataTransfer': {'files': [{'pywebviewFullPath': str(p)} for p in paths]},
                       'clientX': x, 'clientY': y})
        pump(500)

    def undo():
        page.locator('#undo-btn').click()
        pump(350)

    def selected():
        return page.locator('.bin-item.selected .info b').all_text_contents()

    def clips():
        return ctl.session.project.lanes[0].clips

    drop([video, still], x, y)
    first, second = clips()
    assert (Path(first.media), Path(second.media)) == (video, still), (first.media, second.media)
    assert (first.start, first.end, second.start, second.duration) == (2, 2.5, 2.5, 5)
    assert still_row.count() == video_row.count() == 1
    assert page.locator('.clip.k-image').count() == page.locator('.clip.k-video').count() == 1

    drop([still], x, y)
    assert len(ctl.session.project.lanes) == 2 and clips()[0].start == 2
    undo()
    head = page.locator('.area-media .panel-head').bounding_box()
    drop([video], int(head['x'] + 20), int(head['y'] + 10))
    assert clips()[-1].start == second.end
    assert video_row.count() == 1
    undo()

    def drag_selection():
        src = video_row.bounding_box()
        page.mouse.move(src['x'] + 24, src['y'] + 24)
        page.mouse.down()
        page.mouse.move(surface['x'] + 450, y, steps=12)
        page.mouse.up()
        pump(450)
        a, b = clips()[-2:]
        assert (Path(a.media), Path(b.media)) == (still, video)
        assert (a.start, a.end, b.start) == (10, 15, 15)
        undo()
        assert [Path(c.media) for c in clips()] == [video, still]

    still_row.click()
    video_row.click(modifiers=['Shift'])
    assert selected() == [still.name, video.name]
    video_row.click(modifiers=['Control'])
    assert selected() == [still.name]
    video_row.click(modifiers=['Control'])
    drag_selection()
    assert selected() == [still.name, video.name]

    first_box, last_box = still_row.bounding_box(), video_row.bounding_box()
    page.mouse.move(last_box['x'] - 3, last_box['y'] + last_box['height'] + 3)
    page.mouse.down()
    page.mouse.move(first_box['x'] + 32, first_box['y'] + 2, steps=12)
    assert page.locator('.bin-marquee').is_visible()
    page.mouse.up()
    assert selected() == [still.name, video.name]
    drag_selection()
    undo()
    assert not list(ctl.session.project.clips())
    assert still_row.count() == video_row.count() == 1
    print('Explorer drop routing and Project selection checks passed')



def verify_timeline_zoom(page, pump):
    scroll = page.locator('.tl-scroll')

    def view():
        return scroll.evaluate("""async el => {
            const { state } = await import('./js/store.js');
            return { scale: state.pps, time: state.playhead, left: el.scrollLeft, width: el.clientWidth,
                offset: parseFloat(el.querySelector('.playhead').style.left) - el.scrollLeft };
        }""")

    def setup(pps, playhead, left):
        page.evaluate("""async patch => (await import('./js/store.js')).set(patch)""",
                      {'pps': pps, 'playhead': playhead})
        pump(200)
        scroll.evaluate('(el, left) => { el.scrollLeft = left; }', left)
        pump(100)

    def stays_anchored(action, zoom_in):
        before = view()
        action()
        pump(200)
        after = view()
        assert after['scale'] != before['scale']
        assert (after['scale'] > before['scale']) == zoom_in
        assert after['time'] == before['time']
        assert abs(after['offset'] - before['offset']) < 2, (before, after)

    def wheel(delta):
        box = scroll.bounding_box()
        page.mouse.move(box['x'] + 40, box['y'] + 45)
        page.keyboard.down('Control')
        page.mouse.wheel(0, delta)
        page.keyboard.up('Control')

    setup(100, 9, 500)
    stays_anchored(lambda: page.get_by_title('Zoom in (+)').click(), True)
    stays_anchored(lambda: page.get_by_title('Zoom out (-)').click(), False)
    stays_anchored(lambda: page.keyboard.press('='), True)
    stays_anchored(lambda: page.keyboard.press('-'), False)
    stays_anchored(lambda: wheel(-100), True)
    stays_anchored(lambda: wheel(100), False)
    stays_anchored(lambda: page.get_by_title('Zoom', exact=True).press('ArrowRight'), True)

    setup(240, 9, 0)
    assert view()['offset'] > view()['width']
    page.get_by_title('Zoom in (+)').click()
    pump(200)
    centered = view()
    assert centered['time'] == 9
    assert abs(centered['offset'] - centered['width'] / 2) < 2

    page.get_by_title('Fit the whole timeline').click()
    pump(200)
    assert view()['left'] == 0
    page.keyboard.press('Home')
    stays_anchored(lambda: page.keyboard.press('='), True)
    assert view()['offset'] == 0
    print('playhead zoom checks passed')


def verify_slide_clipboard(page, ctl, pump, show, base, media):
    project = Project.from_dict(base.to_dict())
    project.media[media.key] = media
    project, _ = apply(project, [{'op': 'add_lane', 'index': 1}])
    lane = project.lanes[1]
    project, _ = apply(project, [
        {'op': 'add_clip', 'media': media.key, 'lane': lane.id, 'start': start, 'src_out': 2}
        for start in (0, 3, 9)
    ])
    slide = project.lane(lane.id).clips[1].id
    neighbors = [project.to_dict()['lanes'][i] for i in (0, 2)]
    show(project)
    row = page.locator(f'.lane[data-lane="{lane.id}"]')
    clip = page.locator(f'.clip[data-clip="{slide}"]')

    def drag(locator, distance):
        box = locator.bounding_box()
        x, y = box['x'] + box['width'] / 2, box['y'] + 25
        page.mouse.move(x, y)
        page.mouse.down()
        page.mouse.move(x + distance, y, steps=8)
        page.mouse.up()
        pump(300)

    def slides():
        return ctl.session.project.lane(lane.id).clips

    drag(clip, 135)
    assert ctl.session.project.find(slide)[1].start == 6
    drag(clip.locator('.edge.r'), -45)
    assert ctl.session.project.find(slide)[1].duration == 1

    bounds = row.bounding_box()
    ruler = page.locator('.tl-ruler').bounding_box()
    page.keyboard.press('Control+c')
    page.mouse.click(bounds['x'] + 11 * 45, ruler['y'] + 22)
    page.keyboard.press('Control+v')
    pump(250)
    pasted = next(c for c in slides() if c.start == 11)
    assert pasted.id != slide and pasted.duration == 1
    page.keyboard.press('Control+z')
    pump(200)
    assert not ctl.session.project.find(pasted.id)[1]
    page.keyboard.press('Control+y')
    pump(200)
    assert ctl.session.project.find(pasted.id)[1]
    assert not page.locator('.toast').count()

    page.mouse.click(bounds['x'] + 14 * 45, ruler['y'] + 22)
    page.keyboard.press('Control+v')
    pump(250)
    lowest = ctl.session.project.lanes[-1]
    assert any(c.start == 14 and c.media == media.key for c in lowest.clips)
    page.keyboard.press('Control+z')
    pump(200)
    assert not page.locator('.toast').count()

    page.evaluate("""() => {
        const input = document.createElement('input');
        input.id = 'clipboard-test-input';
        document.body.append(input);
        input.focus();
    }""")
    page.keyboard.type('Text editing')
    page.keyboard.press('Control+a')
    page.keyboard.press('Control+x')
    assert page.locator('#clipboard-test-input').input_value() == ''
    page.keyboard.press('Control+v')
    assert page.locator('#clipboard-test-input').input_value() == 'Text editing'
    page.locator('#clipboard-test-input').evaluate('(el) => el.remove()')

    clip.click(position={'x': 20, 'y': 25})
    page.keyboard.press('Control+x')
    pump(250)
    assert not ctl.session.project.find(slide)[1]
    page.mouse.click(bounds['x'] + 14 * 45, bounds['y'] + 25, button='right')
    page.get_by_role('menuitem', name='Paste here').click()
    pump(250)
    restored = next(c for c in slides() if c.start == 14)
    page.keyboard.press('c')
    page.mouse.click(bounds['x'] + 14 * 45 + 20, bounds['y'] + 25)
    pump(250)
    assert len(slides()) == 5
    page.keyboard.press('v')
    page.locator(f'.clip[data-clip="{restored.id}"]').click(position={'x': 10, 'y': 25})
    page.keyboard.press('Delete')
    pump(250)
    assert len(slides()) == 4
    current = ctl.session.project.to_dict()
    assert [current['lanes'][i] for i in (0, 2)] == neighbors


def verify_group_gestures(page, ctl, pump, show):
    """Use modifier clicks and selection boxes before dragging actual selected clips."""
    p = Project.from_dict({**ctl.session.project.to_dict(), 'lanes': []})
    p, _ = apply(p, [{'op': 'add_lane', 'index': i} for i in range(4)])
    source = 'camera_20261112_101500.mp4'
    p, _ = apply(p, [{'op': 'add_clip', 'media': source, 'lane': lane.id, 'start': t, 'src_out': 2}
                     for lane, t in zip(p.lanes, (1, 12, 5, 16))])
    a, c, b, d = [lane.clips[0].id for lane in p.lanes]

    def selected():
        return set(page.evaluate("async () => (await import('./js/store.js')).state.selection"))

    def click(cid, modifiers=None):
        page.locator(f'.clip[data-clip="{cid}"]').click(position={'x': 25, 'y': 25}, modifiers=modifiers or [])
        pump(100)

    def pick_pair():
        click(a)
        click(b, ['Control'])
        assert selected() == {a, b}

    def drag(cid, seconds=0, rows=0, cancel=False):
        box = page.locator(f'.clip[data-clip="{cid}"]').bounding_box()
        x, y = box['x'] + 25, box['y'] + 25
        page.mouse.move(x, y)
        page.mouse.down()
        page.mouse.move(x + seconds * 45, y + rows * 58, steps=8)
        pump(200)
        if cancel:
            page.keyboard.press('Escape')
        page.mouse.up()
        pump(250)

    # Modifier selection and plain clicking an existing selection.
    show(p)
    pick_pair()
    click(b, ['Control'])
    assert selected() == {a}
    click(b, ['Shift'])
    assert selected() == {a, b}
    before = ctl.session.project.to_dict()
    drag(a, seconds=2)
    assert selected() == {a, b}
    assert ctl.session.project.find(a)[1].start == 3
    assert ctl.session.project.find(b)[1].start == 7
    assert ctl.session.project.find(c)[1].start == 12
    assert len(ctl.session.history._undo) == 1
    page.keyboard.press('Control+z')
    pump(200)
    assert ctl.session.project.to_dict() == before
    page.keyboard.press('Control+y')
    pump(200)
    assert ctl.session.project.find(b)[1].start == 7
    click(a)
    assert selected() == {a}

    # Select intersecting clips with a box drawn in each direction.
    show(p)
    bounds = page.locator('.tl-lanes').bounding_box()
    left, right = bounds['x'] + 0.2 * 45, bounds['x'] + 7.2 * 45
    top, bottom = bounds['y'] + 1, bounds['y'] + 3 * 58 - 1
    for x0, y0, x1, y1 in [(left, top, right, bottom), (right, top, left, bottom),
                           (left, bottom, right, top), (right, bottom, left, top)]:
        page.mouse.move(x0, y0)
        page.mouse.down()
        page.mouse.move(x1, y1, steps=8)
        pump(100)
        assert page.locator('.selection-box:visible').count() == 1
        page.mouse.up()
        pump(100)
        assert selected() == {a, b}
    click(c)
    page.keyboard.down('Shift')
    page.mouse.move(left, top)
    page.mouse.down()
    page.mouse.move(right, bottom, steps=8)
    page.mouse.up()
    page.keyboard.up('Shift')
    pump(100)
    assert selected() == {a, b, c}
    # Escape restores the previous selection, including an in-progress selection box.
    page.mouse.move(left, top)
    page.mouse.down()
    page.mouse.move(left + 20, bottom, steps=4)
    page.keyboard.press('Escape')
    page.mouse.up()
    pump(100)
    assert selected() == {a, b, c}
    assert page.locator('.selection-box').count() == 0

    # Empty lane space accepts a vertical move with every timestamp unchanged.
    show(p)
    pick_pair()
    drag(a, rows=1)
    assert ctl.session.project.find(a)[0].id == p.lanes[1].id
    assert ctl.session.project.find(b)[0].id == p.lanes[3].id
    assert [ctl.session.project.find(cid)[1].start for cid in (a, b, c, d)] == [1, 5, 12, 16]

    # Adjacent prepared clips can move together onto an empty lane despite a rounded seam.
    adjacent = Project.from_dict(p.to_dict())
    source_lane, destination_lane = adjacent.lanes[:2]
    first = source_lane.clips[0]
    first.start, first.src_in, first.src_out = 0, 1.14, 4.006667
    second = copy.deepcopy(first)
    second.id, second.start = 'rounded-seam', 2.866666
    source_lane.clips.append(second)
    destination_lane.clips.clear()
    show(adjacent)
    click(a)
    click(second.id, ['Control'])
    drag(a, rows=1)
    assert ctl.session.project.lane(source_lane.id).clips == []
    assert ctl.session.project.lane(destination_lane.id).clips == [first, second]

    # Creating lanes beyond both edges keeps the selected group's lane spacing.
    for anchor, rows in [(b, -2), (a, 2)]:
        show(p)
        pick_pair()
        drag(anchor, rows=rows)
        current = ctl.session.project
        a_lane, ac = current.find(a)
        b_lane, bc = current.find(b)
        assert current.lanes.index(b_lane) - current.lanes.index(a_lane) == 2
        assert ac.start == 1 and bc.start == 5 and len(current.lanes) > 4
        page.keyboard.press('Control+z')
        pump(200)
        assert len(ctl.session.project.lanes) == 4

    # One collision rejects the entire move.
    occupied = Project.from_dict(p.to_dict())
    occupied.lanes[0].clips.append(copy.deepcopy(occupied.find(a)[1]))
    blocker = occupied.lanes[0].clips[-1]
    blocker.id, blocker.start = 'blocker', 3
    show(occupied)
    pick_pair()
    drag(a, seconds=2)
    assert ctl.session.project.to_dict() == occupied.to_dict()
    assert not ctl.session.history.can_undo
    page.locator('.toast').filter(has_text="enough space").locator('button').click()

    # A locked destination rejects the whole group and restores selection.
    locked = Project.from_dict(p.to_dict())
    locked.lanes[1].locked = True
    show(locked)
    pick_pair()
    snapshot = ctl.session.project.to_dict()
    box = page.locator(f'.clip[data-clip="{a}"]').bounding_box()
    page.mouse.move(box['x'] + 25, box['y'] + 25)
    page.mouse.down()
    page.mouse.move(box['x'] + 25, box['y'] + 25 + 58, steps=6)
    pump(200)
    assert page.locator('.tl-feedback:visible').count() == 1
    page.mouse.up()
    pump(200)
    assert ctl.session.project.to_dict() == snapshot and selected() == {a, b}
    assert not ctl.session.history.can_undo
    page.locator('.toast').filter(has_text='destination lane is locked').locator('button').click()

    # Snapping and time-zero limits apply to the whole selection.
    show(p)
    pick_pair()
    page.click("[title='Snap to edges and the playhead']")
    drag(a, seconds=4.9)
    assert ctl.session.project.find(a)[1].start == 6
    assert ctl.session.project.find(b)[1].start == 10
    show(p)
    pick_pair()
    drag(a, seconds=-2)
    assert ctl.session.project.find(a)[1].start == 0 and ctl.session.project.find(b)[1].start == 4

    # Auto-scroll continues while the pointer rests near a viewport edge; Escape cancels it.
    show(p)
    pick_pair()
    box = page.locator(f'.clip[data-clip="{a}"]').bounding_box()
    viewport = page.locator('.tl-scroll').bounding_box()
    page.mouse.move(box['x'] + 25, box['y'] + 25)
    page.mouse.down()
    page.mouse.move(viewport['x'] + viewport['width'] - 4, box['y'] + 25, steps=8)
    pump(400)
    assert page.locator('.tl-scroll').evaluate('(el) => el.scrollLeft') > 0
    page.keyboard.press('Escape')
    page.mouse.up()
    pump(150)
    assert ctl.session.project.to_dict() == p.to_dict() and selected() == {a, b}
    assert not ctl.session.history.can_undo
    show(p)
    pick_pair()
    print('multiple selection and group drag checks passed')


def verify_canvas_gestures(page, ctl, pump, shot):
    """Move and resize layers on the Program monitor with real pointer drags."""
    page.evaluate("""async () => {
        const { set, canvasSize, findClip } = await import('./js/store.js');
        set({ playhead: 1, selection: [], focus: null });
        window.__orBox = cid => {
            const ov = document.querySelector('.overlay').getBoundingClientRect();
            const [W, H] = canvasSize();
            const s = ov.width / W;
            const t = findClip(cid).clip.transform;
            return { x: ov.left + t.x * W * s, y: ov.top + t.y * H * s, w: t.w * W * s, h: t.h * H * s, s, W, H };
        };
    }""")
    pump(300)

    def clip(cid):
        for lane in ctl.session.project.lanes:
            for c in lane.clips:
                if c.id == cid:
                    return c
        raise KeyError(cid)

    face = next(c for lane in ctl.session.project.lanes for c in lane.clips
                if c.role == 'face' and c.video and c.start <= 1 < c.end)

    def box(cid):
        return page.evaluate("cid => window.__orBox(cid)", cid)

    def drag(x0, y0, x1, y1, escape=False):
        page.mouse.move(x0, y0)
        page.mouse.down()
        page.mouse.move(x1, y1, steps=12)
        if escape:
            page.keyboard.press('Escape')
        page.mouse.up()
        pump(500)

    # 1. One press on an unselected layer picks it and moves it down.
    b = box(face.id)
    t0 = clip(face.id).transform
    drag(b['x'] + b['w'] / 2, b['y'] + b['h'] / 2, b['x'] + b['w'] / 2 + 3, b['y'] + b['h'] / 2 + 120)
    t1 = clip(face.id).transform
    expect = 120 / b['s'] / b['H']
    assert abs((t1.y - t0.y) - expect) < 0.02, ('move down', t0.y, t1.y, expect)
    assert abs(t1.w - t0.w) < 1e-6 and abs(t1.h - t0.h) < 1e-6, 'a move must not resize'
    shot('07b-canvas-moved')

    # 2. A corner makes it bigger and keeps the picture's shape.
    b = box(face.id)
    ratio = t1.w / t1.h
    drag(b['x'] + b['w'], b['y'] + b['h'], b['x'] + b['w'] + 60, b['y'] + b['h'] + 60)
    t2 = clip(face.id).transform
    assert t2.w > t1.w + 0.02, ('corner grow', t1.w, t2.w)
    assert abs(t2.w / t2.h - ratio) < 0.01, ('aspect kept', ratio, t2.w / t2.h)
    assert abs(t2.x - t1.x) < 1e-6 and abs(t2.y - t1.y) < 1e-6, 'the opposite corner stays put'

    # 3. And smaller from the top-left corner.
    b = box(face.id)
    drag(b['x'], b['y'], b['x'] + 40, b['y'] + 40)
    t3 = clip(face.id).transform
    assert t3.w < t2.w - 0.02, ('corner shrink', t2.w, t3.w)
    assert abs((t3.x + t3.w) - (t2.x + t2.w)) < 1e-4, 'the right edge stays put'

    # 4. The top side stretches only the height, the bottom edge stays put.
    b = box(face.id)
    drag(b['x'] + b['w'] / 2, b['y'], b['x'] + b['w'] / 2, b['y'] - 50)
    t4 = clip(face.id).transform
    assert t4.h > t3.h + 0.01 and abs(t4.w - t3.w) < 1e-6, ('side stretch', t3, t4)
    assert abs((t4.y + t4.h) - (t3.y + t3.h)) < 1e-4, 'the bottom edge stays put'

    # 5. Escape puts it back, nothing is saved.
    b = box(face.id)
    drag(b['x'] + b['w'] / 2, b['y'] + b['h'] / 2, b['x'] + b['w'] / 2 - 80, b['y'] + b['h'] / 2 - 80, escape=True)
    assert clip(face.id).transform == t4, 'escape must cancel'

    # 6. The drag keeps following when the pointer leaves the canvas.
    b = box(face.id)
    ov = page.locator('.overlay').bounding_box()
    drag(b['x'] + b['w'] / 2, b['y'] + b['h'] / 2, b['x'] + b['w'] / 2, ov['y'] + ov['height'] + 40)
    t6 = clip(face.id).transform
    assert t6.y > t4.y + 0.05, ('off-canvas drag', t4.y, t6.y)
    assert page.locator('.sel-box').count() == 1 and page.locator('.minibar:not(.hidden)').count() == 1
    shot('07c-canvas-resized')
    for _ in range(5):
        page.keyboard.press('Control+z')
        pump(250)
    back = clip(face.id).transform
    assert abs(back.x - t0.x) < 1e-6 and abs(back.y - t0.y) < 1e-6 and abs(back.w - t0.w) < 1e-6, ('undo', t0, back)
    print('canvas move and resize checks passed')

    # Crop: double-click the layer, slide the picture, zoom with the wheel, the box never moves.
    b = box(face.id)
    cx, cy = b['x'] + b['w'] / 2, b['y'] + b['h'] / 2
    page.mouse.dblclick(cx, cy)
    pump(400)
    assert page.locator('.sel-box.crop').count() == 1 and page.locator('.crop-pic').count() == 1, 'crop mode'
    page.mouse.move(cx, cy)
    page.mouse.wheel(0, 400)                       # scroll down = zoom out
    pump(900)
    c1 = clip(face.id).transform
    assert c1.zoom < 0.9, ('wheel zoom out', c1.zoom)
    drag(cx, cy, cx + 40, cy - 60)                 # slide the picture up: show more of the bottom
    c2 = clip(face.id).transform
    assert (c2.x, c2.y, c2.w, c2.h) == (back.x, back.y, back.w, back.h), 'crop must not move the box'
    assert c2.pan_y != c1.pan_y or c2.pan_x != c1.pan_x, ('pan', c1, c2)
    shot('07d-crop-mode')
    page.locator('.cropbar [title="Zoom in"]').click()
    pump(500)
    assert clip(face.id).transform.zoom > c2.zoom
    page.keyboard.press('Enter')
    pump(400)
    assert page.locator('.sel-box.crop').count() == 0 and page.locator('.sel-box').count() == 1, 'Enter leaves crop mode'
    shot('07e-cropped')
    zoom_field = page.locator('.fx-row', has_text='Zoom').locator('input.scrub').first
    zoom_field.fill('100')
    zoom_field.press('Enter')
    pump(500)
    assert abs(clip(face.id).transform.zoom - 1) < 1e-6, 'zoom typed in Effect Controls'
    for _ in range(4):
        page.keyboard.press('Control+z')
        pump(250)
    t_undo = clip(face.id).transform
    assert (t_undo.zoom, t_undo.pan_x, t_undo.pan_y) == (1.0, 0.5, 0.5), ('crop undo', t_undo)
    print('canvas crop checks passed')


def verify_text_clips(page, ctl, pump, shot, out):
    """A text clip from the toolbar, typed in Effect Controls, moved on the canvas, drawn for export."""
    page.evaluate("""async () => { const { set } = await import('./js/store.js'); set({ playhead: 1, selection: [] }); }""")
    pump(300)
    before = {c.id for _, c in ctl.session.project.clips()}
    page.click("[title='Add text at the playhead (3 s)']")
    pump(600)
    clip = next(c for _, c in ctl.session.project.clips() if c.id not in before)
    assert clip.effect == 'text' and clip.media == '' and ctl.session.project.media.get('') is None
    assert not any(k == '' for k in ctl.session.media_payload()), 'a text clip adds nothing to the Project bin'
    page.evaluate("""async id => { const { set } = await import('./js/store.js'); set({ selection: [id], focus: id, sideTab: 'inspector' }); }""", clip.id)
    pump(400)
    words = 'لما بتفتح *Claude* ورح تبني'
    page.fill('.fx textarea.text-words', words)
    page.press('.fx textarea.text-words', 'Control+Enter')
    pump(500)
    clip = ctl.session.project.find(clip.id)[1]
    assert clip.text == words, clip.text
    html = page.locator(f'.layer.text[data-clip="{clip.id}"]').inner_html()
    assert 'Claude' in html and "font-family:'Inter'" in html and '#2F6BFF' in html, html[:300]
    page.locator('.fx-section', has_text='Pill').get_by_role('button', name='Blue').click()
    pump(400)
    assert ctl.session.project.find(clip.id)[1].style.get('background') == '#0051BD'
    page.locator('.fx-section', has_text='Pill').get_by_role('button', name='None').click()
    pump(400)
    b = page.evaluate("cid => window.__orBox(cid)", clip.id)
    y0 = ctl.session.project.find(clip.id)[1].transform.y
    page.mouse.move(b['x'] + b['w'] / 2, b['y'] + b['h'] / 2)
    page.mouse.down()
    page.mouse.move(b['x'] + b['w'] / 2, b['y'] + b['h'] / 2 - 90, steps=10)
    page.mouse.up()
    pump(500)
    assert ctl.session.project.find(clip.id)[1].transform.y < y0 - 0.05, 'text moves on the canvas'
    shot('07f-text-clip')
    # Draw it the way Export does and keep the image for a look.
    jobs = api_call(page, 'text_jobs')['jobs']
    assert len(jobs) == 1 and jobs[0]['text'] == words
    page.evaluate("""async job => {
        const { drawText } = await import('./js/text.js');
        const url = await drawText(job);
        return window.pywebview.api.text_put(job.key, url);
    }""", jobs[0])
    png = ctl.session.files.cache / 'text' / f"{jobs[0]['key']}.png"
    assert png.exists() and api_call(page, 'text_jobs')['jobs'] == []
    import shutil
    shutil.copy(png, out / '07g-text-drawn.png')
    print('text clip checks passed')


def verify_crop_edges_and_view_zoom(page, ctl, pump, shot):
    """A normal crop (handles cut the sides, the picture stays still) and the viewer zoom."""
    face = next(c for lane in ctl.session.project.lanes for c in lane.clips
                if c.role == 'face' and c.video and c.start <= 1 < c.end)
    page.evaluate("""async id => { const { set } = await import('./js/store.js');
        set({ playhead: 1, selection: [id], focus: id, sideTab: 'inspector' }); }""", face.id)
    pump(400)
    rect = lambda: page.evaluate("""async id => { const s = await import('./js/store.js');
        const c = s.findClip(id).clip, m = s.state.media[c.media], [W, H] = s.canvasSize();
        return s.pictureRect(c.transform, m.width, m.height, W, H); }""", face.id)
    before, t0 = rect(), ctl.session.project.find(face.id)[1].transform
    b = page.evaluate("cid => window.__orBox(cid)", face.id)
    page.mouse.dblclick(b['x'] + b['w'] / 2, b['y'] + b['h'] / 2)
    pump(400)
    assert page.locator('.sel-box.crop .hd.cr').count() == 8, 'crop handles'
    handle = page.locator('.sel-box.crop .hd.cr.w').bounding_box()
    hx, hy = handle['x'] + handle['width'] / 2, handle['y'] + handle['height'] / 2
    page.mouse.move(hx, hy); page.mouse.down(); page.mouse.move(hx + 30, hy, steps=8); page.mouse.up()
    pump(500)
    corner = page.locator('.sel-box.crop .hd.cr.se').bounding_box()
    cx, cy = corner['x'] + corner['width'] - 4, corner['y'] + corner['height'] - 4
    page.mouse.move(cx, cy); page.mouse.down(); page.mouse.move(cx - 20, cy - 25, steps=8); page.mouse.up()
    pump(500)
    t1 = ctl.session.project.find(face.id)[1].transform
    after = rect()
    assert t1.x > t0.x + 0.01 and t1.w < t0.w - 0.02 and t1.h < t0.h - 0.01, ('crop shrinks the box', t0, t1)
    assert all(abs(after[k] - before[k]) < 1.0 for k in 'xywh'), ('the picture must not move', before, after)
    shot('07h-crop-edges')
    page.keyboard.press('Enter')
    pump(400)
    left = page.locator('.fx-row', has_text='Left').locator('input.scrub').first
    left.fill('25'); left.press('Enter')
    pump(500)
    edges = page.evaluate("""async id => { const s = await import('./js/store.js');
        const c = s.findClip(id).clip, m = s.state.media[c.media], [W, H] = s.canvasSize();
        const e = s.cropEdges(c.transform, m.width, m.height, W, H); return [e.l, e.r, e.t, e.b]; }""", face.id)
    assert abs(edges[0] - 0.25) < 0.01, ('left crop typed', edges)
    assert all(abs(rect()[k] - before[k]) < 1.0 for k in 'xywh'), 'typing a crop keeps the picture still'
    for _ in range(3):
        page.keyboard.press('Control+z'); pump(250)
    t_back = ctl.session.project.find(face.id)[1].transform
    assert abs(t_back.w - t0.w) < 1e-6 and abs(t_back.x - t0.x) < 1e-6, ('undo crop', t0, t_back)

    # Viewer zoom: Shift + scroll at a point zooms there; the badge goes back to fit.
    body = page.locator('.mon-body').bounding_box()
    wrap0 = page.locator('.stage-wrap').bounding_box()
    px, py = wrap0['x'] + wrap0['width'] * 0.3, wrap0['y'] + wrap0['height'] * 0.6
    u = ((px - wrap0['x']) / wrap0['width'], (py - wrap0['y']) / wrap0['height'])
    page.mouse.move(px, py)
    page.keyboard.down('Shift')
    page.mouse.wheel(0, -500)
    page.keyboard.up('Shift')
    pump(400)
    wrap1 = page.locator('.stage-wrap').bounding_box()
    assert wrap1['width'] > wrap0['width'] * 1.5, ('zoomed in', wrap0, wrap1)
    u1 = ((px - wrap1['x']) / wrap1['width'], (py - wrap1['y']) / wrap1['height'])
    assert abs(u1[0] - u[0]) < 0.01 and abs(u1[1] - u[1]) < 0.01, ('the point under the mouse stays', u, u1)
    assert page.locator('.zoom-badge').inner_text().endswith('%')
    assert ctl.session.project.find(face.id)[1].transform == t_back, 'viewer zoom never changes the video'
    page.mouse.wheel(0, 120)                 # zoomed: plain scroll moves the view
    pump(300)
    assert page.locator('.stage-wrap').bounding_box()['y'] < wrap1['y'] - 50
    shot('07i-view-zoom')
    page.click('.zoom-badge')
    pump(300)
    wrap2 = page.locator('.stage-wrap').bounding_box()
    assert abs(wrap2['width'] - wrap0['width']) < 1 and page.locator('.zoom-badge').inner_text() == 'Fit'
    print('crop edge and viewer zoom checks passed')


def api_call(page, name, *args):
    return page.evaluate("([n, a]) => window.pywebview.api[n](...a)", [name, list(args)])


def main(out_dir: str, ai: bool = False) -> int:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix="or-harness-"))
    root = work / "Recordings"
    root.mkdir()
    cfg = Settings.load(work / "config.json")
    cfg.output_dir = str(root)
    cfg.save()
    ctl = Controller(cfg)
    api = Api(ctl, Assistant(ctl))
    window = FakeWindow()
    ctl.window = window
    ctl.events.attach(window)

    def rpc(name, args):
        result = getattr(api, name)(*json.loads(args))
        return json.dumps(result, default=str)

    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="msedge", headless=True)
        page = browser.new_page(viewport={"width": 1440, "height": 900}, device_scale_factor=1)
        logs = []
        page.on("console", lambda m: logs.append(f"{m.type}: {m.text}"))
        page.on("pageerror", lambda e: logs.append(f"PAGE ERROR: {e}"))
        page.expose_function("__rpc", rpc)
        page.add_init_script(SHIM)

        def pump(ms=300):
            for _ in range(max(1, ms // 100)):
                page.wait_for_timeout(100)
                for script in window.take():
                    page.evaluate(script)

        def shot(name):
            pump(400)
            page.screenshot(path=str(out / f"{name}.png"))
            print("shot", name)

        page.goto(ctl.server.url)
        pump(800)
        shot("01-start-empty")

        # a project with two takes
        page.click("text=New project")
        pump(300)
        page.fill(".modal input", "Brick Breaker lesson")
        shot("02-new-project")
        page.click(".modal >> text=Create project")
        pump(600)
        folder = Path(ctl.session.folder)
        make_take(folder, "20261112_101500", 12, -0.4)
        make_take(folder, "20261112_102200", 8, 0.2)
        page.click("[title='Look for new files in the folder']")
        pump(2500)
        shot("03-editor-bin")
        assert page.locator('.bin-item').count() == 4
        for rid in ('20261112_101500', '20261112_102200'):
            page.locator('.bin-item').filter(has_text=f'camera_{rid}.mp4').click(button='right')
            page.get_by_role('menuitem', name='Add face and screen').click()
            pump(800)
        pump(2500)
        shot("04-editor-two-takes")
        verify_timeline_gestures(page, ctl, pump, shot)

        # select the face clip, see Effect Controls and the handles
        page.click(".clip.k-face >> nth=0", position={"x": 30, "y": 30})
        pump(500)
        shot("05-face-selected")

        # split at 5s with the razor tool, then delete the right part with ripple
        page.keyboard.press("Home")
        page.keyboard.press("c")
        box = page.locator(".clip.k-face >> nth=0").bounding_box()
        page.mouse.click(box["x"] + box["width"] * 0.4, box["y"] + 20)
        pump(800)
        page.keyboard.press("v")
        shot("06-after-razor")

        # vertical canvas
        page.select_option(".aspect-pick", "9:16")
        pump(1200)
        page.click(".toast >> text=Use the default layout")
        pump(800)
        shot("07-vertical")
        verify_canvas_gestures(page, ctl, pump, shot)
        verify_text_clips(page, ctl, pump, shot, out)
        verify_crop_edges_and_view_zoom(page, ctl, pump, shot)

        # blur clip
        page.click("[title='Add blur at the playhead (3 s)']")
        pump(800)
        shot("08-blur")

        # AI tab: setup cards
        page.click(".tabs >> text=AI")
        pump(800)
        shot("09-ai-setup")
        if ai:
            page.click("text=Connect Claude")
            pump(40000)
            shot("10-ai-connected")
            if page.locator("text=Not now").count():
                page.click("text=Not now")
                pump(500)
            page.fill(".composer textarea", "Cut the silences")
            page.keyboard.press("Enter")
            for _ in range(120):
                pump(1000)
                if not page.locator(".thinking").count():
                    break
            shot("11-ai-answer")

        # export
        page.click(".topbar >> text=Export")
        pump(500)
        shot("12-export")
        page.click(".modal button.primary")
        for _ in range(120):
            pump(500)
            if page.locator(".modal >> text=Exported").count() or page.locator(".modal >> text=Export failed").count():
                break
        shot("13-exported")
        assert page.locator('.modal >> text=Exported').count(), 'UI export failed'
        page.keyboard.press("Escape")
        pump(300)

        page.click("[title='Settings']")
        pump(600)
        shot("14-settings")
        page.keyboard.press("Escape")

        page.click("[title='Back to projects']")
        pump(1500)
        shot("15-start-with-project")
        (out / "console.txt").write_text("\n".join(logs), encoding="utf-8")
        print("\n".join(l for l in logs if "error" in l.lower()) or "no page errors")
        assert not any('PAGE ERROR' in line for line in logs), '\n'.join(logs)
        browser.close()
    print("work folder:", work)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1], ai="--ai" in sys.argv))
