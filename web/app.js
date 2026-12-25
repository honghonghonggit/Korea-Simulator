import { CELLS } from './engine.js';

const $ = (id) => document.getElementById(id), SVG = 'http://www.w3.org/2000/svg';
const LAST = 2050, F = 8;  // 지역마다 보내오는 값의 수(worker.js의 summary)
const comma = (n) => Math.round(n).toLocaleString('ko-KR');
const man = (n) => (Math.abs(n) >= 1e4 ? `${comma(n / 1e4)}만 명` : `${comma(n)}명`);
const ro = (t) => { const j = (t.charCodeAt(t.length - 1) - 0xac00) % 28; return j && j !== 8 ? '으로' : '로'; };  // 받침에 맞춰 '로/으로'
const el = (name, attrs = {}, parent, text) => {
  const e = document.createElementNS(SVG, name);
  for (const k in attrs) e.setAttribute(k, attrs[k]);
  if (text != null) e.textContent = text;
  parent?.append(e);
  return e;
};

const [meta, model, wasm] = await Promise.all([
  fetch('data/meta.json').then((r) => r.json()), fetch('data/model.bin').then((r) => r.arrayBuffer()), fetch('core.wasm').then((r) => r.arrayBuffer())]);
const { R, G, base } = meta;
const short = (r) => { const t = meta.regions[r].split(' '); return t[1] || '세종시'; };
const sido = (r) => meta.regions[r].replace(/특별자치시|특별자치도|특별시|광역시/, '').replace(/^(\S)\S(\S)도/, '$1$2').split(' ')[0];
const full = (r) => (meta.regions[r].includes(' ') ? `${sido(r)} ${short(r)}` : '세종시');
const capital = meta.regions.map((n) => /^(서울|인천|경기)/.test(n));

// ── 계산 ──────────────────────────────────────────────
// 묶음 64개는 전 국민을 고르게 섞어 나눈 것이라, 일부만 돌리면 그대로 표본이 된다. 작은 기기에서는 8묶음(8분의 1)만 돌린다.
const small = matchMedia('(max-width: 980px)').matches || (navigator.deviceMemory || 8) < 4;
const use = new URLSearchParams(location.search).get('chunks') | 0 || (small ? 8 : 64), scale = 64 / use;
const count = Math.min(Math.max(1, Math.min(navigator.hardwareConcurrency || 4, 8)), use);
const workers = [...Array(count)].map(() => new Worker('worker.js', { type: 'module' }));
let runId = 0, series = [], got = [], startedAt = 0, seconds = 0, timer, pickId = 0;
const chunksOf = (w) => [...Array(use).keys()].filter((k) => k % count === w).map((k) => k * scale);

const first = { region: new Float64Array(2 * R * F), ages: new Float64Array(2 * CELLS), diff: [0, 0, 0, 0] };
{
  const [o, n] = meta.arrays.pop, pop = new Uint32Array(model, o, n);
  for (let i = 0; i < n; i++) for (let w = 0; w < 2; w++) {
    const q = (w * R + Math.floor(i / CELLS)) * F, a = (i % CELLS) % 101;
    first.region[q] += pop[i]; first.ages[w * CELLS + (i % CELLS)] += pop[i];
    if (a < 15) first.region[q + 1] += pop[i]; else if (a > 64) first.region[q + 2] += pop[i];
  }
  for (let q = 0; q < 2 * R; q++) first.region[q * F + 7] = meta.alone[q % R];
}
const policy = { birth: 100, young: 100, pull: 100, region: meta.regions.indexOf('경상북도 의성군') };

function engineRules(pull = policy.pull) {
  const groupAge = (lo, hi) => Uint8Array.from({ length: G }, (_, g) => { const e = meta.ageEdge, k = g % (G / 2); return e[k] >= lo && e[k + 1] <= hi ? 1 : 0; });
  const child = groupAge(0, 10);  // 가족의 이사는 막내의 이사율로 정해지므로 어린아이 묶음도 넣는다
  const mark = (f) => Uint8Array.from({ length: R }, (_, r) => (f(r) ? 1 : 0)), rules = [];
  if (policy.young !== 100) rules.push({ group: groupAge(18, 40).map((v, i) => v | child[i]), from: mark((r) => !capital[r]), to: mark((r) => capital[r]), factor: policy.young / 100 });
  if (pull !== 100) rules.push({ group: groupAge(0, 999), from: mark(() => true), to: mark((r) => r === policy.region), factor: pull / 100 });
  return { birth: new Float32Array(R).fill(policy.birth / 100), rules };
}
const untouched = () => policy.birth === 100 && policy.young === 100 && policy.pull === 100;

