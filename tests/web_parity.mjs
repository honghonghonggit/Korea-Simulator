// 브라우저 엔진(wasm)이 파이썬 실험 엔진과 한 명도 다르지 않은지 확인할 때 쓴다. 입력과 출력은 파일로 주고받는다.
import { readFileSync, writeFileSync } from 'node:fs';
const [dir, R, years, seed, year0] = [process.argv[2], ...process.argv.slice(3).map(Number)];
const { instance } = await WebAssembly.instantiate(readFileSync(new URL('../web/core.wasm', import.meta.url)));
const x = instance.exports, put = (name) => {
  const b = readFileSync(`${dir}/${name}`), p = x.alloc(b.length);
  if (!p) throw new Error('메모리 부족');
  new Uint8Array(x.memory.buffer).set(b, p); return p;
};
const cum = put('cum'), group = put('group'), CELLS = 202, len = R * CELLS + 6 * R;
const people = Number(new BigUint64Array(x.memory.buffer, cum, R * CELLS)[R * CELLS - 1]);
const rates = (w) => { const t = [0, 1, 2, 3, 4, 5, 6].map((i) => put(`${w}${i}`)); const p = x.alloc(28);
  new Uint32Array(x.memory.buffer, p, 7).set(t); return p; };
const ra = rates('a'), rb = rates('b'), out = x.alloc(len * 8);
x.setup(R, seed);
for (let k = 0; k < 64; k++) if (x.add_chunk(k, 64, people, Math.ceil(people * 0.5 / 64) + 1000, cum, year0, 1)) throw new Error('메모리 부족');
const t = performance.now();
for (let y = 1; y <= years; y++) if (x.step(year0 + y, group, ra, rb, out)) throw new Error('자리 부족');
console.log(((performance.now() - t) / years).toFixed(1));
writeFileSync(`${dir}/out`, new Uint8Array(x.memory.buffer, out, len * 8));
