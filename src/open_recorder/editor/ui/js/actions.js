// Commands shared by buttons, shortcuts, the inspector and the timeline.
import { call, edit } from './bridge.js';
import { clamp, toast } from './dom.js';
import { focusClip, linkedIds, loadState, projectDuration, set, state } from './store.js';

export const ctx = { player: null };   // the monitor's player, set when the editor opens

export function seek(t, beyondEnd = false) {
  t = beyondEnd ? Math.max(0, t) : clamp(t, 0, projectDuration());
  set({ playhead: t });
  ctx.player && ctx.player.seek(t);
}

export function togglePlay() { ctx.player && ctx.player.toggle(); }
export function pause() { ctx.player && ctx.player.pause(); }

export function step(frames) {
  const fps = state.project?.sequence?.fps || 30;
  pause();
  seek(Math.round(state.playhead * fps + frames) / fps);
}

let commands = Promise.resolve();
function timelineCommand(name, args, after = () => {}) {
  const folder = state.folder;
  commands = commands.then(async () => {
    if (state.screen !== 'editor' || state.folder !== folder || state.editing) return;
    try {
      const res = await call(name, ...args);
      if (state.screen !== 'editor' || state.folder !== folder) return;
      if (res.state) loadState(res.state);
      if (res.clipboard !== undefined) set({ clipboard: res.clipboard });
      after(res);
    } catch (e) { /* toast shown */ }
  });
  return commands;
}

export function undo() { return timelineCommand('undo', []); }
export function redo() { return timelineCommand('redo', []); }

export function copySelected(cut = false) {
  const ids = [...new Set(state.selection.flatMap(linkedIds))];
  if (ids.length) return timelineCommand('copy_clips', [ids, cut]);
}

export function pasteClips(start = state.playhead, lane = state.pasteLane) {
  return timelineCommand('paste_clips', [start, lane], res => {
    if (res.clips.length) select(res.clips);
  });
}

export function select(ids, add = false, focus = null) {
  set({ selection: add ? [...new Set([...state.selection, ...ids])] : ids, focus: focus ?? ids[0] ?? null });
}

export async function splitAtPlayhead() {
  const clips = state.selection.length ? state.selection : null;
  await edit([{ op: 'split', t: state.playhead, clips, link: state.link }], 'Split');
}

export async function deleteSelected(ripple = false) {
  if (!state.selection.length) return;
  const op = ripple ? 'ripple_delete' : 'delete';
  const notes = await edit([{ op, clips: state.selection, link: state.link }], ripple ? 'Ripple delete' : 'Delete');
  if (notes && ripple && notes[0] && notes[0].includes('gap stays')) toast('Deleted. The gap stays because other lanes have clips there.');
  set({ selection: [] });
}

export function recordingOps(id, start) {
  return [{ op: 'add_recording', recording: id, start, gap_only: true }];
}

export function mediaOps(key, lane, start) {
  let at = start;
  return (Array.isArray(key) ? key : [key]).map(media => {
    const op = { op: 'add_clip', media, lane, start: at, gap_only: true };
    if (at !== null) at += state.media[media]?.kind === 'image' ? 5 : state.media[media]?.duration || 0;
    return op;
  });
}

export function addRecording(id) {
  return edit(recordingOps(id, null), 'Add take');
}

export function addMedia(key) {
  return edit(mediaOps(key, null, null), 'Add clip');
}

export async function record() {
  try {
    const res = await call('record');
    if (res.started) set({ recording: true });
    else toast(res.message || 'The recorder is already open');
  } catch (e) { /* toast shown */ }
}

export function selectedClip() {
  return focusClip();
}

export function zoom(factor, anchorTime = null) {
  set({ pps: clamp(state.pps * factor, 4, 480), zoomAnchor: anchorTime });
}
