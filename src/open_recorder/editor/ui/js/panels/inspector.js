// Effect Controls: the selected clip's position, size, mask, opacity, volume and blur, as values
// you can drag (scrub) or type. With nothing selected it shows the canvas settings.
import { deleteSelected, selectedClip, splitAtPlayhead } from '../actions.js';
import { edit } from '../bridge.js';
import { duration, h, iconButton } from '../dom.js';
import { icon } from '../icons.js';
import { activeLink, canvasSize, clipEnd, cropEdges, isCropped, keepPicture, state, subscribe } from '../store.js';
import { fullStyle } from '../text.js';

export function mount(el) {
  const render = () => el.replaceChildren(build());
  render();
  return subscribe(keys => {
    if (keys.has('selection') || keys.has('project') || keys.has('focus')) {
      if (el.contains(document.activeElement) && document.activeElement.matches('.scrub, textarea')) return;
      render();
    }
  });
}

function build() {
  if (!state.project) return h('div');
  const { clip } = selectedClip();
  if (state.selection.length > 1 && !clip) return multi();
  if (!clip) return canvasSettings();
  const m = state.media[clip.media];
  const wrap = h('div', { class: 'fx' });
  const name = clip.effect === 'blur' ? 'Blur' : clip.effect === 'text' ? 'Text' : (m?.name || clip.media);
  wrap.append(h('div', { class: 'fx-title' }, h('b', {}, name),
    h('span', { class: 'tabular' }, `${duration(clip.start)} to ${duration(clipEnd(clip))} (${(clip.src_out - clip.src_in).toFixed(2)} s)`)));
  const id = clip.id;
  const t = clip.transform;
  const [W, H] = canvasSize();
  const set = (props, label) => edit([{ op: 'set_transform', clips: [id], ...props }], label);

  if (clip.video || clip.effect === 'blur') {
    wrap.append(section(clip.effect === 'blur' ? 'Box' : 'Motion',
      row('Position', pair(
        scrub(Math.round(t.x * W), v => set({ x: v / W }, 'Move layer'), { step: 1, suffix: '' }),
        scrub(Math.round(t.y * H), v => set({ y: v / H }, 'Move layer'), { step: 1 }))),
      row('Size', pair(
        scrub(Math.round(t.w * W), v => set(clip.effect ? { w: v / W } : { w: v / W, h: (v / W) * (t.h / t.w) }, 'Resize layer'), { step: 2, min: 8 }),
        scrub(Math.round(t.h * H), v => set(clip.effect ? { h: v / H } : { h: v / H, w: (v / H) * (t.w / t.h) }, 'Resize layer'), { step: 2, min: 8 }))),
      !clip.effect && row('Fit', seg([['contain', 'Fit'], ['cover', 'Fill']], t.fit, v => set({ fit: v }, v === 'cover' ? 'Fill' : 'Fit')), null),
      clip.effect !== 'blur' && row('Opacity', scrub(Math.round((t.opacity ?? 1) * 100), v => set({ opacity: v / 100 }, 'Opacity'),
        { min: 0, max: 100, suffix: '%' }), () => set({ opacity: 1 }, 'Opacity')),
    ));
  }
  if (clip.effect === 'text') wrap.append(textSection(clip));
  if (clip.video && !clip.effect) {
    wrap.append(section('Shape',
      row('Mask', seg([['none', 'None'], ['circle', 'Circle'], ['square', 'Square']], t.mask,
        v => edit([{ op: 'set_mask', clips: [id], mask: v }], 'Mask')), null),
      t.mask === 'square' && row('Corners', scrub(Math.round((t.radius ?? 0.18) * 200), v =>
        edit([{ op: 'set_mask', clips: [id], mask: 'square', radius: v / 200 }], 'Corners'), { min: 0, max: 100, suffix: '%' })),
      h('div', { class: 'fx-actions' },
        h('button', { class: 'btn', onclick: () => edit([{ op: 'reset_layout', clips: [id] }], 'Reset layout'),
          html: `${icon('reset')}<span>Default place</span>` }))));
    // The crop. Left/Right/Top/Bottom cut that much of each side of the picture off (the picture
    // stays where it is, the box shrinks over it); Zoom and Picture slide and scale it in its box.
    const resetCrop = isCropped(t) ? () => set({ zoom: 1, pan_x: 0.5, pan_y: 0.5 }, 'Reset crop') : null;
    let edgeRows = [];
    if (m?.width && m?.height) {
      const e = cropEdges(t, m.width, m.height, W, H);
      const cut = (side, v) => {
        const next = { l: e.l, r: e.r, t: e.t, b: e.b, [side]: v / 100 };
        if (next.l + next.r > 0.98 || next.t + next.b > 0.98) return;
        const box = { x: e.P.x + next.l * e.P.w, y: e.P.y + next.t * e.P.h,
          w: e.P.w * (1 - next.l - next.r), h: e.P.h * (1 - next.t - next.b) };
        const n = keepPicture(t, m.width, m.height, W, H, box, e.P);
        set({ x: n.x, y: n.y, w: n.w, h: n.h, zoom: n.zoom, pan_x: n.pan_x, pan_y: n.pan_y }, 'Crop');
      };
      const pct = v => Math.round(v * 100);
      const field = side => scrub(pct(e[side]), v => cut(side, v), { min: -100, max: 95, suffix: '%' });
      edgeRows = [row('Left · Right', pair(field('l'), field('r'))), row('Top · Bottom', pair(field('t'), field('b')))];
    }
    wrap.append(section('Crop',
      ...edgeRows,
      row('Zoom', scrub(Math.round((t.zoom ?? 1) * 100), v => set({ zoom: v / 100 }, 'Crop'),
        { min: 20, max: 2000, suffix: '%' }), resetCrop),
      row('Picture', pair(
        scrub(Math.round((t.pan_x ?? 0.5) * 100), v => set({ pan_x: v / 100 }, 'Crop'), { min: 0, max: 100, suffix: '%' }),
        scrub(Math.round((t.pan_y ?? 0.5) * 100), v => set({ pan_y: v / 100 }, 'Crop'), { min: 0, max: 100, suffix: '%' }))),
      h('div', { class: 'fx-hint' }, 'Left, Right, Top, Bottom cut that much off each side. Or double-click the ' +
        'layer on the canvas: drag the white handles to crop, drag inside to slide the picture, scroll to zoom it.')));
  }
  if (clip.effect === 'blur') {
    wrap.append(section('Blur', row('Strength', scrub(Math.round(clip.strength), v =>
      edit([{ op: 'set_blur', clips: [id], strength: v }], 'Blur strength'), { min: 1, max: 100 }))));
  }
  if (clip.audio || (m && m.has_audio && clip.effect !== 'blur')) {
    wrap.append(section('Audio',
      row('Volume', scrub(Math.round((clip.volume ?? 1) * 100), v => edit([{ op: 'set_volume', clips: [id], volume: v / 100 }], 'Volume'),
        { min: 0, max: 200, suffix: '%' }), () => edit([{ op: 'set_volume', clips: [id], volume: 1 }], 'Volume')),
      clip.video && clip.audio && h('div', { class: 'fx-actions' },
        h('button', { class: 'btn', onclick: () => edit([{ op: 'detach_audio', clip: id }], 'Detach audio'),
          html: `${icon('detach')}<span>Put the sound on its own lane</span>` }))));
  }
  wrap.append(h('div', { class: 'fx-actions' },
    h('button', { class: 'btn', onclick: splitAtPlayhead, html: `${icon('split')}<span>Split</span>` }),
    activeLink(clip) ? h('button', { class: 'btn', onclick: () => edit([{ op: 'unlink', clips: [id] }], 'Unlink'), html: `${icon('unlink')}<span>Unlink</span>` }) : null,
    h('button', { class: 'btn danger', onclick: () => deleteSelected(false), html: `${icon('trash')}<span>Delete</span>` })));
  return wrap;
}

