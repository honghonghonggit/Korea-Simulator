// 브라우저 엔진(wasm)이 파이썬 실험 엔진과 같은지 확인할 때 쓴다. 입력과 출력은 파일로 주고받는다.
import { readFileSync, writeFileSync } from 'node:fs';
import { Engine } from '../web/engine.js';
const [dir, R, G, Y, years, seed, year0, factor] = [process.argv[2], ...process.argv.slice(3).map(Number)];
const read = (n) => readFileSync(`${dir}/${n}`);
const all = (names) => Object.fromEntries(names.map((n) => [n, read(n)]));
const e = await Engine.create(readFileSync(new URL('../web/core.wasm', import.meta.url)), R, G, Y, all(Engine.MODEL), all(Engine.FAMILY), read('cum'));
const chunks = [...Array(64).keys()];
e.start({ year: year0, seed, chunks });
e.setPolicy({ birth: read('policy_birth'), rules: [{ group: read('rule_group'), from: read('rule_from'), to: read('rule_to'), factor }] });
const t = performance.now();
let out;
for (let y = 0; y < years; y++) out = e.step();
console.log(((performance.now() - t) / years).toFixed(1), 'ms/년');
writeFileSync(`${dir}/out`, new Uint8Array(out.buffer, out.byteOffset, out.byteLength));
// 한 사람씩 다시 돌린 일생의 끝이 전체를 돌린 결과와 같은지. 처음부터 있던 사람과 나중에 생긴 사람을 모두 본다.
for (const k of [0, 13, 63]) for (let i = 5; i < e.x.size(k); i += Math.ceil(e.x.size(k) / 12)) {
  const now = [e.x.peek(k, i, 0), e.x.peek(k, i, 1)], { lives } = e.replay(k, i);
  if (lives.some((l) => l.length !== years + 1) || lives[0].at(-1)[0] !== now[0] || lives[1].at(-1)[0] !== now[1]) throw new Error(`일생이 다르다: ${k} ${i}`);
}
