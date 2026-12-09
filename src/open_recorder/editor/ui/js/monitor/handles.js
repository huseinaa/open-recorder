// Moving, resizing and cropping a layer right on the canvas.
// Box mode: a box with corner and side handles around the selected clip, edges that snap to the
// canvas edges and centre, and a small bar for mask, fit and crop. Press on any layer to pick it and
// drag it in one go; drag a corner to scale it (Shift: free), a side to stretch it, hold Alt to move
// without snapping. Escape while dragging puts it back.
// Crop mode (the crop button, or double-click the layer): drag the crop handles on the edges and
// corners to cut the picture's sides off (the picture stays still, a normal crop), drag inside to
// slide the picture in its frame, scroll or use the slider to zoom it. Enter, Escape or a
// double-click leaves crop mode.
import { edit } from '../bridge.js';
import { h, iconButton } from '../dom.js';
import { canvasSize, focusClip, keepPicture, linkedIds, picture, pictureRect, set, state } from '../store.js';

const SNAP_PX = 8;
const MIN = 0.03;
const HANDLES = ['nw', 'n', 'ne', 'e', 'se', 's', 'sw', 'w'];
const ZOOM_MIN = 0.2, ZOOM_MAX = 20;
const CROP_MIN_PX = 16;   // the smallest a cropped box gets, in canvas pixels

export class Handles {
  constructor(overlay, player, getScale) {
    this.overlay = overlay;
    this.player = player;
    this.getScale = getScale;
    this.box = null;
    this.bar = null;
    this.ghost = null;        // crop mode: the outline of the whole picture
    this.gesture = null;      // the drag in progress: the box stays the same element until it ends
    this.crop = null;         // the clip id in crop mode
    this.wheelTimer = 0;
    this.pendingCrop = null;  // a wheel zoom not saved yet
    overlay.addEventListener('pointerdown', e => this.pick(e));
    overlay.addEventListener('wheel', e => this.wheel(e), { passive: false });
    this.lastDown = null;     // the last press, to tell a double-click (the box is rebuilt between clicks)
    this.onKey = e => {
      if (!this.crop || this.gesture) return;
      if (e.target.matches?.('input:not([type=range]), textarea, select')) return;
      if (e.key === 'Escape' || e.key === 'Enter') { e.preventDefault(); e.stopPropagation(); this.exitCrop(); }
    };
    window.addEventListener('keydown', this.onKey, true);
  }

  target() {
    if (!state.project) return null;
    const { lane, clip } = focusClip();
    if (!clip || !clip.video && clip.effect !== 'blur' || lane.hidden || lane.locked) return null;
    const t = state.playhead;
    const end = clip.start + clip.src_out - clip.src_in;
    if (t < clip.start - 1e-4 || t >= end) return null;
    return { lane, clip };
  }

  dims(clip) {
    const m = state.media[clip.media] || {};
    return m.width && m.height ? [m.width, m.height] : null;
  }

  current(clip) {
    return this.pendingCrop?.id === clip.id ? this.pendingCrop.t : this.player.previews.get(clip.id) || clip.transform;
  }

  render() {
    // Mid-drag the box is only moved. Rebuilding it would detach the element the drag runs on.
    if (this.gesture) return this.place(this.gesture.current);
    this.overlay.querySelectorAll('.sel-box, .minibar, .crop-pic').forEach(n => n.remove());
    this.box = this.bar = this.ghost = null;
    const found = this.target();
    if (this.crop && found?.clip.id !== this.crop) this.exitCrop(false);
    if (!found) return;
    const { clip } = found;
    const t = this.current(clip);
    const cropping = this.crop === clip.id;
    const box = h('div', { class: `sel-box ${t.mask === 'circle' ? 'round' : ''} ${cropping ? 'crop' : ''}` },
      ...HANDLES.map(c => h('div', { class: `hd ${c} ${cropping ? 'cr' : ''}`, dataset: { corner: c },
        title: cropping ? 'Drag to crop this side' : '' })));
    box.addEventListener('pointerdown', e => {
      if (e.button !== 0) return;
      const now = this.target();
      if (!now) return;
      if (this.double(e) && !e.target.dataset.corner) return this.toggleCrop(e, now.clip);
      const corner = e.target.dataset.corner || null;
      if (this.crop) corner ? this.startCropEdge(e, now.clip, corner) : this.startPan(e, now.clip);
      else this.start(e, now.clip, corner);
    });
    this.box = box;
    if (cropping) {
      this.ghost = h('div', { class: 'crop-pic' });
      this.overlay.append(this.ghost);
    }
    this.overlay.append(box);
    if (!clip.effect) {
      this.bar = cropping ? this.cropbar(clip, t) : this.minibar(clip, t);
      this.overlay.append(this.bar);
    }
    this.place(t);
  }

