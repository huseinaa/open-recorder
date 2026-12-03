// The Project panel: one entry per original source file, with selection kept by source path.
import { addMedia, addRecording } from '../actions.js';
import { call, quiet } from '../bridge.js';
import { duration, h, iconButton, menu, modal, toast } from '../dom.js';
import { startBinDrag } from '../bindrag.js';
import { icon } from '../icons.js';
import { loadState, state, subscribe } from '../store.js';

export function mount(el) {
  const body = h('div', { class: 'panel-body project-bin' });
  el.replaceChildren(
    h('div', { class: 'panel-head' }, h('h3', {}, 'Project'),
      iconButton('plus', 'Import files', importFiles),
      iconButton('refresh', 'Look for new files in the folder', rescan),
      iconButton('folderOpen', 'Show the project folder', () => call('open_path', state.folder))),
    body);
  let files = [], rows = [], selected = new Set(), anchor = null;
  let stopDrag = null, stopMarquee = null;
  const paintSelection = () => {
    rows.forEach((row, i) => row.classList.toggle('selected', selected.has(sourcePath(files[i]))));
  };
  const selectOnly = key => {
    selected = new Set([key]);
    anchor = key;
    paintSelection();
  };
  const press = (e, m) => {
    if (e.button !== 0 || !e.isPrimary) return;
    const key = sourcePath(m);
    const toggle = e.ctrlKey || e.metaKey;
    if (e.shiftKey) {
      const current = files.indexOf(m);
      const previous = files.findIndex(file => sourcePath(file) === anchor);
      const from = previous < 0 ? current : previous;
      if (!toggle) selected.clear();
      files.slice(Math.min(from, current), Math.max(from, current) + 1)
        .forEach(file => selected.add(sourcePath(file)));
      if (previous < 0) anchor = key;
      paintSelection();
    } else if (toggle) {
      if (selected.has(key)) selected.delete(key);
      else selected.add(key);
      anchor = key;
      paintSelection();
    } else {
      if (!selected.has(key)) selectOnly(key);
      const media = files.filter(file => selected.has(sourcePath(file))).map(file => file.key);
      stopDrag = startBinDrag(e, { media }, media.length === 1 ? m.name : `${media.length} files`, () => selectOnly(key));
    }
  };
  const render = () => {
    files = projectFiles();
    const keys = new Set(files.map(sourcePath));
    selected = new Set([...selected].filter(key => keys.has(key)));
    if (!keys.has(anchor)) anchor = null;
    rows = files.map(m => fileItem(m, press));
    const wrap = h('div', { class: 'bin' }, ...rows);
    if (!files.length) wrap.append(h('div', { class: 'bin-empty', html:
      'Import video, image or sound files, or press <b>Record</b>.' }));
    body.replaceChildren(wrap);
    paintSelection();
  };
  body.addEventListener('pointerdown', e => {
    if (e.button !== 0 || !e.isPrimary || e.target.closest('.bin-item')) return;
    const initial = new Set(selected);
    const additive = e.shiftKey || e.ctrlKey || e.metaKey;
    stopMarquee = startMarquee(e, body, (rect, cancelled) => {
      if (cancelled) selected = initial;
      else {
        selected = new Set(additive ? initial : []);
        if (rect) rows.forEach((row, i) => {
          const r = row.getBoundingClientRect();
          if (r.left < rect.right && r.right > rect.left && r.top < rect.bottom && r.bottom > rect.top) {
            selected.add(sourcePath(files[i]));
          }
        });
      }
      paintSelection();
    }, cancelled => {
      if (!cancelled) anchor = files.map(sourcePath).find(key => selected.has(key)) ?? null;
    });
  });
  render();
  const off = subscribe(keys => {
    if (keys.has('media') || keys.has('transcripts') || keys.has('fresh') || keys.has('ai')) render();
  });
  return () => { stopDrag?.(); stopMarquee?.(); off(); };
}

function startMarquee(e, body, update, done) {
  const x = e.clientX, y = e.clientY;
  let box = null;
  const move = ev => {
    if (ev.pointerId !== e.pointerId) return;
    if (!box && Math.hypot(ev.clientX - x, ev.clientY - y) < 5) return;
    if (!box) {
      box = h('div', { class: 'bin-marquee' });
      document.body.append(box);
    }
    const bounds = body.getBoundingClientRect();
    const endX = Math.min(Math.max(ev.clientX, bounds.left), bounds.right);
    const endY = Math.min(Math.max(ev.clientY, bounds.top), bounds.bottom);
    const rect = { left: Math.min(x, endX), top: Math.min(y, endY),
      right: Math.max(x, endX), bottom: Math.max(y, endY) };
    Object.assign(box.style, { left: `${rect.left}px`, top: `${rect.top}px`,
      width: `${rect.right - rect.left}px`, height: `${rect.bottom - rect.top}px` });
    update(rect, false);
  };
  let finished = false;
  const finish = cancelled => {
    if (finished) return;
    finished = true;
    window.removeEventListener('pointermove', move);
    window.removeEventListener('pointerup', up);
    window.removeEventListener('pointercancel', pointerCancel);
    window.removeEventListener('keydown', escape, true);
    window.removeEventListener('blur', cancel);
    if (cancelled || !box) update(null, cancelled);
    box?.remove();
    done(cancelled);
  };
  const cancel = () => finish(true);
  const pointerCancel = ev => { if (ev.pointerId === e.pointerId) cancel(); };
  const up = ev => {
    if (ev.pointerId !== e.pointerId) return;
    move(ev);
    finish(false);
  };
  const escape = ev => {
    if (ev.key !== 'Escape') return;
    ev.stopPropagation();
    cancel();
  };
  window.addEventListener('pointermove', move);
  window.addEventListener('pointerup', up);
  window.addEventListener('pointercancel', pointerCancel);
  window.addEventListener('keydown', escape, true);
  window.addEventListener('blur', cancel);
  return cancel;
}

