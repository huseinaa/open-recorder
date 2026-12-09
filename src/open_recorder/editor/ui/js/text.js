// Text clips. textHtml() builds a text clip's look as plain HTML with inline styles. The preview
// shows it live, and drawText() puts the very same HTML inside an SVG to paint the transparent PNG
// the export lays into the video, so the two always match. The browser shapes Arabic and mixed
// Arabic + English properly, which is why the page draws text and Python does not.
// Mirrors core/text.py: keep DEFAULTS the same in both.

export const DEFAULTS = {
  font: 'Tajawal', size: 0.054, weight: 700, color: '#ffffff', accent: '#2F6BFF',
  outline: 0.04, outline_color: '#000000', shadow: true, background: '', align: 'center', line_height: 1.3,
  wrap: true,
};

const ARABIC_RANGE = 'U+0600-06FF, U+0750-077F, U+0870-08FF, U+FB50-FDFF, U+FE70-FEFF';
const FONT_FILES = [
  ['Tajawal', 500, 'tajawal-arabic-500.woff2', ARABIC_RANGE],
  ['Tajawal', 700, 'tajawal-arabic-700.woff2', ARABIC_RANGE],
  ['Tajawal', 500, 'tajawal-latin-500.woff2', ''],
  ['Tajawal', 700, 'tajawal-latin-700.woff2', ''],
  ['Inter', 500, 'inter-latin-500.woff2', ''],
  ['Inter', 700, 'inter-latin-700.woff2', ''],
];
// A run of Latin words inside Arabic text: set in Inter, a touch smaller, and isolated left to right
// so bidi keeps "Claude Code" in order. Apostrophes, commas, $ € and % stay inside the run, or
// "you're" splits and "5,000" shows as "000,5". The same rule as the reel-edit captions. KW_OPEN and
// KW_CLOSE mark a *keyword*'s ends, which may sit inside a run.
const KW_OPEN = '\u0001', KW_CLOSE = '\u0002', RUN_OPEN = '\u0003', RUN_CLOSE = '\u0004';
const LATIN_RUN = /[A-Za-z0-9$€\u0001][A-Za-z0-9/ .,%\-'’\u0001\u0002]*[A-Za-z0-9%\u0002]|[A-Za-z0-9]/g;

export const fullStyle = style => ({ ...DEFAULTS, ...(style || {}) });

// The @font-face rules for the page itself (the preview).
export function installFonts() {
  if (document.getElementById('or-text-fonts')) return;
  const css = FONT_FILES.map(([family, weight, file, range]) =>
    `@font-face{font-family:'${family}';src:url('fonts/${file}') format('woff2');font-weight:${weight};font-display:block;` +
    `${range ? `unicode-range:${range};` : ''}}`).join('\n');
  const el = document.createElement('style');
  el.id = 'or-text-fonts';
  el.textContent = css;
  document.head.append(el);
  for (const [family, weight] of FONT_FILES) document.fonts.load(`${weight} 20px '${family}'`).catch(() => {});
}

const esc = s => s.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');

// The words as HTML: *word* in the accent colour, {word} big, Latin runs in Inter when the font is Tajawal.
export function markup(text, st) {
  let s = String(text).replace(/[\u0001-\u0004]/g, '').replace(/\*([^*\n]+)\*/g, `${KW_OPEN}$1${KW_CLOSE}`);
  if (st.font !== 'Inter') s = s.replace(LATIN_RUN, `${RUN_OPEN}$&${RUN_CLOSE}`);
  return esc(s)
    .replaceAll(KW_OPEN, `<span style="color:${st.accent}">`).replaceAll(KW_CLOSE, '</span>')
    .replaceAll(RUN_OPEN, `<bdi dir="ltr" style="font-family:'Inter',sans-serif;font-size:0.9em">`).replaceAll(RUN_CLOSE, '</bdi>')
    .replace(/\{([^}\n]+)\}/g, '<span style="font-size:1.6em;line-height:1">$1</span>');
}