  // Put the box, the picture outline and the bar on transform t, in screen pixels.
  place(t) {
    if (!this.box) return;
    const [W, H] = canvasSize();
    const s = this.getScale();
    Object.assign(this.box.style, { left: `${t.x * W * s}px`, top: `${t.y * H * s}px`,
      width: `${t.w * W * s}px`, height: `${t.h * H * s}px` });
    if (this.ghost) {
      const clip = this.target()?.clip;
      const d = clip && this.dims(clip);
      if (d) {
        const p = picture(t, d[0], d[1], t.w * W, t.h * H);
        Object.assign(this.ghost.style, { left: `${(t.x * W + p.x) * s}px`, top: `${(t.y * H + p.y) * s}px`,
          width: `${p.w * s}px`, height: `${p.h * s}px` });
      }
    }
    if (!this.bar) return;
    this.bar.classList.toggle('hidden', Boolean(this.gesture) && !this.crop);
    const zoomOut = this.bar.querySelector('.zoom-val');
    if (zoomOut) zoomOut.textContent = `${Math.round((t.zoom ?? 1) * 100)}%`;
    const slider = this.bar.querySelector('input[type=range]');
    if (slider && document.activeElement !== slider) slider.value = String(toSlider(t.zoom ?? 1));
    const top = t.y * H * s - 40;
    const below = (t.y + t.h) * H * s + 8;
    const maxLeft = this.overlay.clientWidth - this.bar.offsetWidth - 4;
    Object.assign(this.bar.style, { left: `${Math.max(4, Math.min(t.x * W * s, maxLeft))}px`,
      top: `${top > 4 ? top : Math.min(below, this.overlay.clientHeight - 36)}px` });
  }

  minibar(clip, t) {
    const id = clip.id;
    const mask = m => () => edit([{ op: 'set_mask', clips: [id], mask: m }], 'Mask');
    return h('div', { class: 'minibar' },
      iconButton('noMask', 'No mask', mask('none'), { class: t.mask === 'none' ? 'on' : '' }),
      iconButton('circle', 'Circle mask', mask('circle'), { class: t.mask === 'circle' ? 'on' : '' }),
      iconButton('square', 'Square mask', mask('square'), { class: t.mask === 'square' ? 'on' : '' }),
      h('span', { class: 'sep' }),
      iconButton('fit', 'Fit: show the whole picture', () => edit([{ op: 'set_transform', clips: [id], fit: 'contain' }], 'Fit'),
        { class: t.fit === 'contain' ? 'on' : '' }),
      iconButton('fill', 'Fill: cover the box, crop the edges', () => edit([{ op: 'set_transform', clips: [id], fit: 'cover' }], 'Fill'),
        { class: t.fit === 'cover' ? 'on' : '' }),
      this.dims(clip) && iconButton('crop', 'Crop: zoom and slide the picture inside the box (or double-click the layer)',
        () => this.enterCrop(id)),
      h('span', { class: 'sep' }),
      iconButton('reset', 'Back to the default place', () => edit([{ op: 'reset_layout', clips: [id] }], 'Reset layout')));
  }

  cropbar(clip, t) {
    const id = clip.id;
    const slider = h('input', { type: 'range', min: '0', max: '1000', step: '1', value: String(toSlider(t.zoom ?? 1)),
      title: 'Zoom the picture inside the box' });
    slider.addEventListener('input', () => this.previewCrop(clip, { zoom: fromSlider(+slider.value) }));
    slider.addEventListener('change', () => this.commitCrop());
    slider.addEventListener('pointerdown', e => e.stopPropagation());
    const step = f => () => { this.previewCrop(clip, { zoom: (this.current(clip).zoom ?? 1) * f }); this.commitCrop(); };
    return h('div', { class: 'minibar cropbar' },
      iconButton('zoomOut', 'Zoom out: show more', step(1 / 1.1)),
      slider,
      iconButton('zoomIn', 'Zoom in', step(1.1)),
      h('span', { class: 'zoom-val tabular' }, `${Math.round((t.zoom ?? 1) * 100)}%`),
      h('span', { class: 'sep' }),
      iconButton('reset', 'Reset the crop', () => edit([{ op: 'set_transform', clips: [id], zoom: 1, pan_x: 0.5, pan_y: 0.5 }], 'Reset crop')),
      iconButton('check', 'Done (Enter)', () => this.exitCrop(), { class: 'on' }));
  }

