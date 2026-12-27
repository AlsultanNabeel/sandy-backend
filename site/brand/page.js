{
const $ = (s, r = document) => r.querySelector(s), $$ = (s, r = document) => [...r.querySelectorAll(s)];
const FN = { A, B, C }, still = matchMedia('(prefers-reduced-motion:reduce)').matches;
const T = (x, y, s, t, c, w = 700, f = 'Beiruti', a = 'middle') => `<text x="${x}" y="${y}" font-size="${s}" fill="${c}" font-weight="${w}" font-family="${f}" text-anchor="${a}"${/[\u0600-\u06ff]/.test(t) ? ' direction="rtl"' : ''}>${t}</text>`;
$$('[data-m]').forEach(e => { e.outerHTML = svg(FN[e.dataset.m](JSON.parse(e.dataset.o || '{}')), BOX[e.dataset.m]); });

/* ---- states: what each looks like when still, how it moves, what it says ---- */
const TICK = '<path d="M-13 1L-4 10L14 -9" fill="none" stroke="#2B1031" stroke-width="7" stroke-linecap="round" stroke-linejoin="round"/>';
const S = {
  A: [
    ['ساكنة', { h: [1, 1, 1] }, 'الأسنان متساوية والقرص مرتاح. موجودة وما بتطلب إشي.', t => ({ h: [1, 1, 1].map((v, i) => v + .03 * Math.sin(t * 1.6 + i * .5)) })],
    ['بتسمع', { h: [1.15, 1.15, 1.15], l: [-15, -15, -15] }, 'الثلاثة بيميلوا صوبك، والقرص بيكبر مع صوتك.', t => ({ l: [-15, -15, -15].map((v, i) => v + 2 * Math.sin(t * 3 + i)), d: [0, -2 * Math.abs(Math.sin(t * 5))] })],
    ['بتفكر', { h: [1.5, 1.15, .8] }, 'موجة بتمشي من سن لسن، زي حدا بيدق بأصابعه عالطاولة.', t => ({ h: [0, 1, 2].map(i => 1 + .45 * Math.max(0, Math.sin(t * 5 - i * .9))) })],
    ['لقت', { h: [1.4, 1.4, 1.4], d: [0, -26] }, 'القرص بينط وبيستقر بالحضن، والجواب مكتوب عليه.', t => ({ d: [0, -34 * Math.abs(Math.sin(t * 3)) * Math.exp(-((t * .6) % 2))] })],
    ['بتستنى جوابك', { h: [1.75, 1, 1] }, 'السن الأولى بترتفع زي إيد بتستأذن، وبتضل مرفوعة لتجاوب.', t => ({ h: [1.75 + .05 * Math.sin(t * 2.4), 1, 1] })],
    ['خلّصت', { h: [.38, .38, .38], inner: TICK }, 'الأسنان بتنزل كلها سوا: انحناءة قصيرة، وخلص.', t => ({ h: [.38, .38, .38].map(v => v + .04 * Math.max(0, Math.sin(t * 2))) })],
    ['ما زبطت', { h: [.8, .75, .7], l: [16, 20, 24], disc: false }, 'الحضن فاضي. ما في قرص يعني ما في جواب، وما بتخبّي هالشي.', t => ({ l: [16, 20, 24].map(v => v + 1.5 * Math.sin(t * 1.2)) })]
  ],
  B: [
    ['ساكنة', { t: 0 }, 'الراس مستوي والنقطة بنص نظرة.', t => ({ t: 4 * Math.sin(t) })],
    ['بتسمع', { t: 180, dot: [72, 162, 15, 15] }, 'بتميل راسها عالجنب زي أي حدا بيركّز معك، والنقطة بتوسع.', t => ({ t: 180 + 6 * Math.sin(t * 1.4), dot: [72, 162, 15 + 2 * Math.sin(t * 5), 15 + 2 * Math.sin(t * 5)] })],
    ['بتفكر', { t: 70, dot: [108, 158, 7, 7] }, 'الراس بيلف على مهله والنقطة بتزيح، زي حدا بيتطلّع بعيد.', t => ({ t: 80 + 40 * Math.sin(t * 1.1), dot: [92 + 26 * Math.sin(t * 1.1 + .6), 158, 7, 7] })],
    ['لقت', { t: 25, dot: [72, 158, 17, 17] }, 'الراس بيرتفع فجأة والنقطة بتكبر.', t => ({ t: 25 + 20 * Math.abs(Math.sin(t * 3)) * Math.exp(-(t % 3)), dot: [72, 158, 17, 17] })],
    ['بتستنى جوابك', { t: 215, dot: [66, 148, 12, 12] }, 'ميلة ثابتة ونظرة لفوق، عليك.', t => ({ t: 210 + 8 * Math.sin(t * 2), dot: [66, 148 + 1.5 * Math.sin(t * 2), 12, 12] })],
    ['خلّصت', { t: 105, dot: [82, 172, 14, 3.4] }, 'بتنزّل راسها سلام، والنقطة بتغمض لحظة.', t => ({ t: 60 + 50 * Math.max(0, Math.sin(t * 1.5)), dot: [82, 168, 13, 13 - 10 * Math.max(0, Math.sin(t * 1.5))] })],
    ['ما زبطت', { t: -60, dot: [72, 190, 9, 6] }, 'الراس لورا والنقطة نازلة. اعتراف بلا دراما.', t => ({ t: -60 + 4 * Math.sin(t), dot: [72 + 3 * Math.sin(t * .8), 190, 9, 6] })]
  ],
  C: [
    ['ساكنة', { n: 6, amp: 2 }, 'خطوط هادية ومتوازية، والضو ثابت.', t => ({ ph: t * .5 })],
    ['بتسمع', { n: 9, amp: 4, freq: 1.4 }, 'الخطوط بتقرب من بعضها وبترجف مع صوتك.', t => ({ amp: 3 + 3 * Math.abs(Math.sin(t * 5)), ph: t * 4 })],
    ['بتفكر', { n: 7, amp: 9, freq: .8 }, 'موجة طويلة بتمشي بالرمل كله.', t => ({ ph: t * 2.2 })],
    ['لقت', { ring: 1 }, 'الخطوط بتلف حوالين نقطة وحدة: هون الجواب.', t => ({ rg: (t * 9) % 12 })],
    ['بتستنى جوابك', { n: 6, amp: 2, edge: '#C8452A', ew: 7 }, 'حرف الكثيب بيحمر وبيضل يتنفّس لتجاوب.', t => ({ ew: 6 + 2.5 * Math.sin(t * 2.2) })],
    ['خلّصت', { n: 0, light: '#F3CF8F' }, 'الرمل بيصير أملس، زي ما كان قبل السؤال.', t => ({})],
    ['ما زبطت', { n: 5, amp: 14, freq: 2.6, light: '#C98B36' }, 'الخطوط ملخبطة والضو بيخفت.', t => ({ ph: .4 * Math.sin(t) })]
  ]
};
for (const k of 'ABC') {
  $(`[data-poses=${k}]`).innerHTML = S[k].map(s => `<div>${svg(FN[k](s[1]), k == 'A' ? '-10 -36 260 236' : k == 'B' ? '4 -6 196 218' : '-4 14 248 178')}<h3>${s[0]}</h3><p>${s[2]}</p></div>`).join('');
  const st = $(`[data-stage=${k}]`), box = k == 'A' ? '-14 -40 266 244' : k == 'B' ? '-6 -8 216 220' : '-6 14 252 180';
  $('.live', st).innerHTML = `<svg viewBox="${box}" role="img" aria-label="الشخصية"></svg>`;
  $('.ctl', st).innerHTML = `<h2>اضغط مزاج</h2><div class="btns">${S[k].map((s, i) => `<button id="${k}${i}" aria-pressed="${!i}">${s[0]}</button>`).join('')}</div><p class="say"></p>`;
  const el = $('.live svg', st), say = $('.say', st), D = { A: { h: [1, 1, 1], l: [0, 0, 0], d: [0, 0] }, B: { t: 0, dot: [72, 164, 11.5, 11.5] }, C: { n: 6, amp: 2, freq: 1, ph: 0 } }[k];
  let cur = 0, t0 = 0, now = JSON.parse(JSON.stringify(D)), last = 0;
  const mix = (a, b, p) => Array.isArray(b) ? b.map((v, i) => mix((a || b)[i], v, p)) : typeof b == 'number' && typeof a == 'number' ? a + (b - a) * p : b;
  const draw = t => {
    const s = S[k][cur], goal = { ...D, ...s[1], ...(still ? {} : s[3](t)) };
    for (const q of Object.keys(now)) if (!(q in goal)) delete now[q];
    for (const q in goal) now[q] = q == 'n' || q == 'ph' ? goal[q] : mix(now[q], goal[q], still ? 1 : .16);
    el.innerHTML = FN[k](now);
  };
  const pick = i => { cur = i; t0 = performance.now(); say.textContent = S[k][i][2]; $$('button', st).forEach((b, j) => b.setAttribute('aria-pressed', j == i)); draw(0); };
  $$('button', st).forEach((b, i) => b.addEventListener('click', () => pick(i)));
  pick(0);
  if (!still) { const loop = n => { if (n - last > 30 && st.offsetParent) { last = n; draw((n - t0) / 1000); } requestAnimationFrame(loop); }; requestAnimationFrame(loop); }
}

/* ---- logo stories ---- */
$('#build').innerHTML = `<g transform="translate(330 0) scale(.72)">${A({ disc: false, c: '#2B1031' })}</g><circle cx="282" cy="72" r="24" fill="#C7B2F0"/>` + T(414, 190, 24, 'حرف السين', '#2B1031', 600) + T(282, 190, 24, 'نقطة النون', '#2B1031', 600) + `<path d="M238 72H212M222 62L212 72L222 82" fill="none" stroke="#2B1031" stroke-width="5" stroke-linecap="round"/><g transform="translate(-4 -14) scale(.88)">${A()}</g>` + T(92, 190, 24, 'ساندي', '#E8391D', 800);
$('#turns').innerHTML = [180, 120, 60, 0].map((t, i) => `<g transform="translate(${i * 142 - 6} 8) scale(.8)">${B({ t, dot: [72, 164, 11.5, 11.5] })}</g>`).join('') + ['لفّة كاملة', 'أكتر', 'شوي', 'واقفة'].map((w, i) => T(68 + i * 142, 208, 19, w, '#1D210B', 600, 'Alexandria')).join('');

/* ---- patterns ---- */
const rep = (n, f) => Array.from({ length: n }, (_, i) => f(i)).join('');
$('#patA').innerHTML = `<svg viewBox="0 0 1200 380" preserveAspectRatio="xMidYMid slice">` + rep(3, r => rep(6, c => { const q = (r * 6 + c) * 7 % 5, x = c * 232 - 60 - (r % 2) * 116, y = r * 178 - 60; return `<g transform="translate(${x} ${y}) scale(.86)">${A({ c: q == 1 ? '#C7B2F0' : q == 3 ? '#2B1031' : '#F6F2F8', dc: q == 1 ? '#2B1031' : '#C7B2F0', disc: q != 2, h: [[1, 1, 1], [1.4, 1, .6], [.5, 1, 1.4], [1.3, 1.3, 1.3], [.5, .5, .5]][q] })}</g>`; })) + '</svg>';
$('#patB').innerHTML = `<svg viewBox="0 0 1200 380" preserveAspectRatio="xMidYMid slice">` + rep(9, c => { const h = [120, 210, 60, 260, 150, 90, 230, 170, 40][c], x = c * 136 - 10, col = ['#BFD45A', '#F1F4E6', '#F2A9C0'][c % 3]; return `<path d="M${x} -10H${x + 124}V${h + 38}L${x} ${h}Z" fill="${col}"/><path d="M${x} ${h + 10}L${x + 124} ${h + 48}V400H${x}Z" fill="${c % 2 ? '#6F7B2A' : '#434B17'}"/>`; }) + '<circle cx="466" cy="336" r="20" fill="#E3246A"/></svg>';
$('#patC').innerHTML = `<svg viewBox="0 0 1200 380" preserveAspectRatio="xMidYMid slice"><g fill="none" stroke="#10393C" stroke-width="7">` + rep(19, i => { let d = ''; for (let x = -20; x <= 1220; x += 20) { const g = Math.exp(-(((x - 760) / 190) ** 2)) * Math.sign(i - 9.01) * Math.max(0, 62 - Math.abs(i - 9) * 6), y = i * 22 - 8 + 13 * Math.sin(x / 170 + i * .16) + g; d += (x < 0 ? 'M' : 'L') + x + ' ' + f1(y); } return `<path d="${d}"/>`; }) + '</g><circle cx="760" cy="190" r="34" fill="#C8452A"/></svg>';

/* ---- phones ---- */
const ph = (st, body, cap, dir = 'rtl') => `<figure><div class="ph" dir="${dir}" style="${st}"><div class="bar0"><span>5:30</span><span>84%</span></div>${body}</div><figcaption>${cap}</figcaption></figure>`;
const CAP = ['بحث وتذكير', 'بالإنجليزي', 'سؤال قبل ما تبعت', 'صفحة اليوم'];
// A
const teeth = (c = '#E8391D', h = [26, 20, 14]) => `<svg viewBox="0 0 34 30" width="34" height="30" style="flex:none"><g stroke="${c}" stroke-width="7" stroke-linecap="round">${h.map((v, i) => `<path d="M${29 - i * 12} 26V${30 - v}"/>`).join('')}</g></svg>`;
const askA = t => `<div class="ask" style="background:#fff;border-radius:99px"><svg viewBox="${BOX.A}" width="34">${A()}</svg><span style="opacity:.7">${t}</span></div>`;
const meA = t => `<p style="align-self:flex-end;background:#C7B2F0;border-radius:20px;padding:7px 15px;font-weight:500;max-width:86%">${t}</p>`;
const herA = (t, on) => `<div style="display:flex;gap:10px;align-items:flex-end">${on ? teeth() : ''}<p style="font:700 ${on ? 23 : 19}px/1.25 Beiruti;opacity:${on ? 1 : .78}">${t}</p></div>`;
const pa = '--pk:#2B1031;background:#F6F2F8;font-family:Beiruti;font-size:17px';
$('#phA').innerHTML =
  ph(pa, `<div class="bd">${meA('شو أرخص رحلة لعمّان يوم الخميس؟')}${herA('لقيت وحدة، الصبح وبلا توقف.', 1)}<svg viewBox="-8 -8 246 210" width="218" style="margin:-10px auto 0">${A({ h: [1.25, 1.25, 1.25], inner: T(0, 5, 21, '$124', '#2B1031', 800) + T(0, 20, 10.5, '7:40', '#2B1031', 600) })}</svg><div style="display:flex;gap:8px;justify-content:center"><button style="background:#2B1031;color:#fff;border-radius:99px;padding:0 20px">افتح الصفحة</button><button style="background:none;color:#2B1031">غيرها</button></div>${meA('ذكّريني أحجزها الساعة 8')}<div style="display:flex;justify-content:space-between;align-items:center"><p style="font-weight:700;font-size:20px">الساعة 8 بذكّرك.</p><span style="text-decoration:underline">تراجعي</span></div></div>${askA('اطلب إشي')}`, CAP[0]) +
  ph(pa, `<div class="bd">${meA('What do I have tonight?')}${herA('Three things. The first is in half an hour.', 1)}<div style="display:grid;gap:12px;margin:6px 0">${[['6:00', 'Incubator call', 62], ['8:30', 'Gym', 44], ['10:00', 'Send the quote', 26]].map(r => `<div style="display:flex;gap:14px;align-items:flex-end"><i style="width:15px;height:${r[2]}px;border-radius:9px;background:#E8391D;flex:none"></i><div style="line-height:1.15"><b style="font-size:22px">${r[0]}</b><br>${r[1]}</div></div>`).join('')}</div>${meA('Move the gym to tomorrow')}<div style="display:flex;justify-content:space-between;align-items:center"><p style="font-weight:700;font-size:20px;line-height:1.25">Done. Gym is tomorrow, 8:30.</p><span style="text-decoration:underline">Undo</span></div></div>${askA('Ask for something')}`, CAP[1], 'ltr') +
  ph(pa, `<div class="bd">${meA('عبّي طلب البيتزا')}${herA('أبعته هيك؟', 1)}<div style="border:16px solid #E8391D;border-top:0;border-radius:0 0 120px 120px;padding:16px 14px 44px;margin:0 6px;text-align:center;position:relative"><i style="position:absolute;top:-8px;right:-16px;width:16px;height:16px;border-radius:9px;background:#E8391D"></i><i style="position:absolute;top:-8px;left:-16px;width:16px;height:16px;border-radius:9px;background:#E8391D"></i><b style="font-size:27px;line-height:1.2">بيتزا وسط</b><br>فطر وزيتون<br>أحمد، شارع الجامعة<br><b>$11</b></div><div style="display:flex;gap:10px;align-items:flex-end;justify-content:center;margin-top:10px"><button style="background:#E8391D;color:#fff;border-radius:99px;width:86px;height:128px;font-size:19px">اه،<br>ابعتي</button><button style="background:#C7B2F0;color:#2B1031;border-radius:99px;width:78px;height:92px;font-size:17px">عدّلي</button><button style="background:#fff;color:#2B1031;border-radius:99px;width:70px;height:60px;font-size:17px">لا</button></div></div>`, CAP[2]) +
  ph(pa.replace('#F6F2F8', '#E8391D').replace('#2B1031', '#fff'), `<div class="bd" style="height:100%"><p style="font:800 34px/1.1 Beiruti">الليلة<br>خفيفة</p><svg viewBox="-8 -30 246 232" width="258" style="margin:6px auto 0">${A({ c: '#F6F2F8', dc: '#2B1031', h: [1.55, 1.15, .75], inner: T(0, 4, 20, '6:00', '#fff', 800) + T(0, 18, 9.5, 'مكالمة', '#C7B2F0', 600) })}</svg><div style="display:grid;gap:9px">${[['8:30', 'نادي'], ['10:00', 'إرسال العرض'], ['11:30', 'مراجعة المصاريف']].map((r, i) => `<div style="display:flex;gap:12px;align-items:center"><i style="width:11px;height:${32 - i * 8}px;border-radius:6px;background:#F6F2F8"></i><b style="font-size:20px;width:58px">${r[0]}</b><span style="font-size:18px">${r[1]}</span></div>`).join('')}</div></div>${askA('اطلب إشي').replace('opacity:.7', 'color:#2B1031')}`, CAP[3]);
// B
const dot = (s = 13) => `<i style="display:inline-block;width:${s}px;height:${s}px;border-radius:50%;background:#E3246A;margin-inline-end:8px"></i>`;
const pb = '--pk:#1D210B;background:#F1F4E6;font-family:Alexandria;font-size:15px';
const meB = t => `<p style="opacity:.72;font-size:15px;text-align:end;max-width:82%;align-self:flex-end">${t}</p>`;
const herB = t => `<p style="font-weight:600;font-size:19px;line-height:1.5">${t}</p>`;
const askB = t => `<div class="ask" style="background:#fff;border-radius:12px"><svg viewBox="${BOX.B}" width="30">${B()}</svg><span style="opacity:.7">${t}</span></div>`;
const slab = (top, bot, g = 5, tilt = 0) => `<div style="margin:4px 0"><div style="background:#BFD45A;clip-path:polygon(0 0,100% 0,100% 100%,0 calc(100% - 44px));padding:18px 18px 50px;border-radius:14px 14px 0 0;transform:rotate(${tilt}deg);transform-origin:0 100%">${top}</div><div style="background:#5A6420;color:#fff;clip-path:polygon(0 0,100% 44px,100% 100%,0 100%);margin-top:${g - 44}px;padding:54px 18px 18px;border-radius:0 0 14px 14px">${bot}</div></div>`;
$('#phB').innerHTML =
  ph(pb, `<div class="bd">${meB('شو أرخص رحلة لعمّان يوم الخميس؟')}${herB('في وحدة الصبح، بلا توقف.')}${slab(`<b style="font-size:40px;line-height:1.1">${dot(16)}$124</b>`, '<b>الخميس 7:40</b><br>بتوصل 8:55<br><span style="text-decoration:underline">افتح الصفحة</span>')}${meB('ذكّريني أحجزها الساعة 8')}${herB(`${dot()}الساعة 8 بذكّرك.`)}<small style="text-decoration:underline">تراجعي</small></div>${askB('احكي معي')}`, CAP[0]) +
  ph(pb, `<div class="bd">${meB('What do I have tonight?')}${herB('Three things. The first is in half an hour.')}<div style="display:grid;gap:0">${[['6:00', 'Incubator call', 1], ['8:30', 'Gym'], ['10:00', 'Send the quote']].map(r => `<div style="display:grid;grid-template-columns:20px 74px 1fr;align-items:center;padding:13px 0;border-top:2px solid #dfe4cb">${r[2] ? dot() : '<i></i>'}<b style="font-size:19px">${r[0]}</b><span>${r[1]}</span></div>`).join('')}</div>${meB('Move the gym to tomorrow')}${herB(`${dot()}Gym is tomorrow, 8:30.`)}<small style="text-decoration:underline">Undo</small></div>${askB('Talk to me')}`, CAP[1], 'ltr') +
  ph(pb, `<div class="bd">${meB('عبّي طلب البيتزا')}${herB(`${dot()}أبعته هيك؟`)}<div style="margin-top:34px">${slab('<b style="font-size:26px">بيتزا وسط</b><br>فطر وزيتون', 'أحمد، شارع الجامعة<br><b style="font-size:22px">$11</b>', 20, -7)}</div><small>النصّين بيطبقوا لما توافق.</small><button style="background:#1D210B;color:#fff;border-radius:10px;height:54px;font-size:17px">اه، ابعتي</button><button style="background:none;color:#1D210B">عدّلي</button></div>`, CAP[2]) +
  ph(pb.replace('#F1F4E6', '#5A6420'), `<svg viewBox="0 0 288 610" width="288" height="610" style="position:absolute;inset:0"><path d="M0 0H288V352L0 264Z" fill="#BFD45A"/></svg><div class="bd" style="height:230px;justify-content:flex-end"><p style="font-weight:800;font-size:66px;line-height:1">6:00</p><p style="font-size:19px;font-weight:600">${dot(15)}مكالمة الحاضنة</p></div><div class="bd" style="color:#fff;margin-top:104px;gap:16px">${[['8:30', 'نادي'], ['10:00', 'إرسال العرض']].map(r => `<div style="display:flex;gap:16px;align-items:baseline"><b style="font-size:22px;width:66px">${r[0]}</b><span style="font-size:17px">${r[1]}</span></div>`).join('')}<span style="text-decoration:underline">كمان ثلاثة لبكرا</span></div>${askB('احكي معي')}`, CAP[3]);
// C
const pc = '--pk:#10393C;background:#ECEDE6;font-family:Markazi;font-size:18px;line-height:1.3';
const tide = edge => `<svg class="tide" data-edge="${edge || ''}" viewBox="0 0 288 610" width="288" height="610" style="position:absolute;inset:0"></svg>`;
// the shade reaches out beside what he said and draws back beside what she says
const tides = () => $$('.tide').forEach(v => {
  const ph = v.parentElement, me = $$('.mec', ph); if (!ph.offsetParent) return;
  const b = ph.getBoundingClientRect(), k = me.map(m => { const r = m.getBoundingClientRect(), w = $('span', m).getBoundingClientRect().width; return [(r.top + r.height / 2 - b.top - 7), w + 62, r.height / 2 + 14]; });
  const at = y => 20 + 7 * Math.sin(y / 46) + k.reduce((a, [c, w, h]) => a + (w - 20) * Math.exp(-(Math.abs((y - c) / h) ** 3.2)), 0);
  let d = 'M0 -10'; const line = []; for (let y = 34; y <= 616; y += 6) line.push(f1(at(y)) + ' ' + y);
  const body = 'M0 34L' + line.join('L') + 'L0 620Z';
  v.innerHTML = `<g ${ph.dir == 'ltr' ? 'transform="translate(288 0) scale(-1 1)"' : ''}><path d="${body}" fill="#10393C"/>${v.dataset.edge ? `<path d="M${line.join('L')}" fill="none" stroke="${v.dataset.edge}" stroke-width="7"/>` : ''}</g>`;
});
const meC = t => `<p class="mec" style="color:#ECEDE6;align-self:flex-end;max-width:172px;font-size:19px;line-height:1.2;padding-block:14px"><span>${t}</span></p>`;
const herC = (t, m = 200) => `<p style="font-weight:600;font-size:24px;line-height:1.15;max-width:${m}px">${t}</p>`;
const askC = t => `<div class="ask" style="border-top:2px solid #10393C;margin:auto 18px 12px;padding:0"><span style="opacity:.8;font-size:19px">${t}</span></div>`;
const rings = (a, b) => `<svg viewBox="30 0 232 150" width="100%"><g fill="none" stroke="#E0A03A" stroke-width="4">${[1, 2, 3, 4].map(i => `<ellipse cx="146" cy="75" rx="${46 + i * 14}" ry="${24 + i * 12}"/>`).join('')}</g><ellipse cx="146" cy="75" rx="52" ry="30" fill="#ECEDE6"/>${T(146, 82, 36, a, '#10393C', 700, 'Markazi')}${T(146, 98, 14, b, '#10393C', 600, 'Markazi')}</svg>`;
$('#phC').innerHTML =
  ph(pc, tide() + `<div class="bd" style="gap:16px">${meC('شو أرخص رحلة لعمّان يوم الخميس؟')}${herC('لقيت وحدة الصبح، بلا توقف.')}${rings('$124', '7:40')}${meC('ذكّريني أحجزها الساعة 8')}${herC('الساعة 8 بذكّرك.', 160)}<span style="text-decoration:underline;margin-top:-12px">امحيها</span></div>${askC('احكي')}`, CAP[0]) +
  ph(pc, tide() + `<div class="bd" style="gap:15px">${meC('What do I have tonight?')}${herC('Three things. The first is in half an hour.')}<div style="font-size:20px;display:grid;gap:7px">${[['6:00', 'Incubator call'], ['8:30', 'Gym'], ['10:00', 'Send the quote']].map(r => `<div><b style="font-size:24px;display:inline-block;width:64px">${r[0]}</b>${r[1]}</div>`).join('')}</div>${meC('Move the gym to tomorrow')}${herC('Gym is tomorrow, 8:30.', 190)}<span style="text-decoration:underline;margin-top:-10px">Undo</span></div>${askC('Speak')}`, CAP[1], 'ltr') +
  ph(pc, tide('#C8452A') + `<div class="bd" style="gap:16px;padding-inline-end:46px">${meC('عبّي طلب البيتزا')}${herC('أبعته هيك؟')}<p style="font-size:21px;line-height:1.45">بيتزا وسط، فطر وزيتون<br>أحمد، شارع الجامعة<br><b style="font-size:34px">$11</b></p><button style="background:#C8452A;color:#fff;border-radius:4px;height:52px;font:600 17px Plex">اه، ابعتي</button><button style="background:none;color:#10393C;font:600 16px Plex">عدّلي</button></div>`, CAP[2]) +
  ph(pc.replace('#ECEDE6', '#F3CF8F'), `<svg viewBox="0 0 288 610" width="288" height="610" style="position:absolute;inset:0"><circle cx="196" cy="208" r="36" fill="#C8452A"/><path d="M0 610V470C60 440 120 330 178 250C196 262 190 300 214 342C236 380 262 400 288 410V610Z" fill="#E0A03A"/><path d="M178 250C120 292 100 330 122 368C146 408 196 420 178 470C164 510 90 540 60 610H288V410C262 400 236 380 214 342C190 300 196 262 178 250Z" fill="#10393C"/></svg><div class="bd"><p style="font-weight:600;font-size:60px;line-height:.9">6:00</p><p style="font-size:23px;max-width:150px;line-height:1.1">مكالمة الحاضنة، بعد نص ساعة</p></div><div style="position:absolute;z-index:2;color:#ECEDE6;top:420px;right:20px;font-size:20px;line-height:1.5"><b>8:30</b> نادي<br><b>10:00</b> العرض</div><div class="ask" style="border-top:2px solid #ECEDE6;color:#ECEDE6;margin:auto 18px 12px;padding:0"><span style="font-size:19px">احكي</span></div>`, CAP[3]);

/* ---- the family of home pieces ---- */
const KN = ['مفتاح الضو', 'ريموت المكيف', 'قفل الباب', 'الستارة'], kit = (id, v, box) => $(id).innerHTML = v.map((s, i) => `<div>${svg(s, box)}<p>${KN[i]}</p></div>`).join('');
const p1 = (x, y0, y1, c = '#E8391D') => `<path d="M${x} ${y1}V${y0}" stroke="${c}" stroke-width="30" stroke-linecap="round" fill="none"/>`;
kit('#kitA', [
  `<rect x="20" y="30" width="80" height="120" rx="18" fill="#C7B2F0"/>${p1(60, 60, 118)}`,
  `${p1(24, 100, 100)}<path d="M24 86V100A46 46 0 0 0 116 100V86" fill="none" stroke="#E8391D" stroke-width="26" stroke-linecap="round"/><circle cx="70" cy="92" r="27" fill="#2B1031"/>`,
  `<circle cx="70" cy="92" r="52" fill="#C7B2F0"/>${p1(70, 66, 118)}`,
  `<path d="M16 44H124" stroke="#2B1031" stroke-width="10" stroke-linecap="round"/>${p1(32, 66, 142)}${p1(70, 66, 118)}${p1(108, 66, 92)}`], '0 20 140 140');
const mini = (t, on) => `<g transform="translate(6 24) scale(.62)">${B({ t, dot: on ? [72, 164, 13, 13] : null })}</g>`;
kit('#kitB', [mini(180, 1), mini(0, 0), mini(0, 0), mini(110, 1)], '4 18 130 140');
const peb = (sil, ln) => `<clipPath id="p${++cid}"><path d="${sil}"/></clipPath><g clip-path="url(#p${cid})"><rect width="160" height="150" fill="#E0A03A"/><g fill="none" stroke="#10393C" stroke-width="6">${ln}</g></g>`, P0 = 'M12 104C8 60 46 28 88 32C132 36 154 72 146 106C138 134 30 138 12 104Z';
kit('#kitC', [peb(P0, rep(4, i => `<ellipse cx="82" cy="84" rx="${12 + i * 18}" ry="${8 + i * 12}"/>`)), peb(P0, rep(6, i => `<path d="M0 ${42 + i * 16}Q40 ${26 + i * 16} 80 ${42 + i * 16}T160 ${42 + i * 16}"/>`)), peb(P0, `<path d="M90 28C40 60 130 84 76 136" stroke-width="12"/>`), peb(P0, rep(8, i => `<path d="M${22 + i * 18} 20V140"/>`))], '0 20 160 120');

/* ---- posters ---- */
const poster = (bg, s) => `<div class="poster" style="background:${bg}"><svg viewBox="0 0 300 400" style="width:100%;height:100%;direction:ltr">${s}</svg></div>`;
$('#postA').innerHTML = poster('#C7B2F0', `<g transform="translate(-6 96) scale(1.32)">${A({ h: [2.05, 1, 1], dc: '#2B1031' })}</g>` + T(150, 384, 25, 'سؤال قبل ما أبعت', '#2B1031', 800)) + poster('#E8391D', `<g transform="translate(-250 40) scale(2.5)">${A({ c: '#F6F2F8', dc: '#C7B2F0' })}</g>` + T(24, 48, 34, 'sandy', '#F6F2F8', 800, 'Beiruti', 'start')) + poster('#2B1031', `<g transform="translate(36 120)">${A({ disc: false, h: [.5, .5, .5], c: '#C7B2F0' })}</g>` + T(150, 66, 30, 'ما لقيت. وبقولها.', '#F6F2F8', 800));
$('#postB').innerHTML = poster('#F2A9C0', `<g transform="translate(-18 66) scale(1.75)">${B()}</g>` + T(150, 48, 30, 'سامعتك', '#1D210B', 800, 'Alexandria')) + poster('#5A6420', `<path d="M0 0H300V262L0 170Z" fill="#BFD45A"/><circle cx="96" cy="290" r="34" fill="#E3246A"/>` + T(150, 376, 27, 'هون المهم', '#F1F4E6', 800, 'Alexandria')) + poster('#1D210B', `<g transform="translate(26 88) scale(1.3)">${B({ t: 90, dot: [82, 170, 14, 3], body: '#F1F4E6' })}</g>` + T(150, 54, 27, 'ليلة هادية', '#F1F4E6', 800, 'Alexandria'));
$('#postC').innerHTML = poster('#F3CF8F', `<circle cx="92" cy="120" r="42" fill="#C8452A"/><g transform="translate(-66 110) scale(1.62)">${C()}</g>` + T(150, 58, 44, 'بضل فاكرة', '#10393C', 600, 'Markazi')) + poster('#10393C', `<g transform="translate(-190 -60) scale(2.6)">${C({ light: '#10393C', shade: '#E0A03A' })}</g>` + T(278, 380, 40, 'Sandy', '#ECEDE6', 600, 'Markazi', 'end')) + poster('#E0A03A', `<g fill="none" stroke="#10393C" stroke-width="5">${rep(9, i => `<ellipse cx="150" cy="220" rx="${40 + i * 26}" ry="${26 + i * 22}"/>`)}</g><rect width="300" height="74" fill="#E0A03A"/>` + T(150, 52, 38, 'انسي؟ انمحت', '#10393C', 600, 'Markazi'));

/* ---- scores ---- */
const CR = [['التميّز', 'قديش بعيد عن اللي بالسوق', 5, 3, 4], ['التعرّف من الظل', 'لو شفته أسود وبس', 5, 3, 4], ['الحجم الصغير', 'أيقونة على شاشة تلفون', 5, 4, 4], ['عربي وعالمي سوا', 'بيشتغل للاثنين بلا ترجمة', 5, 3, 4], ['ملاءمة المنتج', 'بيشرح شو ساندي بتعمل', 5, 4, 3], ['قوة الشخصية', 'بتحسّ في حدا قدامك', 4, 5, 2], ['التوسّع', 'قطع بيت ومنتجات جديدة', 5, 4, 3], ['سهولة الروبوت', 'قريب من قطعك اليوم', 2, 5, 3]];
const N = ['سين', 'ميلة', 'أثر'], K = ['#E8391D', '#5A6420', '#10393C'], word = ['', 'واحد', 'اثنين', 'ثلاثة', 'أربعة', 'خمسة'];
$('#crit').innerHTML = CR.map(r => `<div class="crit"><div><h3>${r[0]}</h3><p>${r[1]}</p></div><div class="bars">${N.map((n, i) => `<div class="bar" role="img" aria-label="${n}: ${word[r[i + 2]]} من خمسة"><span>${n}</span><i>${rep(5, j => `<u${j < r[i + 2] ? ` style="background:${K[i]}"` : ''}></u>`)}</i></div>`).join('')}</div></div>`).join('');

/* ---- views on the hash ---- */
const V = ['all', 'seen', 'lean', 'trace'];
const show = () => {
  const h = V.includes(location.hash.slice(1)) ? location.hash.slice(1) : 'all';
  V.forEach(v => { $('#v-' + v).hidden = v != h; $$('#v-' + v + ' video').forEach(x => v == h && !still ? x.play().catch(() => {}) : x.pause()); });
  $$('nav a').forEach(a => a.setAttribute('aria-current', a.hash == '#' + h));
  scrollTo(0, 0); tides(); document.fonts?.ready.then(tides);
  $$('.phones').forEach(p => { if (p.offsetParent && p.firstElementChild) p.scrollLeft = 0; });
};
addEventListener('hashchange', show); show();
}