// A text clip's words and look. *word* colours a word with the accent.
function textSection(clip) {
  const id = clip.id;
  const st = fullStyle(clip.style);
  const [W, H] = canvasSize();
  const base = Math.min(W, H);
  const style = (patch, label = 'Text style') => edit([{ op: 'set_text', clips: [id], style: patch }], label);
  const words = h('textarea', { class: 'input text-words', rows: 3, spellcheck: 'false', dir: 'auto' });
  words.value = clip.text;
  const save = () => { if (words.value !== clip.text) edit([{ op: 'set_text', clips: [id], text: words.value }], 'Edit text'); };
  words.addEventListener('blur', save);
  words.addEventListener('keydown', e => {
    if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) { e.preventDefault(); words.blur(); }
    else if (e.key === 'Escape') { words.value = clip.text; words.blur(); }
    e.stopPropagation();
  });
  const colour = (key, label) => {
    const input = h('input', { type: 'color', class: 'color-pick', value: (st[key] || '#000000').slice(0, 7), title: label });
    input.addEventListener('change', () => style({ [key]: input.value }));
    return input;
  };
  const BG = [['', 'None'], ['#ffffff', 'White'], ['#0051BD', 'Blue'], ['#000000', 'Black']];
  return section('Text',
    words,
    h('div', { class: 'fx-hint' }, '*word* colours a word with the accent. Ctrl+Enter to finish.'),
    row('Font', seg([['Tajawal', 'Tajawal'], ['Inter', 'Inter']], st.font, v => style({ font: v })), null),
    row('Size', scrub(Math.round(st.size * base), v => style({ size: v / base }), { min: 6, max: 400, suffix: ' px' }), null),
    row('Weight', seg([['500', 'Medium'], ['700', 'Bold']], String(st.weight), v => style({ weight: +v })), null),
    row('Colours', h('div', { class: 'pair' }, colour('color', 'Text colour'), colour('accent', 'Colour of *word*')), null),
    row('Outline', seg([['on', 'On'], ['off', 'Off']], st.outline > 0 ? 'on' : 'off',
      v => style({ outline: v === 'on' ? 0.04 : 0 })), null),
    row('Shadow', seg([['on', 'On'], ['off', 'Off']], st.shadow ? 'on' : 'off', v => style({ shadow: v === 'on' })), null),
    row('Pill', seg(BG, BG.some(([v]) => v === st.background) ? st.background : '', v => style({ background: v })), null),
    row('Align', seg([['left', 'Left'], ['center', 'Centre'], ['right', 'Right']], st.align, v => style({ align: v })), null));
}

