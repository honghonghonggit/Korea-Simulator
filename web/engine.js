// core.wasm을 부르는 얇은 껍데기. 화면의 일꾼과 시험이 함께 쓴다.
const CELLS = 202, AGES = 101, EXTRA = 6, STRIDE = 64;

export class Engine {
  static MODEL_FIELDS = ['die', 'gone', 'arrive', 'birth_level', 'birth_curve', 'flow', 'pull', 'push', 'band', 'group'];

  static async create(wasm, R, G, model, cum) {
    const { instance } = await WebAssembly.instantiate(wasm);
    const e = new Engine();
    e.x = instance.exports; e.R = R; e.G = G;
    e.cum = e.put(cum);
    e.people = Number(new BigUint64Array(e.x.memory.buffer, e.cum, R * CELLS)[R * CELLS - 1]);
    const at = Engine.MODEL_FIELDS.map((n) => e.put(model[n]));
    e.group = at[at.length - 1];
    e.model = e.words([R, G, ...at]);
    const small = () => e.alloc(R * CELLS * 4), big = () => e.alloc(G * R * R * 4);
    const base = [...Array(5)].map(small).concat(big(), big()), extra = [small(), big(), big()];
    // 정책이 바꾸는 것은 출산율과 extra뿐이라 이사 표는 두 세계가 함께 쓴다
    const other = [...base]; other[4] = small();
    e.policy = e.alloc(12);
    e.tables = [e.words([...base, ...extra, 0]), e.words([...other, ...extra, e.policy])];
    e.work = e.alloc(8 * 4 * R);
    e.len = R * CELLS + EXTRA * R;
    e.out = e.alloc(e.len * 8);
    e.life = e.alloc(4 * 256);
    e.diffAt = e.alloc(16);
    e.policyBirth = e.alloc(4 * R);
    e.ruleSpace = e.alloc(8 * (24 + G + 2 * R));
    e.x.tables(e.model, 0, e.tables[0], e.work);
    e.floor = e.alloc(0);  // 여기 뒤는 실행마다 다시 쓴다
    return e;
  }
  alloc(n) { const p = this.x.alloc(n); if (!p) throw new Error('메모리가 부족합니다'); return p; }
  put(bytes) { const b = new Uint8Array(bytes.buffer ?? bytes, bytes.byteOffset ?? 0, bytes.byteLength), p = this.alloc(b.length); new Uint8Array(this.x.memory.buffer).set(b, p); return p; }
  words(v) { const p = this.alloc(4 * v.length); new Uint32Array(this.x.memory.buffer, p, v.length).set(v); return p; }

  start({ year, seed, chunks, paired, grow = 0.3 }) {
    this.x.release(this.floor);
    this.x.setup(this.R, seed);
    this.year0 = this.year = year; this.chunks = chunks;
    for (const k of chunks) if (this.x.add_chunk(k, STRIDE, this.people, Math.ceil(this.people * grow / STRIDE) + 2000, this.cum, year, paired ? 1 : 0)) throw new Error('메모리가 부족합니다');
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
    this.x.tables(this.model, pol, this.tables[1], this.work);
  }
  // 한 해를 진행하고 [기준 세계, 바꾼 세계]의 집계를 이어 붙인 배열을 돌려준다
  step() {
    if (this.x.step(++this.year, this.group, this.tables[0], this.tables[1], this.out)) throw new Error('자리가 모자랍니다');
    return new Uint32Array(this.x.memory.buffer, this.out, this.len * 2);
  }
  diff() { this.x.diff(this.diffAt); return [...new Uint32Array(this.x.memory.buffer, this.diffAt, 4)]; }
  trace(k, i, world) {
    this.x.trace(k, i, world, this.year0, this.year, this.group, this.tables[world], this.cum, this.life);
    return [...new Uint32Array(this.x.memory.buffer, this.life, this.year - this.year0 + 1)];
  }
}
export { CELLS, AGES, EXTRA, STRIDE };