function start(keepGoal) {
  const id = ++runId;
  if (keepGoal !== true) { goal = null; showGoal(); }
  if (year === LAST) follow = true;
  series = [first]; got = []; startedAt = performance.now(); seconds = 0;
  $('life').innerHTML = '<p class="hint">버튼을 누르면 한 명을 골라 일생을 보여 줍니다.</p>'; clearTrip();
  workers.forEach((w, i) => w.postMessage({ type: 'run', id, seed: 1, years: LAST - base, chunks: chunksOf(i), policy: engineRules() }));
  draw();
}
function receive(m) {
  if (m.id !== runId) return;
  const y = m.year - base, g = (got[y] ??= { n: 0, region: new Float64Array(2 * R * F), ages: new Float64Array(2 * CELLS), diff: [0, 0, 0, 0] });
  g.n++;
  for (const k of ['region', 'ages', 'diff']) for (let i = 0; i < g[k].length; i++) g[k][i] += m[k][i] * scale;
  if (g.n < count) return;
  series[y] = g;
  if (follow) year = m.year;
  if (y === LAST - base) { seconds = (performance.now() - startedAt) / 1000; goal?.done?.(); }
  draw();
}
let ready = 0;
for (const w of workers) {
  w.onmessage = ({ data }) => {
    if (data.type === 'ready') { if (++ready === count) start(); }
    else if (data.type === 'year') receive(data);
    else if (data.type === 'probed') { if (data.id === runId) goal?.probed(data.people); }
    else if (data.type === 'picked') { if (data.id === pickId) showLife(data.person); }
    else $('status').textContent = `계산이 멈췄습니다: ${data.message}`;
  };
  w.onerror = (e) => { $('status').textContent = `계산을 시작하지 못했습니다: ${e.message}`; };
  w.postMessage({ type: 'init', meta: { base, R, G, Y: meta.Y, arrays: meta.arrays }, model, wasm });
}

