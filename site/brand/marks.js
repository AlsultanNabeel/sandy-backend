/* The three marks and characters, drawn by code. Each function returns SVG markup.
   A = seen (the letter), B = lean (the posture), C = trace (the dune). */
const PAL = {
  A: { red: '#E8391D', lilac: '#C7B2F0', plum: '#2B1031', bone: '#F6F2F8', rose: '#FFB8A6' },
  B: { olive: '#5A6420', pist: '#BFD45A', sumac: '#E3246A', chalk: '#F1F4E6', night: '#1D210B', blush: '#F2A9C0' },
  C: { ochre: '#E0A03A', petrol: '#10393C', salt: '#ECEDE6', dawn: '#F3CF8F', ember: '#C8452A' }
};
const f1 = n => n.toFixed(1);

/* A. o = {h:[3 heights], l:[3 leans], disc, d:[dx,dy], c, dc, inner} ; box 0 0 230 200 */
function A(o = {}) {
  const h = o.h || [1, 1, 1], l = o.l || [0, 0, 0], c = o.c || PAL.A.red, w = o.w || 30, xs = [215, 173, 131];
  const posts = xs.map((x, i) => `<path d="M${x} 122V${f1(120 - 62 * h[i])}" transform="rotate(${f1(l[i])} ${x} 122)"/>`).join('');
  const d = o.d || [0, 0];
  return `<g fill="none" stroke="${c}" stroke-width="${w}" stroke-linecap="round" stroke-linejoin="round">${posts}<path d="M215 122H131A58 58 0 0 1 15 122V96"/></g>`
    + (o.disc === false ? '' : `<g transform="translate(${f1(73 + d[0])} ${f1(119 + d[1])})"><circle r="33" fill="${o.dc || PAL.A.lilac}"/>${o.inner || ''}</g>`);
}

/* B. A real projection of a column cut on a slant: turning the head on the cut tilts it.
   o = {t: turn in degrees, dot:[x,y,rx,ry], body, head, dc} ; box 0 0 200 230 */
const AL = 17 * Math.PI / 180;
function hull(p) {
  p = p.slice().sort((a, b) => a[0] - b[0] || a[1] - b[1]);
  const cr = (o, a, b) => (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0]), half = q => { const s = []; for (const x of q) { while (s.length > 1 && cr(s[s.length - 2], s[s.length - 1], x) <= 0) s.pop(); s.push(x); } s.pop(); return s; };
  return half(p).concat(half(p.reverse()));
}
function B(o = {}) {
  const t = (o.t === undefined ? 180 : o.t) * Math.PI / 180, W = 54, D = W / Math.cos(AL), cx = 92, cy = 126, top = 68, r = 17;
  const n = [Math.sin(AL), 0, Math.cos(AL)], pts = [], g = o.gap === undefined ? 3 : o.gap;
  const rot = v => { const c = Math.cos(t), s = Math.sin(t), k = v[0] * n[0] + v[2] * n[2], x = [n[1] * v[2] - n[2] * v[1], n[2] * v[0] - n[0] * v[2], n[0] * v[1] - n[1] * v[0]]; return v.map((q, i) => q * c + x[i] * s + n[i] * k * (1 - c)); };
  const add = (x, y, z) => { const v = rot([x + n[0] * g, y, z + n[2] * g]); pts.push([cx + v[0], cy - v[2]]); };
  for (let i = 0; i < 72; i++) { const a = i / 72 * 2 * Math.PI, x = W * Math.cos(a), y = D * Math.sin(a); add(x, y, -x * Math.tan(AL)); for (let j = 0; j <= 6; j++) { const b = j / 6 * Math.PI / 2, k = 1 - r * (1 - Math.cos(b)) / W; add(x * k, y * k, top - r + r * Math.sin(b)); } }
  const hp = 'M' + hull(pts).map(p => f1(p[0]) + ' ' + f1(p[1])).join('L') + 'Z';
  const k = Math.tan(AL) * W, L = cx - W, R = cx + W, bot = 206, q = 15;
  const bp = `M${L} ${f1(cy - k)}L${R} ${f1(cy + k)}V${bot - q}Q${R} ${bot} ${R - q} ${bot}H${L + q}Q${L} ${bot} ${L} ${bot - q}Z`;
  const d = o.dot || [72, 164, 11.5, 11.5];
  return `<path d="${hp}" fill="${o.head || PAL.B.pist}" stroke="${o.head || PAL.B.pist}" stroke-width="1"/><path d="${bp}" fill="${o.body || PAL.B.olive}"/>`
    + (o.dot === null ? '' : `<ellipse cx="${f1(d[0])}" cy="${f1(d[1])}" rx="${f1(d[2])}" ry="${f1(d[3])}" fill="${o.dc || PAL.B.sumac}"/>`);
}

/* C. o = {light, shade, lines, amp, freq, ph, n, ring} ; box 0 0 240 190 */
const SIL = 'M2 186C36 180 58 150 84 104C108 62 138 30 182 26C160 44 156 66 172 92C192 124 222 142 238 186Z';
const CREST = 'M182 26C120 36 84 66 92 94C100 122 170 116 164 148C160 170 120 184 84 186';
let cid = 0;
function C(o = {}) {
  const id = 'dn' + (++cid), n = o.n || 0, amp = o.amp || 0, fr = o.freq || 1, ph = o.ph || 0;
  let ln = '';
  for (let i = 1; i <= n; i++) {
    let d = '';
    for (let j = 0; j <= 30; j++) {
      const v = j / 30, y = 30 + 160 * v, base = 128 - 62 * Math.sin(v * 5.4 - 1.2) * (v < .5 ? .5 : .55) - 26 * v;
      const x = base - i * (150 / (n + 1)) * .8 + amp * Math.sin(v * 9 * fr + ph + i * .7);
      d += (j ? 'L' : 'M') + f1(x) + ' ' + f1(y);
    }
    ln += `<path d="${d}"/>`;
  }
  if (o.ring) ln = [12, 24, 36, 50].map((r, i) => `<ellipse cx="104" cy="150" rx="${r + (o.rg || 0)}" ry="${(r + (o.rg || 0)) * .5}"/>`).join('');
  return `<clipPath id="${id}"><path d="${SIL}"/></clipPath><g clip-path="url(#${id})"><rect width="240" height="190" fill="${o.light || PAL.C.ochre}"/><g fill="none" stroke="${o.lines || '#B9791F'}" stroke-width="${o.lw || 3.4}">${ln}</g><path d="${CREST}L240 186V0H182Z" fill="${o.shade || PAL.C.petrol}"/></g>`
    + (o.edge ? `<path d="${CREST}" fill="none" stroke="${o.edge}" stroke-width="${o.ew || 4}" stroke-linecap="round"/>` : '');
}
const svg = (inner, box, extra = '') => `<svg viewBox="${box}" ${extra} aria-hidden="true">${inner}</svg>`;
const BOX = { A: '-4 -4 238 204', B: '14 14 178 198', C: '-2 18 244 176' };
