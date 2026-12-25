// 일꾼 하나가 전체 64묶음 중 몇 개를 맡는다. 일꾼끼리는 주고받지 않고, 해마다 집계만 화면에 보낸다.
import { Engine, CELLS, AGES, EXTRA } from './engine.js';

let engine, run = 0, meta;
const pause = () => new Promise((r) => setTimeout(r));

self.onmessage = async ({ data }) => {
  try {
    if (data.type === 'init') {
      meta = data.meta;
      const at = (n) => { const [o, len, kind] = meta.arrays[n]; return new ({ float32: Float32Array, uint32: Uint32Array, uint16: Uint16Array, uint8: Uint8Array })[kind](data.model, o, len); };
      const pop = at('pop'), cum = new BigUint64Array(pop.length);
      let sum = 0n;
      pop.forEach((v, i) => { cum[i] = sum += BigInt(v); });
      const model = Object.fromEntries(Engine.MODEL_FIELDS.map((n) => [n, at(n)]));
      model.flow = Uint32Array.from(model.flow);
      engine = await Engine.create(data.wasm, meta.R, meta.G, model, cum);
      self.postMessage({ type: 'ready' });
    } else if (data.type === 'run') {
      const id = run = data.id;
      engine.start({ year: meta.base, seed: data.seed, chunks: data.chunks, paired: true });
      engine.setPolicy(data.policy);
      for (let y = 1; y <= data.years; y++) {
        await pause();  // 정책이 또 바뀌었으면 하던 계산을 버린다
        if (run !== id) return;
        self.postMessage({ type: 'year', id, year: meta.base + y, ...summary(engine.step()), diff: engine.diff() });
      }
    } else if (data.type === 'pick') {
      self.postMessage({ type: 'picked', id: data.id, person: pick(data) });
    }
  } catch (e) {
    self.postMessage({ type: 'error', message: e.message });
  }
};

// 세계 둘의 지역별 [총인구, 0~14세, 65세 이상, 태어남, 숨짐, 들어옴, 나감]과 전국 [성, 나이] 인구
function summary(out) {
  const R = meta.R, region = new Float64Array(2 * R * 7), ages = new Float64Array(2 * CELLS);
  for (let w = 0; w < 2; w++) {
    const o = w * (R * CELLS + EXTRA * R);
    for (let r = 0; r < R; r++) {
      const q = (w * R + r) * 7;
      for (let c = 0; c < CELLS; c++) {
        const n = out[o + r * CELLS + c], a = c % AGES;
        ages[w * CELLS + c] += n; region[q] += n;
        if (a < 15) region[q + 1] += n; else if (a > 64) region[q + 2] += n;
      }
      for (let k = 0; k < 4; k++) region[q + 3 + k] = out[o + R * CELLS + k * R + r];
    }
  }
  return { region, ages };
}

const ALIVE = 1 << 19, BORN = 1 << 20;
// 조건에 맞는 사람을 아무 데서나 찾기 시작해 처음 만나는 한 명을 고른다
function pick({ kind, region }) {
  const x = engine.x, regionOf = (s) => (s >> 9) & 1023;
  const n = engine.chunks.length, k0 = Math.floor(Math.random() * n);
  for (let j = 0; j < n; j++) {
    const k = (k0 + j) % n, size = x.size(k), from = Math.floor(Math.random() * size);
    for (let q = 0; q < size; q++) {
      const i = (from + q) % size, a = x.peek(k, i, 0), b = x.peek(k, i, 1);
      let ok;
      if (kind === 'moved') ok = a & b & ALIVE && regionOf(a) !== regionOf(b);
      else if (kind === 'born') ok = b & ALIVE && !(a & BORN);
      else if (kind === 'unborn') ok = a & ALIVE && !(b & BORN);
      else ok = (a & ALIVE) && engine.year - 1900 - (a & 255) < 60;
      if (!ok) continue;
      const lives = [engine.trace(k, i, 0), engine.trace(k, i, 1)];
      if (region != null && kind === 'any' && regionOf(lives[0].find((s) => s) || 0) !== region) continue;
      return { chunk: engine.chunks[k], index: i, lives };
    }
  }
  return null;
}