// The whole text box, w x h canvas pixels. canvasMin: the canvas's shorter side.
export function textHtml(text, style, w, h, canvasMin) {
  const st = fullStyle(style);
  const px = st.size * canvasMin;
  const justify = { left: 'flex-start', right: 'flex-end' }[st.align] || 'center';
  const inner = [
    `font-family:'${st.font}','Inter',sans-serif`, `font-weight:${st.weight}`, `font-size:${px.toFixed(2)}px`,
    `line-height:${st.line_height}`, `color:${st.color}`, `text-align:${st.align}`,
    st.wrap ? 'white-space:pre-wrap' : 'white-space:pre', 'overflow-wrap:break-word', 'text-wrap:balance',
    st.wrap ? 'max-width:100%' : 'flex:none', 'unicode-bidi:plaintext',
    'margin:0', 'box-sizing:border-box',
  ];
  if (st.outline > 0) inner.push(`-webkit-text-stroke:${(st.outline * px).toFixed(2)}px ${st.outline_color}`, 'paint-order:stroke fill');
  if (st.shadow) inner.push(`text-shadow:0 ${(0.04 * px).toFixed(2)}px ${(0.1 * px).toFixed(2)}px rgba(0,0,0,0.6)`);
  if (st.background) inner.push(`background:${st.background}`, `border-radius:${(0.35 * px).toFixed(2)}px`,
    `padding:${(0.12 * px).toFixed(2)}px ${(0.45 * px).toFixed(2)}px`);
  return `<div xmlns="http://www.w3.org/1999/xhtml" style="width:${w}px;height:${h}px;display:flex;align-items:center;` +
    `justify-content:${justify};box-sizing:border-box;margin:0">` +
    `<div dir="auto" style="${inner.join(';')}">${markup(text, st)}</div></div>`;
}

// ---------- drawing the PNG for the export ----------
let embedded = null;

async function dataUrl(blob) {
  return new Promise((resolve, reject) => {
    const r = new FileReader();
    r.onload = () => resolve(r.result);
    r.onerror = reject;
    r.readAsDataURL(blob);
  });
}

// An SVG drawn as an image cannot load files, so the fonts go inside it as data URLs.
async function embeddedFonts() {
  if (!embedded) {
    embedded = (async () => {
      const rules = [];
      for (const [family, weight, file, range] of FONT_FILES) {
        const blob = await (await fetch(`fonts/${file}`)).blob();
        const url = (await dataUrl(blob)).replace(/^data:[^;]*;/, 'data:font/woff2;');
        rules.push(`@font-face{font-family:'${family}';src:url(${url}) format('woff2');font-weight:${weight};` +
          `${range ? `unicode-range:${range};` : ''}}`);
      }
      return rules.join('\n');
    })().catch(e => { embedded = null; throw e; });
  }
  return embedded;
}

// spec (from Python's text_jobs): {key, text, style, w, h, canvas: [cw, ch]} -> a PNG data URL.
export async function drawText(spec) {
  const css = await embeddedFonts();
  const { w, h } = spec;
  const html = textHtml(spec.text, spec.style, w, h, Math.min(...spec.canvas)).replace(/<br>/g, '<br/>');
  const svg = `<svg xmlns="http://www.w3.org/2000/svg" width="${w}" height="${h}"><style>${css}</style>` +
    `<foreignObject x="0" y="0" width="${w}" height="${h}">${html}</foreignObject></svg>`;
  const img = new Image();
  img.src = `data:image/svg+xml;charset=utf-8,${encodeURIComponent(svg)}`;
  await img.decode();
  await new Promise(r => requestAnimationFrame(() => r()));
  const canvas = document.createElement('canvas');
  canvas.width = w;
  canvas.height = h;
  canvas.getContext('2d').drawImage(img, 0, 0, w, h);
  return canvas.toDataURL('image/png');
}
