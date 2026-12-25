// 파이썬 실험용 껍데기. 계산은 모두 sim.c에 있고 브라우저도 같은 sim.c를 쓴다.
#include <omp.h>
#include <stdlib.h>
#include <string.h>
#include "sim.h"
#define CHUNKS 64  // 스레드 수와 상관없이 고정해야 결과가 같다

typedef struct { u32 regions, seed, year; int paired; Chunk c[CHUNKS]; } World;

World *w_new(const u64 *cum, u32 regions, u32 year, u32 seed, int paired, double grow) {
  World *w = calloc(1, sizeof *w);
  u64 n = cum[regions * CELLS - 1];
  w->regions = regions; w->seed = seed; w->year = year; w->paired = paired;
  #pragma omp parallel for schedule(dynamic)
  for (int k = 0; k < CHUNKS; k++) {
    Chunk *c = &w->c[k];
    c->first = k; c->stride = CHUNKS; c->n0 = (n + CHUNKS - 1 - k) / CHUNKS; c->cap = c->n0 + (u32)(n * grow / CHUNKS) + 1000;
    c->a = malloc(4ul * c->cap);
    c->b = paired ? malloc(4ul * c->cap) : 0;
    c->mother = malloc(4ul * (c->cap - c->n0));
    c->key = malloc(4ul * (c->cap - c->n0));
    sim_init_chunk(c, cum, regions, year);
  }
  return w;
}
void w_free(World *w) {
  for (int k = 0; k < CHUNKS; k++) { free(w->c[k].a); free(w->c[k].b); free(w->c[k].mother); free(w->c[k].key); }
  free(w);
}
// r[0..9]는 build_tables가 만든 표, r[10]은 정책(없으면 0)
static Rates as_rates(const u32 *const *r) {
  return (Rates){r[0], r[1], r[2], r[3], r[4], r[5], r[6], r[7], r[8], r[9], (const Policy *)r[10]};
}
// out[세계]: pop[regions*CELLS], born, dead, in, out, arrived, gone 순서로 이어 붙인 배열
int w_step(World *w, const unsigned char *group, const u32 *const *ra, const u32 *const *rb, u32 *out) {
  u32 R = w->regions, len = R * CELLS + EXTRA * R, worlds = w->paired ? 2 : 1, bad = 0;
  Rates A = as_rates(ra), B = A;
  if (w->paired) B = as_rates(rb);
  memset(out, 0, 4ul * len * worlds);
  w->year++;
  #pragma omp parallel reduction(| : bad)
  {
    u32 *buf = calloc(2ul * len, 4);
    Tally t[2];
    for (int k = 0; k < 2; k++) {
      u32 *p = buf + (u64)k * len, *q = p + R * CELLS;
      t[k] = (Tally){p, q, q + R, q + 2 * R, q + 3 * R, q + 4 * R, q + 5 * R};
    }
    #pragma omp for schedule(dynamic)
    for (int k = 0; k < CHUNKS; k++) bad |= sim_step(&w->c[k], w->year, w->seed, R, group, &A, &B, &t[0], &t[1]);
    #pragma omp critical
    for (u64 i = 0; i < (u64)len * worlds; i++) out[i] += buf[i];
    free(buf);
  }
  return bad;
}
void w_diff(World *w, u32 *out) {
  Diff d = {0};
  for (int k = 0; k < CHUNKS; k++) sim_diff(&w->c[k], &d);
  memcpy(out, &d, sizeof d);
}
// 상태 전체의 지문. 스레드 수나 기계가 달라도 같아야 한다.
u64 w_hash(World *w) {
  u64 h = 1469598103934665603ULL;
  for (int k = 0; k < CHUNKS; k++) for (u32 i = 0; i < w->c[k].n; i++) {
    h = (h ^ w->c[k].a[i]) * 1099511628211ULL;
    if (w->c[k].b) h = (h ^ w->c[k].b[i]) * 1099511628211ULL;
  }
  return h;
}
// 파이썬에서 표를 만들 때 쓴다. rules는 (묶음, 출발, 도착) 표시와 배율
void w_tables(const Model *m, const Policy *p, u32 *out[TABLES]) {
  double *work = malloc(sizeof(double) * 4 * m->regions);
  build_tables(m, p, out, work);
  free(work);
}
u32 w_trace(World *w, u32 k, u32 i, u32 world_b, u32 start, const unsigned char *group, const u32 *const *r, const u64 *cum, u32 *out) {
  Rates R = as_rates(r);
  return sim_trace(&w->c[k], i, world_b, start, w->year, w->seed, w->regions, group, &R, cum, out);
}
u32 w_peek(World *w, u32 k, u32 i, u32 b) { return i < w->c[k].n ? (b ? w->c[k].b : w->c[k].a)[i] : 0; }
u32 w_size(World *w, u32 k) { return w->c[k].n; }
u64 w_count(World *w) { u64 n = 0; for (int k = 0; k < CHUNKS; k++) n += w->c[k].n; return n; }
void w_threads(int n) { omp_set_num_threads(n); }