  enterCrop(id) {
    this.crop = id;
    this.player.cropEdit = id;
    this.player.preview(id, this.player.previews.get(id) || null);
    this.render();
  }

  exitCrop(redraw = true) {
    if (!this.crop) return;
    this.commitCrop();
    const id = this.crop;
    this.crop = null;
    this.player.cropEdit = null;
    this.player.preview(id, this.player.previews.get(id) || null);
    if (redraw) this.render();
  }

  // A zoom or pan shown now and saved by commitCrop(): one undo step per wheel burst or slider drag.
  previewCrop(clip, patch) {
    const t = { ...this.current(clip), ...patch };
    t.zoom = clamp(t.zoom ?? 1, ZOOM_MIN, ZOOM_MAX);
    this.pendingCrop = { id: clip.id, t };
    this.player.preview(clip.id, t);
    this.place(t);
  }

  commitCrop() {
    clearTimeout(this.wheelTimer);
    const p = this.pendingCrop;
    this.pendingCrop = null;
    if (!p) return;
    edit([{ op: 'set_transform', clips: [p.id], zoom: p.t.zoom, pan_x: p.t.pan_x ?? 0.5, pan_y: p.t.pan_y ?? 0.5 }], 'Crop')
      .then(() => { if (!this.pendingCrop) this.player.preview(p.id, null); this.render(); });
  }

  wheel(e) {
    if (!this.crop || e.shiftKey || e.ctrlKey) return;      // Shift + scroll zooms the view instead
    const found = this.target();
    if (!found || found.clip.id !== this.crop) return;
    e.preventDefault();
    const f = Math.exp(-e.deltaY * 0.0015);
    this.previewCrop(found.clip, { zoom: (this.current(found.clip).zoom ?? 1) * f });
    clearTimeout(this.wheelTimer);
    this.wheelTimer = setTimeout(() => this.commitCrop(), 350);
  }

  // A second press within 400 ms and a few pixels of the first.
  double(e) {
    const prev = this.lastDown;
    const now = { t: performance.now(), x: e.clientX, y: e.clientY };
    this.lastDown = now;
    const yes = prev && now.t - prev.t < 400 && Math.hypot(now.x - prev.x, now.y - prev.y) < 6;
    if (yes) this.lastDown = null;
    return yes;
  }

  toggleCrop(e, clip) {
    e.preventDefault();
    e.stopPropagation();
    if (clip?.effect === 'text') return editText();
    if (this.crop) this.exitCrop();
    else if (this.dims(clip)) this.enterCrop(clip.id);
  }

  // The top layer under the pointer.
  hit(e) {
    const [W, H] = canvasSize();
    const s = this.getScale();
    const r = this.overlay.getBoundingClientRect();
    const x = (e.clientX - r.left) / s / W, y = (e.clientY - r.top) / s / H;
    const t = state.playhead;
    for (const lane of state.project?.lanes || []) {     // top lane first
      if (lane.hidden) continue;
      for (const c of lane.clips) {
        if (!c.video && c.effect !== 'blur') continue;
        const end = c.start + c.src_out - c.src_in;
        const b = c.transform;
        if (t >= c.start && t < end && x >= b.x && x <= b.x + b.w && y >= b.y && y <= b.y + b.h) return { lane, clip: c };
      }
    }
    return null;
  }

  // A press on the canvas outside the box: in crop mode it slides the picture; otherwise it picks
  // the top layer under the pointer and starts moving it.
  pick(e) {
    if (e.target !== this.overlay || e.button !== 0) return;
    const twice = this.double(e);
    if (this.crop) {
      if (twice) return this.toggleCrop(e, null);
      const found = this.target();
      if (found?.clip.id === this.crop) return this.startPan(e, found.clip);
    }
    const hit = this.hit(e);
    if (!hit) return set({ selection: [] });
    if (twice && !hit.lane.locked) {
      set({ selection: state.link ? linkedIds(hit.clip.id) : [hit.clip.id], focus: hit.clip.id });
      return this.toggleCrop(e, hit.clip);
    }
    set({ selection: state.link ? linkedIds(hit.clip.id) : [hit.clip.id], focus: hit.clip.id });
    this.render();                       // set() writes state now and notifies next frame
    if (this.target()?.clip.id === hit.clip.id) this.start(e, hit.clip, null);
  }

