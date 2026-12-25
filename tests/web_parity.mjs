// 브라우저 엔진(wasm)이 파이썬 실험 엔진과 같은지 확인할 때 쓴다. 입력과 출력은 파일로 주고받는다.
import { readFileSync, writeFileSync } from 'node:fs';
import { Engine } from '../web/engine.js';
const [dir, R, G, years, seed, year0, factor] = [process.argv[2], ...process.argv.slice(3).map(Number)];
const read = (n) => readFileSync(`${dir}/${n}`), names = Engine.MODEL_FIELDS;
const e = await Engine.create(readFileSync(new URL('../web/core.wasm', import.meta.url)), R, G, Object.fromEntries(names.map((n) => [n, read(n)])), read('cum'));
const chunks = [...Array(64).keys()];
e.start({ year: year0, seed, chunks, paired: true });
e.setPolicy({ birth: read('policy_birth'), rules: [{ group: read('rule_group'), from: read('rule_from'), to: read('rule_to'), factor }] });
const t = performance.now();
let out;
for (let y = 0; y < years; y++) out = e.step();
console.log(((performance.now() - t) / years).toFixed(1), 'ms/년');
writeFileSync(`${dir}/out`, new Uint8Array(out.buffer, out.byteOffset, out.byteLength));