// ── 지도 ──────────────────────────────────────────────
const RED = ['#b3292c', '#d9595a', '#eb9594', '#f5cbca'], GRAY = '#e9e9e9', BLUE = ['#c3dcf8', '#84b9f3', '#338ced', '#1757ac'];
const DIVERGE = [...RED, GRAY, ...BLUE], SEQ = ['#cce3fd', '#9dc8f7', '#6aabf1', '#338ced', '#2370cd', '#1757ac', '#0e3d7e'];
const METRICS = {
  change: { colors: DIVERGE, cuts: [-30, -20, -10, -2, 2, 10, 20, 30], ends: ['30% 넘게 감소', '30% 넘게 증가'], value: (r, d) => (d.region[(R + r) * F] / first.region[r * F] - 1) * 100 },
  old: { colors: SEQ, cuts: [15, 20, 30, 40, 50, 60], ends: ['15% 미만', '60% 이상'], value: (r, d) => (d.region[(R + r) * F + 2] / d.region[(R + r) * F]) * 100 },
  alone: { colors: SEQ, cuts: [48, 52, 56, 60, 64, 68], ends: ['48% 미만', '68% 이상'], value: (r, d) => (d.region[(R + r) * F + 7] / d.region[(R + r) * F + 2]) * 100 },
  effect: { colors: DIVERGE, cuts: [-15, -10, -5, -1, 1, 5, 10, 15], ends: ['15% 넘게 줄임', '15% 넘게 늘림'], value: (r, d) => (d.region[(R + r) * F] / d.region[r * F] - 1) * 100 },
};
let metric = 'change', year = base, follow = true;  // follow: 계산이 끝난 해까지 지도가 저절로 따라간다
const map = $('korea');
map.setAttribute('viewBox', `0 0 ${meta.mapWidth} 1000`);
const shapes = meta.paths.map((d, r) => {
  const p = el('path', { d }, map);
  p.addEventListener('pointermove', (e) => tip(e, r));
  p.addEventListener('pointerleave', () => { $('tip').hidden = true; });
  p.addEventListener('click', () => { const was = policy.region; if (was === r) return; policy.region = r; if (goal) policy.pull = 100; controls(); draw(); if (policy.pull !== 100 || goal) start(); });
  return p;
});
const trips = el('g', {}, map);
const clearTrip = () => trips.replaceChildren();
const now = () => series[Math.min(year - base, series.length - 1)];
function tip(e, r) {
  const d = now(), t = $('tip'), box = map.parentElement.getBoundingClientRect(), a = d.region[r * F], b = d.region[(R + r) * F];
  t.replaceChildren(Object.assign(document.createElement('b'), { textContent: full(r) }));
  const add = (s) => t.append(document.createElement('br'), s);
  add(`${year}년 ${comma(b)}명 (2025년보다 ${pct(b / first.region[r * F] - 1)})`);
  add(`65세 이상 ${(d.region[(R + r) * F + 2] / b * 100).toFixed(0)}%`);
  if (metric === 'alone') add(`그중 배우자와 함께 살지 않는 사람 ${(d.region[(R + r) * F + 7] / d.region[(R + r) * F + 2] * 100).toFixed(0)}%`);
  if (!untouched()) add(`지금대로라면 ${comma(a)}명`);
  t.hidden = false;
  t.style.left = `${Math.min(e.clientX - box.left + 14, box.width - t.offsetWidth - 8)}px`;
  t.style.top = `${Math.max(8, e.clientY - box.top - t.offsetHeight - 10)}px`;
}
const pct = (x) => `${x >= 0 ? '+' : '−'}${Math.abs(x * 100).toFixed(1)}%`;

function draw() {
  const m = METRICS[metric], d = now(), done = series.length - 1 + base;
  shapes.forEach((p, r) => {
    const v = m.value(r, d); let k = 0;
    while (k < m.cuts.length && v >= m.cuts[k]) k++;
    p.setAttribute('fill', m.colors[k]); p.classList.toggle('sel', r === policy.region);
  });
  $('legend').innerHTML = `<div class="bar">${m.colors.map((c) => `<i style="background:${c}"></i>`).join('')}</div><div class="ends"><span>${m.ends[0]}</span><span>${m.ends[1]}</span></div>`;
  const sum = (w) => { let s = 0; for (let r = 0; r < R; r++) s += d.region[(w * R + r) * F]; return s; };
  $('yearNow').textContent = Math.min(year, done);
  $('popA').textContent = man(sum(0)); $('popB').textContent = man(sum(1));
  const [moved, onlyA, onlyB, alive] = d.diff, all = moved + onlyA + onlyB + alive;
  $('changed').textContent = man(all); $('changed').parentElement.classList.toggle('on', all >= 1);
  $('changedSplit').textContent = untouched() ? '위에서 하나를 바꿔 보세요. 바꾸지 않으면 한 명도 달라지지 않습니다.'
    : [[moved, '다른 곳에 삶'], [onlyB, '새로 태어남'], [onlyA, '태어나지 않음'], [alive, '사망 시기가 달라짐']].filter(([n]) => n >= 1).map(([n, t]) => `${t} ${man(n)}`).join(' · ');
  document.querySelector('[data-k=moved]').disabled = !moved; document.querySelector('[data-k=born]').disabled = !onlyB;
  $('year').value = year; fill($('year'));
  $('status').textContent = seconds ? `${use === 64 ? `${comma(meta.arrays && total0 / 1e4)}만 명` : `${scale}명 중 1명`} × ${LAST - base}년, ${seconds.toFixed(1)}초 걸림`
    : ready < count ? '준비하는 중' : `${done}년까지 계산함`;
  lineChart();
}
const total0 = first.ages.slice(0, CELLS).reduce((a, b) => a + b, 0);
$('headCount').textContent = `${comma(total0 / 1e4)}만 명`; document.title = `${comma(total0 / 1e4)}만 명의 대한민국`;