  // Shared drag plumbing: follow the pointer on the window, finish on release, Escape cancels.
  track(e, onMove, onEnd) {
    e.preventDefault();
    e.stopPropagation();
    if (this.gesture) return null;
    const g = this.gesture = { current: null, pointer: e.pointerId };
    document.body.classList.add('canvas-dragging');
    const move = ev => { if (ev.pointerId === g.pointer) { g.moved = true; onMove(ev); } };
    const finish = async commit => {
      window.removeEventListener('pointermove', move);
      window.removeEventListener('pointerup', onUp);
      window.removeEventListener('pointercancel', onCancel);
      window.removeEventListener('keydown', onKey, true);
      document.body.classList.remove('canvas-dragging');
      const moved = g.moved;
      await onEnd(commit);
      this.gesture = null;
      if (moved || !commit) this.render(); else this.place(g.current);
    };
    const onUp = ev => { if (ev.pointerId === g.pointer) finish(true); };
    const onCancel = ev => { if (ev.pointerId === g.pointer) finish(false); };
    const onKey = ev => { if (ev.key === 'Escape') { ev.preventDefault(); ev.stopPropagation(); finish(false); } };
    // On the window, not the box: the drag keeps going when the pointer leaves the canvas.
    window.addEventListener('pointermove', move);
    window.addEventListener('pointerup', onUp);
    window.addEventListener('pointercancel', onCancel);
    window.addEventListener('keydown', onKey, true);
    return g;
  }

  start(e, clip, corner) {
    const [W, H] = canvasSize();
    const s = this.getScale();
    const from = { ...clip.transform };
    const x0 = e.clientX, y0 = e.clientY;
    const aspect = (from.w * W) / (from.h * H);
    const g = this.track(e, ev => {
      const dx = (ev.clientX - x0) / s / W, dy = (ev.clientY - y0) / s / H;
      const t = { ...from };
      if (!corner) {
        t.x = from.x + dx; t.y = from.y + dy;
        if (!ev.altKey) snapMove(t, s, W, H);
      } else {
        resize(t, from, corner, dx, dy, Boolean(clip.effect) || ev.shiftKey, aspect, W, H);
      }
      g.current = t;
      this.player.preview(clip.id, t);
      this.place(t);
    }, async commit => {
      const t = g.current || from;
      const changed = ['x', 'y', 'w', 'h'].some(k => Math.abs(t[k] - from[k]) > 1e-4);
      if (commit && changed) {
        await edit([{ op: 'set_transform', clips: [clip.id], x: t.x, y: t.y, w: t.w, h: t.h }],
          corner ? 'Resize layer' : 'Move layer');
      }
      this.player.preview(clip.id, null);
    });
    if (!g) return;
    g.current = from;
    this.place(from);
  }

  // Crop mode, a normal crop: move one edge (or two, from a corner) of the box over the picture. The
  // picture keeps its place and size; the box never reaches past the picture's own edges.
  startCropEdge(e, clip, corner) {
    const d = this.dims(clip);
    if (!d) return;
    this.commitCrop();
    const [W, H] = canvasSize();
    const s = this.getScale();
    const from = { ...this.current(clip) };
    const P = pictureRect(from, d[0], d[1], W, H);
    const b0 = { l: from.x * W, t: from.y * H, r: (from.x + from.w) * W, b: (from.y + from.h) * H };
    // the picture's edges, or the box's own when it already reaches past them (no jump on the first move)
    const lim = { l: Math.min(P.x, b0.l), t: Math.min(P.y, b0.t), r: Math.max(P.x + P.w, b0.r), b: Math.max(P.y + P.h, b0.b) };
    const x0 = e.clientX, y0 = e.clientY;
    const g = this.track(e, ev => {
      const dx = (ev.clientX - x0) / s, dy = (ev.clientY - y0) / s;
      let { l, t, r, b } = b0;
      if (corner.includes('w')) l = clamp(b0.l + dx, lim.l, b0.r - CROP_MIN_PX);
      if (corner.includes('e')) r = clamp(b0.r + dx, b0.l + CROP_MIN_PX, lim.r);
      if (corner.includes('n')) t = clamp(b0.t + dy, lim.t, b0.b - CROP_MIN_PX);
      if (corner.includes('s')) b = clamp(b0.b + dy, b0.t + CROP_MIN_PX, lim.b);
      const next = keepPicture(from, d[0], d[1], W, H, { x: l, y: t, w: r - l, h: b - t }, P);
      next.zoom = clamp(next.zoom, ZOOM_MIN, ZOOM_MAX);
      g.current = next;
      this.player.preview(clip.id, next);
      this.place(next);
    }, async commit => {
      const t = g.current || from;
      const changed = ['x', 'y', 'w', 'h'].some(k => Math.abs(t[k] - from[k]) > 1e-5);
      if (commit && changed) {
        await edit([{ op: 'set_transform', clips: [clip.id], x: t.x, y: t.y, w: t.w, h: t.h,
          zoom: t.zoom, pan_x: t.pan_x, pan_y: t.pan_y }], 'Crop');
      }
      this.player.preview(clip.id, null);
    });
    if (g) g.current = from;
  }