function multi() {
  const ids = state.selection;
  return h('div', { class: 'fx' },
    h('div', { class: 'fx-title' }, h('b', {}, `${ids.length} clips selected`), h('span', {}, 'Linked clips are selected together.')),
    h('div', { class: 'fx-actions' },
      h('button', { class: 'btn', onclick: () => edit([{ op: 'link', clips: ids }], 'Link'), html: `${icon('link')}<span>Link them</span>` }),
      h('button', { class: 'btn', onclick: () => edit([{ op: 'unlink', clips: ids }], 'Unlink'), html: `${icon('unlink')}<span>Unlink</span>` }),
      h('button', { class: 'btn danger', onclick: () => deleteSelected(false), html: `${icon('trash')}<span>Delete</span>` }),
      h('button', { class: 'btn', onclick: () => deleteSelected(true) }, 'Delete and close the gap')));
}

function canvasSettings() {
  const seq = state.project.sequence;
  const [W, H] = canvasSize();
  return h('div', { class: 'fx' },
    h('div', { class: 'fx-title' }, h('b', {}, state.name), h('span', { class: 'tabular' }, `${W} × ${H}, ${seq.fps} fps, ${duration(projectDurationSafe())}`)),
    section('Canvas',
      row('Shape', seg([['16:9', '16:9'], ['9:16', '9:16'], ['1:1', '1:1'], ['4:5', '4:5']], seq.aspect,
        v => edit([{ op: 'set_sequence', aspect: v }], `Canvas ${v}`)), null),
      row('Frame rate', seg([['24', '24'], ['30', '30'], ['60', '60']], String(seq.fps),
        v => edit([{ op: 'set_sequence', fps: +v }], 'Frame rate')), null),
      h('div', { class: 'fx-actions' }, h('button', { class: 'btn', onclick: () => edit([{ op: 'reset_layout' }], 'Reset layout'),
        html: `${icon('reset')}<span>Put face and screen in their default places</span>` }))),
    h('div', { class: 'fx-empty', html:
      'Select a clip to change its position, mask or volume.<br><br>' +
      '<span class="kbd">Space</span> play &nbsp; <span class="kbd">S</span> split &nbsp; <span class="kbd">Del</span> delete<br>' +
      '<span class="kbd">V</span> select &nbsp; <span class="kbd">C</span> razor &nbsp; <span class="kbd">B</span> ripple trim &nbsp; <span class="kbd">H</span> hand' }));
}