function lineChart() {
  const s = $('line'), W = 380, H = 130, L = 50, Rr = 8, x = (y) => L + ((y - base) / (LAST - base)) * (W - L - Rr);
  s.setAttribute('viewBox', `0 0 ${W} ${H}`); s.replaceChildren();
  const tot = [0, 1].map((w) => series.map((d) => { let t = 0; for (let r = 0; r < R; r++) t += d.region[(w * R + r) * F]; return t; }));
  const v = tot.flat(), lo = Math.min(...v, total0 * .9), hi = Math.max(...v) * 1.004, y = (n) => 14 + (1 - (n - lo) / (hi - lo)) * (H - 38);
  for (const t of [Math.ceil(lo / 2e6) * 2e6, Math.floor(hi / 2e6) * 2e6]) { el('line', { x1: L, x2: W - Rr, y1: y(t), y2: y(t), stroke: '#e2e6ed' }, s); el('text', { x: L - 6, y: y(t) + 4, 'text-anchor': 'end' }, s, `${comma(t / 1e4)}만`); }
  tot.forEach((t, w) => { if (w && untouched()) return; el('path', { d: 'M' + t.map((n, i) => `${x(base + i)} ${y(n)}`).join('L'), fill: 'none', stroke: w ? '#f47230' : '#257de0', 'stroke-width': 2.2 }, s); });
  const i = Math.min(year - base, series.length - 1);
  el('line', { x1: x(base + i), x2: x(base + i), y1: 8, y2: H - 22, stroke: '#14181f', 'stroke-dasharray': '2 3' }, s);
  el('text', { x: L, y: H - 5, 'text-anchor': 'middle' }, s, base); el('text', { x: W - Rr, y: H - 5, 'text-anchor': 'end' }, s, LAST);
}

// ── 한 사람 ────────────────────────────────────────────
document.querySelectorAll('.picks button').forEach((b) => b.addEventListener('click', () => {
  if (goal?.busy || series.length <= LAST - base) { $('life').innerHTML = '<p class="hint">계산이 모두 끝나면 고를 수 있습니다.</p>'; return; }
  $('life').innerHTML = '<p class="hint">이 사람이 살아온 길을 되짚는 중입니다.</p>';
  workers[Math.floor(Math.random() * count)].postMessage({ type: 'pick', id: ++pickId, kind: b.dataset.k });
}));
const regionOf = (s) => (s >> 9) & 1023;
function story(life, kids) {
  const out = [], alive = (s) => (s >> 19) & 1; let last = null, wed = false;
  for (let i = 0; i < life.length; i++) {
    const [s, m] = life[i], y = base + i, age = y - 1900 - (s & 255), place = full(regionOf(s));
    if (!s) continue;
    if (last == null) out.push([y, (i ? `${age ? '새로 등록' : '태어남'}, ` : '') + place + (alive(m) ? ', 배우자와 함께 삶' : ''), regionOf(s)]);
    if (!alive(s)) { out.push([y, `${age}세에 숨지거나 떠남`]); break; }
    if (last != null && regionOf(s) !== last) out.push([y, `${place}${ro(place)} 이사`, regionOf(s)]);
    if (last != null && alive(m) && !wed) out.push([y, '결혼']);
    if (wed && !alive(m)) out.push([y, '배우자가 숨지거나 떠남']);
    const born = i ? kids.filter((k) => k === y).length : 0;
    if (born) out.push([y, born > 1 ? '쌍둥이가 태어남' : '아이가 태어남']);
    last = regionOf(s); wed = !!alive(m);
  }
  return out;
}
function showLife(p) {
  clearTrip();
  const box = $('life');
  if (!p) { box.innerHTML = '<p class="hint">조건에 맞는 사람이 없습니다.</p>'; return; }
  const s = [...p.lives[0], ...p.lives[1]].find((v) => v[0])[0], same = String([p.lives[0], p.kids[0]]) === String([p.lives[1], p.kids[1]]);
  box.replaceChildren();
  const h = document.createElement('h3'); h.textContent = `${1900 + (s & 255)}년생 ${(s >> 8) & 1 ? '여성' : '남성'}`; box.append(h);
  const [halo, lines, dots] = [0, 0, 0].map(() => el('g', {}, trips));
  (same ? [0] : [0, 1]).forEach((w) => {
    const lane = document.createElement('div'); lane.className = `lane ${w ? 'b' : 'a'}`;
    lane.innerHTML = `<div class="who"><i></i>${same ? (untouched() ? '이 사람의 일생' : '바꿔도 그대로인 일생') : w ? '바꾸면' : '지금대로'}</div><ol></ol>`;
    const steps = story(p.lives[w], p.kids[w]), ol = lane.lastChild;
    if (!steps.length) steps.push(['', '태어나지 않음']);
    for (const [y, t] of steps) { const li = document.createElement('li'), a = document.createElement('time'), b = document.createElement('span'); a.textContent = y; b.textContent = t; li.append(a, b); ol.append(li); }
    box.append(lane);
    const pts = steps.filter((q) => q[2] != null).map((q) => meta.centers[q[2]].map((v) => v + (same ? 0 : w ? 3 : -3))), color = w ? '#f47230' : '#257de0';
    if (pts.length > 1) for (const [c, width] of [['#fff', 8], [color, 4]]) (c === '#fff' ? halo : lines).append(el('path', { d: 'M' + pts.map((q) => q.join(' ')).join('L'), style: `fill:none;pointer-events:none;stroke-linejoin:round;stroke:${c};stroke-width:${width}` }));
    pts.forEach((q, i) => el('circle', { cx: q[0], cy: q[1], r: i === pts.length - 1 ? 10 : 6, fill: color, stroke: '#fff', 'stroke-width': 2, 'pointer-events': 'none' }, dots));
  });
  box.closest('.card').scrollIntoView({ block: 'end', behavior: 'smooth' });
}

