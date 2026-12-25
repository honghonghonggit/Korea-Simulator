// core.wasm을 부르는 얇은 껍데기. 화면의 일꾼과 시험이 함께 쓴다.
const CELLS = 202, AGES = 101, EXTRA = 7, STRIDE = 64;

export class Engine {
  static MODEL = ['die', 'gone', 'arrive', 'birth_level', 'birth_curve', 'flow', 'people', 'pull', 'level', 'band', 'group'];
  static FAMILY = ['couple', 'gap', 'mother', 'marry'];

  // model, family: 이름마다 배열. family가 없으면 모두 혼자 산다
  static async create(wasm, R, G, Y, model, family, cum) {
    const { instance } = await WebAssembly.instantiate(wasm);
    const e = new Engine();
    e.x = instance.exports; e.R = R; e.G = G;
    e.cum = e.put(cum);
    e.people = Number(new BigUint64Array(e.x.memory.buffer, e.cum, R * CELLS)[R * CELLS - 1]);
    const at = Engine.MODEL.map((n) => e.put(model[n]));
    e.group = at[at.length - 1];
    e.model = e.words([R, G, Y, ...at]);
    e.family = family ? e.words(Engine.FAMILY.map((n) => e.put(family[n]))) : 0;
    const small = () => e.alloc(R * CELLS * 4), big = () => e.alloc(G * R * R * 4);
    const base = [...Array(5)].map(small).concat(big(), big()), extra = [small(), big(), big()];
    // 정책이 바꾸는 것은 출산율과 extra뿐이라 이사 표는 두 세계가 함께 쓴다
    const other = [...base]; other[4] = small();
    e.policy = e.alloc(12);
    e.tables = [e.words([...base, ...extra, 0]), e.words([...other, ...extra, e.policy])];
    e.fill = e.words([...other.slice(0, 5), 0, 0, ...extra]);  // 바꾼 세계의 표를 만들 때는 이미 만든 이사 표를 건너뛴다
    e.work = e.alloc(8 * 4 * R);
    e.len = R * CELLS + EXTRA * R;
    e.out = e.alloc(e.len * 8);
    e.diffAt = e.alloc(16);
    e.list = e.alloc(4 * 32);
    e.policyBirth = e.alloc(4 * R);
    e.ruleSpace = e.alloc(8 * (24 + G + 2 * R));
    e.floor = e.alloc(0);  // 여기 뒤는 실행마다 다시 쓴다
    return e;
  }
  alloc(n) { const p = this.x.alloc(n); if (!p) throw new Error('메모리가 부족합니다'); return p; }
  put(bytes) { const b = new Uint8Array(bytes.buffer ?? bytes, bytes.byteOffset ?? 0, bytes.byteLength), p = this.alloc(b.length); new Uint8Array(this.x.memory.buffer).set(b, p); return p; }
  words(v) { const p = this.alloc(4 * v.length); new Uint32Array(this.x.memory.buffer, p, v.length).set(v); return p; }

  start({ year, seed, chunks, grow = 0.3 }) {
    this.x.release(this.floor);
    this.x.setup(this.R, seed);
    this.year0 = this.year = year; this.chunks = chunks; this.grow = grow;
    for (const k of chunks) this.add(k);
  }
  add(k) {
    const spare = Math.ceil(this.people * this.grow / STRIDE) + 2000;
    if (this.x.add_chunk(k, STRIDE, this.people, spare, this.cum, this.year0, 1, this.family)) throw new Error('메모리가 부족합니다');
  }
  // rules: {group, from, to: 0/1 배열, factor}
  setPolicy({ birth, rules }) {
    const m = this.x.memory.buffer, R = this.R, G = this.G, u8 = new Uint8Array(m);
    u8.set(new Uint8Array(birth.buffer, birth.byteOffset, birth.byteLength), this.policyBirth);
    if (rules.length > 8) throw new Error('규칙이 너무 많습니다');
    let p = this.ruleSpace + 24 * 8;
    const v = new DataView(m);
    rules.forEach((r, i) => {
      const at = this.ruleSpace + 24 * i;
      [[r.group, G], [r.from, R], [r.to, R]].forEach(([a, n], j) => { u8.set(a, p); v.setUint32(at + 4 * j, p, true); p += n; });
      v.setFloat64(at + 16, r.factor, true);
    });
    const pol = this.policy;
    v.setUint32(pol, this.policyBirth, true); v.setUint32(pol + 4, rules.length, true); v.setUint32(pol + 8, this.ruleSpace, true);
  }
  // from번째부터 to 앞까지의 묶음을 한 해 진행한다. n은 첫해가 1이다. 확률은 해마다 다르다.
  advance(n, from, to) {
    this.x.tables(this.model, 0, n - 1, this.tables[0], this.work);
    this.x.tables(this.model, this.policy, n - 1, this.fill, this.work);
    if (this.x.step(from, to, this.year0 + n, this.group, this.tables[0], this.tables[1], this.out)) throw new Error('자리가 모자랍니다');
  }
  // 한 해를 진행하고 [기준 세계, 바꾼 세계]의 집계를 이어 붙인 배열을 돌려준다
  step() {
    this.advance(++this.year - this.year0, 0, this.chunks.length);
    return new Uint32Array(this.x.memory.buffer, this.out, this.len * 2);
  }
  diff() { this.x.diff(this.diffAt); return [...new Uint32Array(this.x.memory.buffer, this.diffAt, 4)]; }

  // 한 사람의 일생. 지난 상태는 저장해 두지 않으므로 그 사람이 속한 묶음만 처음부터 다시 돌린다. 같은 난수라 결과가 같다.
  // 해마다 [상태, 배우자의 상태(없으면 0)]와, 자녀마다 [출생연도, 그 세계에 태어났나]를 세계별로 돌려준다.
  replay(k, i) {
    const x = this.x, slot = this.chunks.length, top = this.alloc(0), lives = [[], []], kids = [[], []];
    try {
      this.add(this.chunks[k]);
      const note = () => { for (const w of [0, 1]) { const m = i < x.size(slot) ? x.mate(slot, i) : 0; lives[w].push([x.peek(slot, i, w), m ? x.peek(slot, m - 1, w) : 0]); } };
      note();
      let mothers = new Set();
      const mother = () => { if (i < x.size(slot)) { const m = x.mate(slot, i), her = (x.peek(slot, i, 0) | x.peek(slot, i, 1)) >> 8 & 1 ? i + 1 : m; if (her) mothers.add(her - 1); } };
      mother();
      for (let n = 1; n <= this.year - this.year0; n++) { this.advance(n, slot, slot + 1); note(); mother(); }
      for (const m of mothers) {
        const many = x.kids(slot, m, this.list, 32), at = [...new Uint32Array(x.memory.buffer, this.list, many)];
        for (const j of at) for (const w of [0, 1]) { const s = x.peek(slot, j, w); if (s >> 20 & 1) kids[w].push(1900 + (s & 255)); }
      }
      x.drop();
    } finally { x.release(top); }
    return { lives, kids };
  }
}
export { CELLS, AGES, EXTRA, STRIDE };
