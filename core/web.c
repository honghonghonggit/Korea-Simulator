// 브라우저용 껍데기. 일꾼(Worker)마다 메모리를 따로 갖고 묶음 몇 개씩 맡는다.
// 메모리를 공유하지 않으므로 특별한 서버 설정 없이 정적 호스팅에서 돈다.
#include "sim.h"
#define API(name) __attribute__((export_name(#name))) name
#define MAX_CHUNKS 65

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
static const u64 *cum;
static const Family *family;
static u32 *work, room;
// family가 0이면 모두 혼자 산다. 다시 돌려 볼 묶음은 run이 끝난 뒤 하나 더 붙였다가 drop으로 뗀다.
int API(add_chunk)(u32 index, u32 stride, u32 people, u32 extra, const u64 *cumulative, u32 year, int paired, const Family *f) {
  if (count == MAX_CHUNKS) return 1;
  Chunk *c = &chunks[count];
  cum = cumulative; family = f;
  c->first = index; c->stride = stride; c->n0 = (people + stride - 1 - index) / stride; c->cap = c->n0 + extra;
  if (!count) { room = c->cap + 1; work = (u32 *)alloc(16 * room); }  // 첫 묶음보다 큰 묶음은 없다
  u32 **part[] = {&c->a, &c->mom, &c->mate, &c->kid, &c->b};
  for (u32 k = 0; k < 4u + (paired != 0); k++) if (!(*part[k] = (u32 *)alloc(4 * c->cap))) return 1;
  if (!paired) c->b = 0;
  c->key = (u32 *)alloc(4 * extra);
  if (!work || !c->key) return 1;
  sim_init_chunk(c, cum, regions, year);
  if (f) sim_link(c, cum, regions, year, seed, f, (unsigned char *)work);
  count++;
  return 0;
}
void API(drop)(void) { count--; }
// from번째부터 to 앞까지의 묶음을 1년 진행한다. ra, rb: 표 열 개와 정책의 주소. out: 세계마다 pop과 EXTRA개 항목을 이어 붙인 자리
int API(step)(u32 from, u32 to, u32 year, const unsigned char *group, const Rates *ra, const Rates *rb, u32 *out) {
  u32 len = regions * CELLS + EXTRA * regions, R = regions;
  for (u32 i = 0; i < len * 2; i++) out[i] = 0;
  Tally t[2];
  for (u32 k = 0; k < 2; k++) {
    u32 *p = out + k * len, *q = p + R * CELLS;
    t[k] = (Tally){p, q, q + R, q + 2 * R, q + 3 * R, q + 4 * R, q + 5 * R, q + 6 * R, 0, 0};
  }
  for (u32 k = from; k < to; k++)
    if (sim_step(&chunks[k], year, seed, R, group, family, ra, rb, &t[0], &t[1], work)) return 1;
  return 0;
}
void API(diff)(Diff *d) { *d = (Diff){0}; for (u32 k = 0; k < count; k++) sim_diff(&chunks[k], d); }
// 한 사람의 현재 상태를 읽는다. world 0은 기준, 1은 바꾼 세계.
u32 API(peek)(u32 k, u32 i, u32 world) { return k < count && i < chunks[k].n ? (world ? chunks[k].b : chunks[k].a)[i] : 0; }
u32 API(size)(u32 k) { return k < count ? chunks[k].n : 0; }
// 배우자의 칸 번호+1
u32 API(mate)(u32 k, u32 i) { return chunks[k].mate[i]; }
// 이 여성이 엄마인 사람들의 칸 번호를 적고 몇 명인지 돌려준다
u32 API(kids)(u32 k, u32 i, u32 *out, u32 most) {
  u32 n = 0;
  for (u32 j = 0; j < chunks[k].n && n < most; j++) if (chunks[k].mom[j] == i + 1) out[n++] = j;
  return n;
}
void API(tables)(const Model *m, const Policy *p, u32 year, u32 **out, double *work) { build_tables(m, p, year, out, work); }