// ── 조작 ──────────────────────────────────────────────
const PRESETS = [['그대로', { birth: 100, young: 100, pull: 100 }], ['출산율 1.5배', { birth: 150, young: 100, pull: 100 }],
  ['청년 수도권행 절반', { birth: 100, young: 50, pull: 100 }], ['의성군으로 오는 사람 2배', { birth: 100, young: 100, pull: 200, region: policy.region }]];
PRESETS.forEach(([name, v]) => {
  const b = document.createElement('button'); b.textContent = name;
  b.addEventListener('click', () => { Object.assign(policy, v); if (name === '그대로' && metric === 'effect') setMetric('change'); else if (name !== '그대로') setMetric('effect'); controls(); start(); });
  $('presets').append(b);
});
const fill = (r) => r.style.setProperty('--p', `${(r.value - r.min) / (r.max - r.min) * 100}%`);
function controls() {
  $('pull').max = Math.max(300, policy.pull);
  const times = (v) => (v === 100 ? '그대로' : `${(v / 100).toFixed(2).replace(/0$/, '')}배`);
  for (const k of ['birth', 'young', 'pull']) { $(k).value = policy[k]; fill($(k)); $(`${k}Out`).textContent = times(policy[k]); }
  showGoal();
  $('pullName').textContent = full(policy.region); $('pullRo').textContent = ro(full(policy.region));
  [...$('presets').children].forEach((b, i) => b.setAttribute('aria-pressed', Object.entries(PRESETS[i][1]).every(([k, v]) => policy[k] === v)));
}
for (const k of ['birth', 'young', 'pull']) $(k).addEventListener('input', () => {
  if (goal?.busy) policy.pull = 100;  // 답을 찾다 만 배율을 남기지 않는다
  policy[k] = +$(k).value; controls(); clearTimeout(timer); timer = setTimeout(start, 250); });