async function importFiles() {
  try {
    const res = await call('import_files');
    if (!res.cancelled) loadState(res.state);
  } catch (e) { /* toast shown */ }
}

async function rescan() {
  try {
    const res = await call('rescan');
    loadState(res.state);
    toast(res.new.length ? `Found ${res.new.length} new file(s)` : 'No new files in the folder');
  } catch (e) { /* toast shown */ }
}

function sourcePath(m) {
  return m.source_path || m.path.replaceAll('\\', '/').toLowerCase();
}

function projectFiles() {
  const sources = new Map();
  for (const m of Object.values(state.media)) {
    if (m.show_in_project === false) continue;
    const path = sourcePath(m);
    if (!sources.has(path)) sources.set(path, m);
  }
  return [...sources.values()].sort((a, b) => a.name.localeCompare(b.name));
}

function transcriptPill(key) {
  const t = state.transcripts[key];
  if (!t) return null;
  if (t.state === 'done') return h('span', { class: 'pill ok', title: 'Transcribed: the AI knows what was said' }, 'Transcribed');
  if (t.state === 'working') return h('span', { class: 'pill brand' }, `Transcribing ${Math.round((t.progress || 0) * 100)}%`);
  if (t.state === 'queued') return h('span', { class: 'pill' }, 'Waiting to transcribe');
  if (t.state === 'failed') return h('span', { class: 'pill error', title: t.message }, 'Transcript failed');
  return null;
}

function thumb(m, dur) {
  const el = h('div', { class: 'thumb', html: m?.poster ? '' : icon(m?.kind === 'audio' ? 'audio' : m?.kind === 'image' ? 'image' : 'video') });
  if (m?.poster) el.style.backgroundImage = `url("${m.poster}")`;
  if (dur) el.append(h('span', { class: 'dur tabular' }, duration(dur)));
  return el;
}

const outside = key => /^[A-Za-z]:[\\/]/.test(key) || key.startsWith('\\\\');

function clipsUsing(keys) {
  let n = 0;
  for (const lane of state.project.lanes) for (const c of lane.clips) if (keys.includes(c.media)) n++;
  return n;
}

// Files in the project folder go to the Recycle Bin; files linked from elsewhere only leave the project.
function confirmDelete(items, name) {
  const paths = new Set(items.map(sourcePath));
  items = Object.values(state.media).filter(m => paths.has(sourcePath(m)));
  const keys = items.map(m => m.key);
  const linked = items.every(m => outside(m.key));
  const used = clipsUsing(keys);
  const what = linked ? `"${name}" is linked from another folder. It leaves this project, and the file stays where it is.`
    : `The file goes to the Recycle Bin. You can restore it from there.`;
  const onTimeline = used ? ` It's on the timeline ${used === 1 ? 'in 1 clip' : `in ${used} clips`}, which ${used === 1 ? 'is' : 'are'} removed too.` : '';
  modal(close => {
    const remove = async e => {
      e.currentTarget.disabled = true;
      try {
        const res = await call('delete_media', keys);
        close();
        loadState(res.state);
        if (res.failed?.length) toast(`Could not delete ${res.failed.join(', ')}. It may be open somewhere.`, 'error');
        else toast(linked ? `Removed "${name}" from the project` : `"${name}" is in the Recycle Bin`, 'ok');
      } catch (err) { e.currentTarget.disabled = false; }
    };
    return [
      h('h2', {}, linked ? `Remove "${name}"?` : `Delete "${name}"?`),
      h('p', { class: 'sub' }, what + onTimeline),
      h('div', { class: 'actions' }, h('button', { class: 'btn primary', onclick: close }, 'Cancel'),
        h('button', { class: 'btn danger', onclick: remove }, linked ? 'Remove from project' : 'Delete file')),
    ];
  });
}

function fileItem(m, press) {
  const kindLabel = { video: 'Video', image: 'Image', audio: 'Sound' }[m.kind] || m.kind;
  const item = h('div', { class: `bin-item ${state.fresh === m.recording ? 'fresh' : ''}`, title: m.path },
    thumb(m, m.kind === 'image' ? 0 : m.duration),
    h('div', { class: 'info' }, h('b', {}, m.name), h('div', { class: 'row' }, h('span', { class: 'pill' }, kindLabel),
      m.voice ? transcriptPill(m.key) : null)));
  item.addEventListener('pointerdown', e => press(e, m));
  item.addEventListener('dblclick', () => addMedia(m.key));
  item.addEventListener('contextmenu', e => {
    e.preventDefault();
    menu(e.clientX, e.clientY, [
      { label: 'Add to the timeline', icon: 'plus', run: () => addMedia(m.key) },
      m.recording && { label: 'Add face and screen', icon: 'plus', run: () => addRecording(m.recording) },
      m.voice && { label: 'Transcribe', icon: 'sparkle', run: () => transcribe([m.key]) },
      { label: 'Show in folder', icon: 'folderOpen', run: () => call('reveal', m.path) },
      '-',
      { label: outside(m.key) ? 'Remove from project' : 'Delete', icon: 'trash', run: () => confirmDelete([m], m.name) },
    ].filter(Boolean));
  });
  return item;
}

async function transcribe(keys) {
  const engine = state.ai?.transcriber?.engine;
  if (!engine || engine === 'skip') return toast('Set up a transcription engine in the AI tab first.');
  await quiet('transcribe', keys);
}
