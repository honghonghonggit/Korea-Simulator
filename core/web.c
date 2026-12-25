// 브라우저용 껍데기. 일꾼(Worker)마다 메모리를 따로 갖고 묶음 몇 개씩 맡는다.
// 메모리를 공유하지 않으므로 특별한 서버 설정 없이 정적 호스팅에서 돈다.
#include "sim.h"
#define API(name) __attribute__((export_name(#name))) name
#define MAX_CHUNKS 64

extern unsigned char __heap_base;
static u32 top;
static Chunk chunks[MAX_CHUNKS];
static u32 count, regions, seed;


u32 API(alloc)(u32 bytes) {
  if (!top) top = (u32)&__heap_base;
  u32 p = (top + 15) & ~15u, end = p + bytes, have = __builtin_wasm_memory_size(0) << 16;
  if (end < p) return 0;
  if (end > have && __builtin_wasm_memory_grow(0, (end - have + 65535) >> 16) == (unsigned long)-1) return 0;
  top = end;
  return p;
}
void API(release)(u32 p) { top = p; }  // 다시 시작할 때 이전 실행의 자리를 되돌려 쓴다
void API(setup)(u32 r, u32 s) { regions = r; seed = s; count = 0; }
int API(add_chunk)(u32 index, u32 stride, u32 people, u32 extra, const u64 *cum, u32 year, int paired) {
  Chunk *c = &chunks[count];
  c->first = index; c->stride = stride; c->n0 = (people + stride - 1 - index) / stride; c->cap = c->n0 + extra;
  c->a = (u32 *)alloc(4 * c->cap);
  c->b = paired ? (u32 *)alloc(4 * c->cap) : 0;
  c->mother = (u32 *)alloc(4 * extra);
  c->key = (u32 *)alloc(4 * extra);
  if (!c->a || !c->mother || !c->key || (paired && !c->b)) return 1;
  sim_init_chunk(c, cum, regions, year);
  count++;
  return 0;
}
// ra, rb: 표 열 개와 정책의 주소. out: 세계마다 pop, born, dead, in, out, arrived, gone을 이어 붙인 자리
int API(step)(u32 year, const unsigned char *group, const Rates *ra, const Rates *rb, u32 *out) {
  u32 len = regions * CELLS + EXTRA * regions;
  for (u32 i = 0; i < len * 2; i++) out[i] = 0;
  Tally t[2];
  for (u32 k = 0; k < 2; k++) {
    u32 *p = out + k * len, *q = p + regions * CELLS;
    t[k] = (Tally){p, q, q + regions, q + 2 * regions, q + 3 * regions, q + 4 * regions, q + 5 * regions};
  }
  for (u32 k = 0; k < count; k++)
    if (sim_step(&chunks[k], year, seed, regions, group, ra, rb, &t[0], &t[1])) return 1;
  return 0;
}
void API(diff)(Diff *d) { *d = (Diff){0}; for (u32 k = 0; k < count; k++) sim_diff(&chunks[k], d); }
// 한 사람의 현재 상태를 읽는다. world 0은 기준, 1은 바꾼 세계.
u32 API(peek)(u32 k, u32 i, u32 world) { return k < count && i < chunks[k].n ? (world ? chunks[k].b : chunks[k].a)[i] : 0; }
u32 API(size)(u32 k) { return k < count ? chunks[k].n : 0; }
u32 API(mother)(u32 k, u32 i) { return i < chunks[k].n0 ? 0xffffffffu : chunks[k].mother[i - chunks[k].n0]; }
void API(tables)(const Model *m, const Policy *p, u32 **out, double *work) { build_tables(m, p, out, work); }
u32 API(trace)(u32 k, u32 i, u32 world_b, u32 start, u32 end, const unsigned char *group, const Rates *r, const u64 *cum, u32 *out) {
  return sim_trace(&chunks[k], i, world_b, start, end, seed, regions, group, r, cum, out);
}
