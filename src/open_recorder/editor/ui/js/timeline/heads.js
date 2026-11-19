// Every lane has the same visibility, sound, lock and ordering controls.
import { edit } from '../bridge.js';
import { h, iconButton, menu } from '../dom.js';
import { set, state } from '../store.js';
import { laneHeight } from './geometry.js';

export function renderHeads(container) {
  container.replaceChildren();
  const project = state.timelinePreview || state.project;
  project.lanes.forEach((lane, index) => {
    const change = (key, value, label) => edit([{ op: 'set_lane', lane: lane.id, [key]: value }], label);
    const showMenu = (x, y) => menu(x, y, [
      index > 0 && { label: 'Move up', run: () => edit([{ op: 'reorder_lane', lane: lane.id, index: index - 1 }], 'Move lane') },
      index < project.lanes.length - 1 && { label: 'Move down', run: () => edit([{ op: 'reorder_lane', lane: lane.id, index: index + 1 }], 'Move lane') },
      { label: 'Delete lane', icon: 'trash', run: () => edit([{ op: 'remove_lane', lane: lane.id }], 'Delete lane') },
    ].filter(Boolean));
    const row = h('div', { class: 'lane-head', dataset: { lane: lane.id }, 'aria-label': `Lane ${index + 1}`,
      style: { height: `${laneHeight(lane)}px` } },
      h('span', { class: 'name' }),
      iconButton(lane.hidden ? 'eyeOff' : 'eye', lane.hidden ? 'Show this lane' : 'Hide this lane',
        () => change('hidden', !lane.hidden, lane.hidden ? 'Show lane' : 'Hide lane'), { class: lane.hidden ? 'on' : '' }),
      iconButton(lane.muted ? 'mute' : 'speaker', lane.muted ? 'Unmute this lane' : 'Mute this lane',
        () => change('muted', !lane.muted, lane.muted ? 'Unmute lane' : 'Mute lane'), { class: lane.muted ? 'on' : '' }),
      iconButton(lane.locked ? 'lock' : 'unlock', lane.locked ? 'Unlock this lane' : 'Lock this lane',
        () => change('locked', !lane.locked, lane.locked ? 'Unlock lane' : 'Lock lane'), { class: lane.locked ? 'on' : '' }),
      iconButton('more', 'Lane options', e => {
        const r = e.currentTarget.getBoundingClientRect();
        showMenu(r.left, r.bottom);
      }));
    row.addEventListener('contextmenu', e => { e.preventDefault(); showMenu(e.clientX, e.clientY); });
    row.addEventListener('pointerdown', e => {
      if (e.button === 0 && !state.editing) set({ pasteLane: lane.id });
    });
    container.append(row);
  });
}
