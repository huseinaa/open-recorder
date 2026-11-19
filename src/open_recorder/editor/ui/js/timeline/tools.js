// Timeline gestures preview the real edit engine and commit once on release.
import { copySelected, mediaOps, pasteClips, pause, recordingOps, seek, select } from '../actions.js';
import { edit, quiet } from '../bridge.js';
import { h, menu, toast } from '../dom.js';
import { activeLink, clipEnd, findClip, linkedIds, set, state, subscribe } from '../store.js';
import { onBinDrag } from '../bindrag.js';
import { LANE_H, laneTops, snap, tAt, xAt } from './geometry.js';

export function attach({ scroll, content, lanes, ruler, playheadHead }) {
  let cancelGesture = null;
  const point = e => {
    const r = content.getBoundingClientRect();
    return { x: e.clientX - r.left, y: e.clientY - r.top - ruler.offsetHeight };
  };
  const laneAt = y => laneTops().find(l => y >= l.top && y < l.top + l.h) || null;
  const marker = cls => { const el = h('div', { class: cls }); content.append(el); return el; };

  // ---------- scrubbing: the ruler and the playhead head ----------
  const scrub = e => {
    if (e.button !== 0 || state.editing) return;
    scroll.focus({ preventScroll: true });
    pause();
    const go = ev => seek(tAt(point(ev).x), true);
    go(e);
    const move = ev => go(ev);
    const target = e.currentTarget;
    target.setPointerCapture(e.pointerId);
    target.addEventListener('pointermove', move);
    target.addEventListener('pointerup', () => target.removeEventListener('pointermove', move), { once: true });
  };
  ruler.addEventListener('pointerdown', scrub);
  playheadHead.addEventListener('pointerdown', e => { e.stopPropagation(); scrub(e); });

  // ---------- the razor preview line ----------
  let razor = null;
  lanes.addEventListener('pointermove', e => {
    if (state.tool !== 'razor') { razor && razor.remove(); razor = null; return; }
    razor ||= marker('razor-line');
    const s = snap([tAt(point(e).x)], new Set());
    razor.style.left = `${xAt(s ? s.at : tAt(point(e).x))}px`;
  });
  lanes.addEventListener('pointerleave', () => { razor && razor.remove(); razor = null; });

  // ---------- selection and dragging ----------
  content.addEventListener('pointerdown', e => {
    if (e.button !== 0 || state.editing || ruler.contains(e.target) || playheadHead.contains(e.target)) return;
    scroll.focus({ preventScroll: true });
    const targetLane = laneAt(point(e).y);
    if (targetLane) set({ pasteLane: targetLane.lane.id });
    if (state.tool === 'hand') return pan(e);
    const clipEl = e.target.closest('.clip');
    if (!clipEl) {
      if (state.tool === 'select' || state.tool === 'ripple') marquee(e);
      else { pause(); seek(tAt(point(e).x), true); }
      return;
    }
    const id = clipEl.dataset.clip;
    const { lane, clip } = findClip(id);
    if (!clip) return;
    if (state.tool === 'razor') {
      const s = snap([tAt(point(e).x)], new Set());
      edit([{ op: 'split', t: s ? s.at : tAt(point(e).x), clips: [id], link: state.link }], 'Split');
      return;
    }
    pause();
    const before = { selection: [...state.selection], focus: state.focus };
    const ids = linkedIds(id);
    const toggle = e.ctrlKey || e.metaKey;
    const additive = toggle || e.shiftKey;
    const alreadySelected = state.selection.includes(id);
    if (toggle && alreadySelected) {
      const remaining = state.selection.filter(cid => !ids.includes(cid));
      set({ selection: remaining, focus: remaining[0] || null });
      return;
    }
    if (additive) select(ids, true, id);
    else if (!alreadySelected) select(ids, false, id);
    else set({ focus: id });
    if (lane.locked) return toast('This lane is locked.');
    const click = () => { if (!additive) select(ids, false, id); };
    const edge = e.target.dataset.edge;
    if (edge) trim(e, clip, edge, { before, click });
    else moveClips(e, lane, { before, click });
  });

  content.addEventListener('contextmenu', e => {
    if (state.editing || ruler.contains(e.target)) return;
    const p = point(e);
    const lane = laneAt(p.y)?.lane;
    if (!lane) return;
    e.preventDefault();
    scroll.focus({ preventScroll: true });
    const id = e.target.closest('.clip')?.dataset.clip;
    const items = [];
    if (id) {
      set({ pasteLane: lane.id });
      if (!state.selection.includes(id)) select(linkedIds(id), false, id);
      const clips = [...state.selection];
      const { clip } = findClip(id);
      if (!clip) return;
      const savedLink = !activeLink(clip) && clip.link &&
        state.project.lanes.some(row => row.clips.some(c => c.id !== id && c.link === clip.link && !activeLink(c)));
      items.push({ label: 'Copy', run: () => copySelected() }, { label: 'Cut', run: () => copySelected(true) });
      if (clips.length > 1) {
        items.push({ label: 'Link clips', icon: 'link', run: () => edit([{ op: 'link', clips }], 'Link clips') });
      }
      if (activeLink(clip)) {
        items.push({ label: 'Unlink clips', icon: 'unlink', run: () => edit([{ op: 'unlink', clips }], 'Unlink clips') });
      } else if (savedLink) {
        items.push({ label: 'Restore saved link', icon: 'link', run: () => edit([{ op: 'restore_link', clip: id }], 'Restore link') });
      }
    }
    if (state.clipboard) items.push({ label: 'Paste here', run: () => pasteClips(tAt(p.x), lane.id) });
    if (items.length) menu(e.clientX, e.clientY, items);
  });

  // Pointer capture lives on the persistent content element, which survives preview renders.
  // Scroll at the viewport edges even when the pointer itself has stopped moving.
  function trackPointer(e, onMove, onFinish, auto = true) {
    e.preventDefault();
    const base = state.project;
    const x0 = e.clientX, y0 = e.clientY;
    let pointer = e, active = true, moved = false, frame = 0;
    set({ editing: true, timelineError: null });
    content.setPointerCapture(e.pointerId);
    const move = ev => {
      if (ev.pointerId !== e.pointerId || !active) return;
      pointer = ev;
      if (!moved && Math.hypot(ev.clientX - x0, ev.clientY - y0) < 3) return;
      moved = true;
      onMove(ev);
    };
    const speed = (value, low, high) => {
      if (value < low + 32) return -Math.min(12, (low + 32 - value) / 3);
      if (value > high - 32) return Math.min(12, (value - high + 32) / 3);
      return 0;
    };
    const autoScroll = () => {
      if (!active) return;
      if (moved && auto) {
        const r = scroll.getBoundingClientRect();
        const left = scroll.scrollLeft, top = scroll.scrollTop;
        scroll.scrollLeft += speed(pointer.clientX, r.left, r.right);
        scroll.scrollTop += speed(pointer.clientY, r.top + ruler.offsetHeight, r.bottom);
        if (scroll.scrollLeft !== left || scroll.scrollTop !== top) onMove(pointer);
      }
      frame = requestAnimationFrame(autoScroll);
    };
    const finish = async commit => {
      if (!active) return;
      active = false;
      cancelAnimationFrame(frame);
      window.removeEventListener('pointermove', move);
      window.removeEventListener('pointerup', up);
      window.removeEventListener('pointercancel', cancel);
      window.removeEventListener('blur', cancel);
      window.removeEventListener('keydown', escape, true);
      content.removeEventListener('lostpointercapture', cancel);
      off();
      cancelGesture = null;
      if (content.hasPointerCapture(e.pointerId)) content.releasePointerCapture(e.pointerId);
      try {
        await onFinish(commit && state.project === base, moved);
      } finally {
        set({ timelinePreview: null, timelineError: null, editing: false });
      }
    };
    const up = ev => {
      if (ev.pointerId !== e.pointerId) return;
      move(ev);
      finish(true);
    };
    const cancel = () => finish(false);
    const escape = ev => {
      if (ev.key !== 'Escape') return;
      ev.preventDefault();
      ev.stopImmediatePropagation();
      cancel();
    };
    const off = subscribe(keys => {
      if (keys.has('project') && state.project !== base) cancel();
    });
    cancelGesture = cancel;
    window.addEventListener('pointermove', move);
    window.addEventListener('pointerup', up);
    window.addEventListener('pointercancel', cancel);
    window.addEventListener('blur', cancel);
    window.addEventListener('keydown', escape, true);
    content.addEventListener('lostpointercapture', cancel);
    frame = requestAnimationFrame(autoScroll);
  }

  function pan(e) {
    const x0 = e.clientX, y0 = e.clientY, l0 = scroll.scrollLeft, t0 = scroll.scrollTop;
    trackPointer(e, ev => {
      scroll.scrollLeft = l0 - (ev.clientX - x0);
      scroll.scrollTop = t0 - (ev.clientY - y0);
    }, () => {}, false);
  }

  // One preview request runs at a time. Only the latest position is displayed.
  function gesture(e, operation, label, { before, click, showBlocked = () => {} }) {
    const base = state.project;
    let active = true, latest = null, version = 0, busy = false;
    const preview = async () => {
      if (!active || busy || !latest) return;
      busy = true;
      const requested = version;
      const res = await quiet('preview', [latest]);
      busy = false;
      if (!active || state.project !== base) return;
      if (requested === version) {
        set({ timelinePreview: res?.ok ? res.project : null, timelineError: res?.ok ? null : res?.error });
        showBlocked(res?.ok ? null : latest);
      } else preview();
    };
    trackPointer(e, ev => {
      latest = operation(ev);
      version++;
      preview();
    }, async (commit, moved) => {
      active = false;
      showBlocked(null);
      if (!commit) { restoreSelection(before); return; }
      if (!moved) { click(); return; }
      if (latest) {
        const result = await edit([latest], label, true);
        if (result === null) restoreSelection(before);
      }
    });
  }

  function restoreSelection(before) {
    const ids = before.selection.filter(id => findClip(id).clip);
    set({ selection: ids, focus: ids.includes(before.focus) ? before.focus : ids[0] || null });
  }

  function marquee(e) {
    pause();
    const before = { selection: [...state.selection], focus: state.focus };
    const start = point(e);
    const additive = e.ctrlKey || e.metaKey || e.shiftKey;
    const box = marker('selection-box');
    box.hidden = true;
    trackPointer(e, ev => {
      const p = point(ev);
      const left = Math.min(start.x, p.x), right = Math.max(start.x, p.x);
      const top = Math.min(start.y, p.y), bottom = Math.max(start.y, p.y);
      box.hidden = false;
      Object.assign(box.style, { left: `${left}px`, top: `${top + ruler.offsetHeight}px`,
        width: `${right - left}px`, height: `${bottom - top}px` });
      const hits = new Set(additive ? before.selection : []);
      for (const row of laneTops()) {
        if (row.top + row.h - 3 < top || row.top + 3 > bottom) continue;
        for (const c of row.lane.clips) {
          if (xAt(c.start) > right || xAt(clipEnd(c)) < left) continue;
          for (const id of linkedIds(c.id)) hits.add(id);
        }
      }
      select([...hits]);
    }, (commit, moved) => {
      box.remove();
      if (!commit) restoreSelection(before);
      else if (!moved) {
        seek(tAt(start.x), true);
        if (!additive) select([]);
      }
    });
  }

  function moveClips(e, lane, options) {
    const ids = [...new Set(state.selection.flatMap(id => linkedIds(id)))];
    const movable = ids.map(id => findClip(id)).filter(item => item.clip && !item.lane.locked);
    if (!movable.length) return;
    set({ selection: ids });
    const clips = movable.map(item => item.clip);
    const exclude = new Set(ids);
    const x0 = point(e).x;
    const sourceIndex = state.project.lanes.findIndex(ln => ln.id === lane.id);
    const outlines = [];
    const showBlocked = op => {
      for (const el of outlines.splice(0)) el.remove();
      if (!op) return;
      for (const item of movable) {
        const index = state.project.lanes.indexOf(item.lane) + op.lane_offset;
        if (index < 0) continue;
        const el = marker('blocked-clip');
        outlines.push(el);
        Object.assign(el.style, {
          left: `${xAt(item.clip.start + op.delta)}px`,
          top: `${ruler.offsetHeight + index * LANE_H + 3}px`,
          width: `${Math.max(3, (item.clip.src_out - item.clip.src_in) * state.pps)}px`,
          height: `${LANE_H - 6}px`,
        });
      }
    };
    gesture(e, ev => {
      const p = point(ev);
      const minStart = Math.min(...clips.map(c => c.start));
      let delta = Math.max((p.x - x0) / state.pps, -minStart);
      const s = snap(clips.flatMap(c => [c.start + delta, clipEnd(c) + delta]), exclude);
      if (s) delta = Math.max(delta + s.delta, -minStart);
      return { op: 'move_clips', clips: ids, delta,
        lane_offset: Math.floor(p.y / LANE_H) - sourceIndex, link: state.link, gap_only: true };
    }, 'Move selected clips', { ...options, showBlocked });
  }

  function trim(e, clip, edge, options) {
    const x0 = point(e).x;
    const exclude = new Set(state.link ? linkedIds(clip.id) : [clip.id]);
    const startT = edge === 'l' ? clip.start : clipEnd(clip);
    const ripple = state.tool === 'ripple';
    gesture(e, ev => {
      let edgeT = startT + (point(ev).x - x0) / state.pps;
      const s = snap([edgeT], exclude);
      if (s) edgeT = s.at;
      return { op: 'trim', clip: clip.id, [edge === 'l' ? 'start' : 'end']: edgeT,
        link: state.link, ripple };
    }, ripple ? 'Ripple trim' : 'Trim', options);
  }

  // ---------- drops from the Project panel (anywhere on the timeline, see bindrag.js) ----------
  const inside = (x, y) => {
    const r = scroll.getBoundingClientRect();
    return x >= r.left && x <= r.right && y >= r.top && y <= r.bottom;
  };
  let dropCandidate = null, checkingDrop = false, newDropLane = null;
  const checkDrop = async () => {
    if (checkingDrop || !dropCandidate) return;
    const candidate = dropCandidate;
    checkingDrop = true;
    const res = await quiet('preview', candidate.ops);
    checkingDrop = false;
    if (dropCandidate === candidate) {
      set({ timelineError: res?.ok ? null : res?.error });
    } else {
      checkDrop();
    }
  };
  const offBinDrag = onBinDrag(({ phase, payload, x, y }) => {
    lanes.querySelectorAll('.lane').forEach(r => r.classList.remove('drop-target'));
    if (state.editing) return;
    const over = inside(x, y) && y >= ruler.getBoundingClientRect().bottom;
    scroll.classList.toggle('drop-zone', phase === 'move' && over);
    if (phase !== 'move' || !over) {
      if (dropCandidate) set({ timelineError: null });
      dropCandidate = null;
    }
    if (!over) {
      newDropLane = null;
      return;
    }
    const p = point({ clientX: x, clientY: y });
    const ops = dropOps(payload, p);
    if (phase === 'move') {
      const l = laneAt(p.y);
      if (l) lanes.querySelector(`.lane[data-lane="${l.lane.id}"]`)?.classList.add('drop-target');
      const key = JSON.stringify(ops);
      if (key !== dropCandidate?.key) {
        dropCandidate = { key, ops };
        checkDrop();
      }
    } else if (phase === 'drop') {
      newDropLane = null;
      edit(ops, payload.recording ? 'Add take' : 'Add media');
    }
  });

  // files dropped from Explorer land here too when they fall on the timeline
  const onFiles = ev => {
    const { keys, x, y } = ev.detail;
    const r = lanes.getBoundingClientRect();
    if (x < r.left || x > r.right || y < r.top || y > r.bottom) return;
    const p = point({ clientX: x, clientY: y });
    if (!state.editing && y >= ruler.getBoundingClientRect().bottom) {
      const ops = dropOps({ media: keys }, p);
      newDropLane = null;
      edit(ops, 'Add media');
    }
  };
  window.addEventListener('or-files-added', onFiles);

  function dropOps(item, p) {
    let t = Math.max(0, tAt(p.x));
    const s = snap([t], new Set());
    if (s) t = s.at;
    const over = laneAt(p.y);
    if (item.recording) return recordingOps(item.recording, t);
    if (over) return mediaOps(item.media, over.lane.id, t);
    newDropLane ||= `lane_${crypto.randomUUID()}`;
    return [{ op: 'add_lane', index: state.project.lanes.length, lane_id: newDropLane },
      ...mediaOps(item.media, newDropLane, t)];
  }

  return () => {
    cancelGesture?.();
    dropCandidate = null;
    window.removeEventListener('or-files-added', onFiles);
    offBinDrag();
  };
}