function setMetric(m) { metric = m; [...$('metric').children].forEach((b) => b.setAttribute('aria-checked', b.dataset.m === m)); }
$('metric').addEventListener('click', (e) => { if (e.target.dataset.m) { setMetric(e.target.dataset.m); draw(); } });
$('year').max = LAST;
$('year').addEventListener('input', () => { follow = false; stop(); year = Math.min(+$('year').value, base + series.length - 1); draw(); });
let playing;
const stop = () => { clearInterval(playing); playing = 0; $('play').textContent = '▶'; $('play').setAttribute('aria-label', '재생'); };
$('play').addEventListener('click', () => {
  follow = false;
  if (playing) return stop();
  if (year >= LAST) year = base;
  $('play').textContent = '❚❚'; $('play').setAttribute('aria-label', '멈춤');
  playing = setInterval(() => { if (year >= LAST) return stop(); if (year - base < series.length - 1) { year++; draw(); } }, 260);
});
for (const [t, p] of [['tabFuture', 'future'], ['tabScore', 'score']]) $(t).addEventListener('click', () => {
  for (const [a, b] of [['tabFuture', 'future'], ['tabScore', 'score']]) { $(a).setAttribute('aria-selected', a === t); $(b).hidden = b !== p; }
  if (p === 'score') score();
});

// ── 목표에서 거꾸로 찾기 ──────────────────────────────────
// "이 지역 인구를 지금만큼 지키려면?" 전체의 8분의 1만 돌려 답을 좁힌 뒤, 전 국민으로 다시 계산해 확인한다.
// 두 세계가 같은 난수를 쓰므로 일부만 돌려도 두 세계의 비율은 거의 흔들리지 않는다.
const MOST = 8;  // 들어오는 이사를 이보다 늘리는 답은 내지 않는다
let goal = null;
const finalPop = (w, r) => series[LAST - base].region[(w * R + r) * F];
function showGoal() {
  const b = $('goal'), t = $('goalText'), name = full(policy.region);
  b.textContent = goal?.busy ? goal.busy : `${name} 인구를 지금만큼 지키려면?`;
  b.disabled = !!goal?.busy;
  t.hidden = !goal?.html; t.innerHTML = goal?.html || '';
}
const share = (w, size) => chunksOf(w).slice(0, Math.max(1, Math.ceil(size / count)));
function probe(x) {
  return new Promise((ok) => {
    let n = 0; const sum = [0, 0], id = ++runId;
    goal.probed = (p) => { sum[0] += p[0]; sum[1] += p[1]; if (++n === count) ok(sum[1] / sum[0]); };
    workers.forEach((w, i) => w.postMessage({ type: 'probe', id, seed: 1, years: LAST - base, chunks: share(i, 8), policy: engineRules(x * 100), region: policy.region }));
  });
}
const whole = () => new Promise((ok) => { goal.done = ok; start(true); });
async function seek() {
  const r = policy.region, target = first.region[r * F], me = goal = { busy: '지금대로의 미래를 계산하는 중' }, name = full(r);
  const say = (busy, html) => { me.busy = busy; me.html = html; showGoal(); };
  const known = policy.pull === 100 && series.length > LAST - base;  // 이미 끝낸 계산이 있으면 그대로 쓴다
  policy.pull = 100; follow = true; controls();
  if (!known) await whole();
  const plain = finalPop(0, r), without = finalPop(1, r);
  if (without >= target) return say('', `${name}은 ${untouched() ? '지금대로 가도' : '이대로 가도'} ${LAST}년에 ${comma(without)}명으로, 지금의 ${comma(target)}명보다 줄지 않습니다.`.replace(/(.)은 /, (m, c) => `${c}${(c.charCodeAt(0) - 0xac00) % 28 ? '은' : '는'} `));
  setMetric('effect'); draw();
  // 배율과 인구는 거의 비례하므로 두 점을 이은 직선으로 다음 배율을 정한다
  let a = [1, without], b = null, x = 1 + Math.min(1.5, 2 * (target / without - 1));
  for (let i = 1; i <= 3; i++) {
    say(`답을 좁히는 중 (${i}번째)`);
    b = [x, await probe(x) * plain];
    if (goal !== me) return;
    if (Math.abs(b[1] / target - 1) < 0.03) break;
    if (x === MOST && b[1] < target) break;
    // 표본이 작아 몇 % 어긋날 수 있다. 여기서 맴돌지 않고 남은 차이는 전 국민 계산으로 고친다
    const next = b[0] + (target - b[1]) * (b[0] - a[0]) / (b[1] - a[1]);
    a = b; x = Math.min(MOST, Math.max(1, Number.isFinite(next) ? next : MOST));
  }
  for (let i = 0; i < 2; i++) {
    policy.pull = Math.round(x * 100); controls(); say('전 국민으로 다시 계산해 확인하는 중');
    await whole();
    if (goal !== me) return;
    const got = finalPop(1, r);
    if (Math.abs(got / target - 1) < 0.01 || x === MOST) break;
    x = Math.min(MOST, 1 + (x - 1) * (target - without) / (got - without));
  }
  let more = 0;
  for (const d of series.slice(1)) more += (d.region[(R + r) * F + 5] - d.region[r * F + 5]) / (LAST - base);
  const got = finalPop(1, r), nowIn = series.slice(1).reduce((s, d) => s + d.region[r * F + 5], 0) / (LAST - base);
  if (got < target * 0.99 && policy.pull === MOST * 100) return say('', `들어오는 이사를 <b>${MOST}배</b>로 늘려도 ${LAST}년에 ${comma(got)}명입니다. 이사만으로는 지금의 ${comma(target)}명을 지키지 못합니다.`);
  say('', `들어오는 이사가 <b>${(policy.pull / 100).toFixed(2)}배</b>가 되어야 합니다. 해마다 평균 ${comma(nowIn)}명이 들어올 곳에 <b>${comma(more)}명이 더</b> 와야 하는 셈입니다. 그렇게 다시 계산한 ${LAST}년 인구는 ${comma(got)}명이고, 지금은 ${comma(target)}명입니다.`);
}
$('goal').addEventListener('click', seek);

