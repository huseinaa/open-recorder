// The page's state. Python owns the project; the page holds the latest copy plus view state
// (selection, playhead, zoom, tool). Panels subscribe and re-render on the keys they care about.
export const state = {
  screen: 'boot',          // boot, start, editor
  boot: null,              // what boot() returned: root, projects, version
  project: null, media: {}, folder: '', name: '', exports: '', undo: null, redo: null,
  timelinePreview: null, timelineError: null, editing: false,
  selection: [],           // clip ids
  focus: null,             // the clip clicked last: Effect Controls and the canvas handles show it
  clipboard: false,
  playhead: 0, playing: false,
  pps: 60, tool: 'select', snap: true, link: true,
  sideTab: 'inspector',
  ai: null, chat: [], aiBusy: false,
  transcripts: {},         // media key -> {state, progress, message}
  waves: {},               // media key -> peaks
  recording: false,
  safe: false,
  fresh: null,             // a take id to highlight in the media bin
};

const listeners = new Set();
let pending = new Set();
let frame = 0;

export function set(patch) {
  Object.assign(state, patch);
  for (const k of Object.keys(patch)) pending.add(k);
  if (!frame) frame = requestAnimationFrame(flush);
}

function flush() {
  frame = 0;
  const keys = pending;
  pending = new Set();
  for (const fn of listeners) {
    try { fn(keys); } catch (e) { console.error(e); }
  }
}

export function subscribe(fn) {
  listeners.add(fn);
  return () => listeners.delete(fn);
}

export function loadState(s) {
  if (!s) return;
  const sameProject = JSON.stringify(s.project) === JSON.stringify(state.project);
  const project = sameProject ? state.project : s.project;
  const ids = new Set();
  for (const lane of s.project.lanes) for (const c of lane.clips) ids.add(c.id);
  const transcripts = { ...state.transcripts };
  for (const [k, m] of Object.entries(s.media)) if (m.transcript && !transcripts[k]) transcripts[k] = m.transcript;
  set({ timelinePreview: sameProject && state.editing ? state.timelinePreview : null,
    project, media: s.media, folder: s.folder, name: s.name, exports: s.exports, undo: s.undo,
    redo: s.redo, clipboard: Boolean(s.clipboard),
    selection: state.selection.filter(id => ids.has(id)), transcripts });
}

// ---------- lookups ----------
export function clipEnd(c) { return c.start + (c.src_out - c.src_in); }

export function projectDuration(p = state.project) {
  if (!p) return 0;
  let end = 0;
  for (const lane of p.lanes) for (const c of lane.clips) end = Math.max(end, clipEnd(c));
  return end;
}

export function findClip(id, p = state.project) {
  if (!p) return {};
  for (const lane of p.lanes) for (const clip of lane.clips) if (clip.id === id) return { lane, clip };
  return {};
}

export function activeLink(clip, project = state.project) {
  return clip.explicit_link || project?.version < 2 ? clip.link : '';
}

export function linkedIds(id) {
  const { clip } = findClip(id);
  if (!clip) return [];
  const link = activeLink(clip);
  if (!link || !state.link) return [id];
  const out = [];
  for (const lane of state.project.lanes) for (const c of lane.clips) if (activeLink(c) === link) out.push(c.id);
  return out;
}

// The clip to show in Effect Controls: the focused one, when everything selected is it or linked to it.
export function focusClip() {
  const sel = state.selection;
  if (!sel.length) return {};
  const found = findClip(sel.includes(state.focus) ? state.focus : sel[0]);
  if (!found.clip) return {};
  const group = new Set([found.clip.id]);
  const link = activeLink(found.clip);
  if (link) for (const lane of state.project.lanes) for (const c of lane.clips) if (activeLink(c) === link) group.add(c.id);
  return sel.every(id => group.has(id)) ? found : {};
}

// Where the picture sits inside its box, crop included: {x, y, w, h} in box pixels. The same sums
// as core/layout.py picture(), so the preview matches the export.
export function picture(t, mw, mh, bw, bh) {
  const base = t.fit === 'cover' ? Math.max(bw / mw, bh / mh) : Math.min(bw / mw, bh / mh);
  const zoom = t.zoom ?? 1;
  const w = mw * base * zoom, h = mh * base * zoom;
  return { x: (bw - w) * (t.pan_x ?? 0.5), y: (bh - h) * (t.pan_y ?? 0.5), w, h };
}

// The picture's rectangle on the canvas, in canvas pixels (the box plus where the crop puts it).
export function pictureRect(t, mw, mh, W, H) {
  const p = picture(t, mw, mh, t.w * W, t.h * H);
  return { x: t.x * W + p.x, y: t.y * H + p.y, w: p.w, h: p.h };
}

// A normal crop: a new box (canvas pixels) with the picture left exactly where it is (rect P). The
// zoom and pan are worked out so the picture does not move or scale.
export function keepPicture(t, mw, mh, W, H, box, P) {
  const base = t.fit === 'cover' ? Math.max(box.w / mw, box.h / mh) : Math.min(box.w / mw, box.h / mh);
  const pan = (pos, size, at, len) => Math.abs(size - len) > 0.5 ? Math.min(1, Math.max(0, (at - pos) / (size - len))) : 0.5;
  return { ...t, x: box.x / W, y: box.y / H, w: box.w / W, h: box.h / H, zoom: P.w / (mw * base),
    pan_x: pan(box.x, box.w, P.x, P.w), pan_y: pan(box.y, box.h, P.y, P.h) };
}

// How much of each side of the picture the box cuts off, as fractions of the picture.
export function cropEdges(t, mw, mh, W, H) {
  const P = pictureRect(t, mw, mh, W, H);
  return { P, l: (t.x * W - P.x) / P.w, r: (P.x + P.w - (t.x + t.w) * W) / P.w,
    t: (t.y * H - P.y) / P.h, b: (P.y + P.h - (t.y + t.h) * H) / P.h };
}

export function isCropped(t) {
  return Math.abs((t.zoom ?? 1) - 1) > 1e-6 || Math.abs((t.pan_x ?? 0.5) - 0.5) > 1e-6 || Math.abs((t.pan_y ?? 0.5) - 0.5) > 1e-6;
}

export function canvasSize(p = state.project) {
  return { '16:9': [1920, 1080], '9:16': [1080, 1920], '1:1': [1080, 1080], '4:5': [1080, 1350] }[p?.sequence?.aspect] || [1920, 1080];
}

export function clipKind(lane, clip) {
  if (clip.effect === 'blur') return 'blur';
  if (clip.effect === 'text') return 'text';
  if (!clip.video) return 'audio';
  const m = state.media[clip.media];
  if (m?.role === 'camera' || clip.role === 'face') return 'face';
  if (m?.role === 'screen' || clip.role === 'screen') return 'screen';
  return m?.kind === 'image' ? 'image' : 'video';
}