  // Crop mode: slide the picture inside the box. The box does not move.
  startPan(e, clip) {
    const d = this.dims(clip);
    if (!d) return;
    this.commitCrop();
    const [W, H] = canvasSize();
    const s = this.getScale();
    const from = { ...this.current(clip) };
    const bw = from.w * W, bh = from.h * H;
    const p0 = picture(from, d[0], d[1], bw, bh);
    const x0 = e.clientX, y0 = e.clientY;
    const g = this.track(e, ev => {
      const dx = (ev.clientX - x0) / s, dy = (ev.clientY - y0) / s;
      const t = { ...from };
      if (Math.abs(bw - p0.w) > 0.5) t.pan_x = clamp((p0.x + dx) / (bw - p0.w), 0, 1);
      if (Math.abs(bh - p0.h) > 0.5) t.pan_y = clamp((p0.y + dy) / (bh - p0.h), 0, 1);
      g.current = t;
      this.player.preview(clip.id, t);
      this.place(t);
    }, async commit => {
      const t = g.current || from;
      const changed = ['pan_x', 'pan_y'].some(k => Math.abs((t[k] ?? 0.5) - (from[k] ?? 0.5)) > 1e-4);
      if (commit && changed) {
        await edit([{ op: 'set_transform', clips: [clip.id], pan_x: t.pan_x ?? 0.5, pan_y: t.pan_y ?? 0.5 }], 'Crop');
      }
      this.player.preview(clip.id, null);
    });
    if (g) g.current = from;
  }
}

// Double-click a text clip: type its words in Effect Controls.
function editText() {
  set({ sideTab: 'inspector' });
  setTimeout(() => {
    const box = document.querySelector('.fx textarea.text-words');
    if (box) { box.focus(); box.select(); }
  }, 60);
}

const clamp = (v, lo, hi) => Math.min(hi, Math.max(lo, v));
// The zoom slider is logarithmic: the middle is 100%, and zooming out feels as fine as zooming in.
const toSlider = z => Math.round(1000 * Math.log(z / ZOOM_MIN) / Math.log(ZOOM_MAX / ZOOM_MIN));
const fromSlider = v => ZOOM_MIN * Math.pow(ZOOM_MAX / ZOOM_MIN, v / 1000);

// Resize from a corner (keeps the picture's shape unless free) or a side (stretches one way).
function resize(t, from, corner, dx, dy, free, aspect, W, H) {
  const left = corner.includes('w'), right = corner.includes('e');
  const up = corner.includes('n'), down = corner.includes('s');
  let w = from.w, hh = from.h;
  if (left) w = from.w - dx;
  if (right) w = from.w + dx;
  if (up) hh = from.h - dy;
  if (down) hh = from.h + dy;
  w = Math.max(MIN, w); hh = Math.max(MIN, hh);
  if (corner.length === 2 && !free) {
    // Follow whichever way the pointer moved more.
    const hFromW = (w * W) / aspect / H;
    if (Math.abs(hFromW - from.h) >= Math.abs(hh - from.h)) hh = hFromW; else w = (hh * H * aspect) / W;
    w = Math.max(MIN, w); hh = Math.max(MIN, hh);
  }
  t.w = w; t.h = hh;
  t.x = left ? from.x + from.w - w : from.x;
  t.y = up ? from.y + from.h - hh : from.y;
}

// Snap a moved box's edges and centre to the canvas edges and centre.
function snapMove(t, s, W, H) {
  const tolX = SNAP_PX / s / W, tolY = SNAP_PX / s / H;
  const xs = [[t.x, 0], [t.x + t.w, 1], [t.x + t.w / 2, 0.5]];
  for (const [edge, line] of xs) if (Math.abs(edge - line) < tolX) { t.x += line - edge; break; }
  const ys = [[t.y, 0], [t.y + t.h, 1], [t.y + t.h / 2, 0.5]];
  for (const [edge, line] of ys) if (Math.abs(edge - line) < tolY) { t.y += line - edge; break; }
}