function projectDurationSafe() {
  let end = 0;
  for (const lane of state.project.lanes) for (const c of lane.clips) end = Math.max(end, clipEnd(c));
  return end;
}

// ---------- building blocks ----------
function section(title, ...rows) {
  return h('div', { class: 'fx-section' }, h('h4', {}, title), ...rows.filter(Boolean));
}

function row(label, control, reset) {
  const lab = h('label', { class: control && control.scrubber ? '' : 'static' }, label);
  if (control && control.scrubber) control.scrubber(lab);
  return h('div', { class: 'fx-row' }, lab, control,
    reset ? iconButton('reset', `Reset ${label.toLowerCase()}`, reset) : h('span'));
}

function pair(a, b) {
  const el = h('div', { class: 'pair' }, a, b);
  el.scrubber = lab => a.scrubber && a.scrubber(lab);
  return el;
}

function seg(options, value, onpick) {
  return h('div', { class: 'seg' }, ...options.map(([v, label]) =>
    h('button', { class: v === value ? 'on' : '', onclick: () => v !== value && onpick(v) }, label)));
}

// A number you can type, or change by dragging its label left and right (Shift for bigger steps).
function scrub(value, commit, { step = 1, min = -100000, max = 100000, suffix = '' } = {}) {
  const input = h('input', { class: 'scrub', value: `${value}${suffix}`, inputmode: 'numeric' });
  const read = () => parseFloat(String(input.value).replace(/[^\d.-]/g, ''));
  const clampV = v => Math.min(max, Math.max(min, v));
  const send = v => { if (Number.isFinite(v) && v !== value) commit(clampV(v)); };
  input.addEventListener('focus', () => { input.value = String(value); input.select(); });
  input.addEventListener('keydown', e => {
    if (e.key === 'Enter') { input.blur(); }
    else if (e.key === 'Escape') { input.value = String(value); input.blur(); }
    else if (e.key === 'ArrowUp' || e.key === 'ArrowDown') {
      e.preventDefault();
      input.value = String(clampV(read() + (e.key === 'ArrowUp' ? 1 : -1) * step * (e.shiftKey ? 10 : 1)));
    }
    e.stopPropagation();
  });
  input.addEventListener('blur', () => { send(read()); input.value = `${value}${suffix}`; });
  input.scrubber = label => {
    label.addEventListener('pointerdown', e => {
      label.setPointerCapture(e.pointerId);
      const x0 = e.clientX;
      let v = value;
      const move = ev => {
        v = clampV(Math.round(value + (ev.clientX - x0) * step * (ev.shiftKey ? 10 : 1)));
        input.value = `${v}${suffix}`;
      };
      label.addEventListener('pointermove', move);
      label.addEventListener('pointerup', () => { label.removeEventListener('pointermove', move); send(v); }, { once: true });
    });
  };
  return input;
}