// ── 채점표 ─────────────────────────────────────────────
Object.keys(meta.past).forEach((t) => $('origin').add(new Option(`${t}년 말`, t)));
meta.regions.map((n, r) => [n, r]).filter(([, r]) => meta.scored[r]).forEach(([n, r]) => $('place').add(new Option(n, r)));
$('origin').value = 2015; $('place').value = policy.region;
$('origin').addEventListener('change', score); $('place').addEventListener('change', score);
let horizon = 5;
[1, 3, 5, 10].forEach((h) => { const b = document.createElement('button'); b.textContent = `${h}년 뒤`; b.setAttribute('role', 'radio'); b.addEventListener('click', () => { horizon = h; score(); }); $('horizon').append(b); });
$('cover').innerHTML = '<tr><th>말한 확률</th><th>실제로 맞은 비율</th></tr>' + Object.entries(meta.coverage).map(([l, v]) => `<tr><td>${l * 100}%</td><td>${v.toFixed(1)}%</td></tr>`).join('');

function score() {
  const t = +$('origin').value, r = +$('place').value, s = $('past'), W = Math.max(320, s.clientWidth), H = 300, L = 58, B = 26;
  s.setAttribute('viewBox', `0 0 ${W} ${H}`); s.replaceChildren();
  const real = Object.entries(meta.history).map(([y, v]) => [+y, v[r]]), guess = [[t, meta.history[t][r]], ...meta.past[t][r].map((v, i) => [t + i + 1, v])];
  const n = meta.history[t][r], z = n < 5e4 ? 0 : n < 3e5 ? 1 : 2, half = (y) => (y === t ? 0 : meta.halfWidth[y - t][z]);
  const vals = [...real.map((p) => p[1]), ...guess.flatMap(([y, v]) => [v * Math.exp(-half(y)), v * Math.exp(half(y))])];
  const pad = (Math.max(...vals) - Math.min(...vals)) * .06, lo = Math.min(...vals) - pad, hi = Math.max(...vals) + pad;
  const x = (y) => L + ((y - 2010) / (base - 2010)) * (W - L - 70), y = (v) => 10 + (1 - (v - lo) / (hi - lo)) * (H - B - 14);
  const step = [1e3, 2e3, 5e3, 1e4, 2e4, 5e4, 1e5, 2e5, 5e5].find((q) => (hi - lo) / q <= 5) || 1e6;
  for (let v = Math.ceil(lo / step) * step; v < hi; v += step) { el('line', { x1: L, x2: W - 70, y1: y(v), y2: y(v), stroke: '#e2e6ed' }, s); el('text', { x: L - 8, y: y(v) + 4, 'text-anchor': 'end' }, s, comma(v)); }
  for (let q = 2010; q <= base; q += W < 600 ? 5 : 3) el('text', { x: x(q), y: H - 6, 'text-anchor': 'middle' }, s, q);
  el('path', { d: 'M' + guess.map(([q, v]) => `${x(q)} ${y(v * Math.exp(half(q)))}`).join('L') + 'L' + guess.slice().reverse().map(([q, v]) => `${x(q)} ${y(v * Math.exp(-half(q)))}`).join('L') + 'Z', fill: '#f47230', opacity: .14 }, s);
  el('line', { x1: x(t), x2: x(t), y1: 8, y2: H - B, stroke: '#14181f', 'stroke-dasharray': '2 3' }, s);
  el('path', { d: 'M' + real.map(([q, v]) => `${x(q)} ${y(v)}`).join('L'), fill: 'none', stroke: '#257de0', 'stroke-width': 2.6 }, s);
  el('path', { d: 'M' + guess.map(([q, v]) => `${x(q)} ${y(v)}`).join('L'), fill: 'none', stroke: '#f47230', 'stroke-width': 2.6, 'stroke-dasharray': '6 4' }, s);
  const e = guess.at(-1), a = meta.history[base][r];
  let ya = y(a) + 4, yb = y(e[1]) + 4; if (Math.abs(ya - yb) < 15) { const m = (ya + yb) / 2, up = ya <= yb ? -8 : 8; ya = m + up; yb = m - up; }
  el('text', { x: x(base) + 8, y: ya, class: 'strong' }, s, '실제'); el('text', { x: x(base) + 8, y: yb, class: 'strong' }, s, '예측');
  const err = (e[1] / a - 1) * 100;
  $('pastText').textContent = `${full(r)}의 ${base}년 말 인구를 ${base - t}년 전에 ${comma(e[1])}명으로 예측했고 실제는 ${comma(a)}명이었습니다. ${Math.abs(err).toFixed(1)}% ${err > 0 ? '많게' : '적게'} 봤습니다. 옅은 띠는 이 모형이 과거에 틀린 폭으로 정한 90% 범위입니다.`;

  [...$('horizon').children].forEach((b) => b.setAttribute('aria-checked', b.textContent === `${horizon}년 뒤`));
  const names = { '한 명씩': '이 시뮬레이터', '코호트 변화율': '코호트 변화율법', '최근 추세': '최근 추세 그대로', '변화 없음': '변화 없음' };
  const rows = Object.keys(names).map((k) => meta.score.find((q) => q.method === k && q.horizon === horizon)), g = $('bars'), GW = Math.max(300, g.clientWidth), max = Math.max(...rows.map((q) => q.mape));
  g.setAttribute('viewBox', `0 0 ${GW} 190`); g.replaceChildren();
  rows.forEach((q, i) => { const w = (q.mape / max) * (GW - 190); el('text', { x: 0, y: 28 + i * 46, class: i ? '' : 'strong' }, g, names[q.method]); el('rect', { x: 120, y: 10 + i * 46, width: w, height: 26, rx: 4, fill: i ? '#b9c2cf' : '#f47230' }, g); el('text', { x: 128 + w, y: 28 + i * 46, class: 'strong' }, g, `${q.mape.toFixed(2)}%`); });
  const [me, cc] = rows;
  $('barText').textContent = `평균 오차는 ${me.mape < cc.mape ? '널리 쓰는 코호트 변화율법보다 작습니다' : '코호트 변화율법이 더 작습니다'}. 가운데 값으로 보면 ${me.median.toFixed(2)}% 대 ${cc.median.toFixed(2)}%로 ${me.median < cc.median ? '역시 작습니다' : '코호트 변화율법이 더 낫습니다'}.`;
}
series = [first]; controls(); draw();
