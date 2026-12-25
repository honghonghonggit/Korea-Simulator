// 파이썬 실험용 껍데기. 계산은 모두 sim.c에 있고 브라우저도 같은 sim.c를 쓴다.
#include <omp.h>
#include <stdlib.h>
#include <string.h>
#include "sim.h"
#define CHUNKS 64  // 스레드 수와 상관없이 고정해야 결과가 같다

typedef struct { u32 regions, seed, year; int paired; const Family *family; Chunk c[CHUNKS]; } World;

World *w_new(const u64 *cum, u32 regions, u32 year, u32 seed, int paired, double grow, const Family *f) {
  World *w = calloc(1, sizeof *w);
  u64 n = cum[regions * CELLS - 1];
  w->regions = regions; w->seed = seed; w->year = year; w->paired = paired; w->family = f;
  #pragma omp parallel for schedule(dynamic)
  for (int k = 0; k < CHUNKS; k++) {
    Chunk *c = &w->c[k];
    c->first = k; c->stride = CHUNKS; c->n0 = (n + CHUNKS - 1 - k) / CHUNKS; c->cap = c->n0 + (u32)(n * grow / CHUNKS) + 1000;
    c->a = malloc(4ul * c->cap);
    c->b = paired ? malloc(4ul * c->cap) : 0;
    c->mom = calloc(c->cap, 4); c->mate = calloc(c->cap, 4); c->kid = calloc(c->cap, 4);
    c->key = malloc(4ul * (c->cap - c->n0));
    sim_init_chunk(c, cum, regions, year);
    if (f) {
      unsigned char *count = malloc(c->n0);
      sim_link(c, cum, regions, year, seed, f, count);
      free(count);
    }
  }
  return w;
}
static void drop(Chunk *c) { free(c->a); free(c->b); free(c->mom); free(c->mate); free(c->kid); free(c->key); }
void w_free(World *w) {
  for (int k = 0; k < CHUNKS; k++) drop(&w->c[k]);
  free(w);
}
static u32 *copy(const u32 *from, u64 n, u64 cap) { u32 *p = malloc(4 * cap); if (from) memcpy(p, from, 4 * n); return p; }
// 같은 해를 여러 번 다시 돌려 볼 때 쓴다
World *w_copy(const World *w) {
  World *v = malloc(sizeof *v);
  *v = *w;
  #pragma omp parallel for schedule(dynamic)
  for (int k = 0; k < CHUNKS; k++) {
    Chunk *c = &v->c[k];
    c->a = copy(c->a, c->n, c->cap); if (c->b) c->b = copy(c->b, c->n, c->cap);
    c->mom = copy(c->mom, c->n, c->cap); c->mate = copy(c->mate, c->n, c->cap); c->kid = copy(c->kid, c->n, c->cap);
    c->key = copy(c->key, c->n - c->n0, c->cap - c->n0);
  }
  return v;
}
// r[0..9]는 build_tables가 만든 표, r[10]은 정책(없으면 0)
static Rates as_rates(const u32 *const *r) {
  return (Rates){r[0], r[1], r[2], r[3], r[4], r[5], r[6], r[7], r[8], r[9], (const Policy *)r[10]};
}
// out[세계]: pop[regions*CELLS], born, dead, in, out, arrived, gone, alone 순서로 이어 붙인 배열
// who가 0이 아니면 뒤에 lead, went를 더 붙인다(확률을 맞출 때)
int w_step(World *w, const unsigned char *group, const u32 *const *ra, const u32 *const *rb, u32 *out, int who) {
  u32 R = w->regions, len = R * CELLS + EXTRA * R + (who ? 2 * R * CELLS : 0), worlds = w->paired ? 2 : 1, bad = 0;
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
      t[k] = (Tally){p, q, q + R, q + 2 * R, q + 3 * R, q + 4 * R, q + 5 * R, q + 6 * R, who ? q + 7 * R : 0, who ? q + 7 * R + R * CELLS : 0};
    }
    u32 *work = 0; u64 room = 0;
    #pragma omp for schedule(dynamic)
    for (int k = 0; k < CHUNKS; k++) {
      if (w->c[k].cap > room) { free(work); room = w->c[k].cap; work = malloc(16 * room); }
      bad |= sim_step(&w->c[k], w->year, w->seed, R, group, w->family, &A, &B, &t[0], &t[1], work);
    }
    free(work);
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
void w_tables(const Model *m, const Policy *p, u32 year, u32 *out[TABLES]) {
  double *work = malloc(sizeof(double) * 4 * m->regions);
  build_tables(m, p, year, out, work);
  free(work);
}
u32 w_peek(World *w, u32 k, u32 i, u32 b) { return i < w->c[k].n ? (b ? w->c[k].b : w->c[k].a)[i] : 0; }
// 가족 칸 번호+1. what: 0 엄마, 1 배우자
u32 w_kin(World *w, u32 k, u32 i, u32 what) { return (what ? w->c[k].mate : w->c[k].mom)[i]; }
// 여성의 나이별 인원과 그중 배우자가 살아 있는 사람. out[2][AGES]
void w_partnered(World *w, u32 year, u64 *out) {
  for (int k = 0; k < CHUNKS; k++) for (u32 i = 0; i < w->c[k].n; i++) {
    const Chunk *c = &w->c[k];
    u32 s = c->a[i], age = year - YEAR0 - S_BIRTH(s);
    if (!(s & S_ALIVE) || !S_SEX(s)) continue;
    if (age > AGES - 1) age = AGES - 1;
    out[AGES + age]++;
    out[age] += c->mate[i] && c->a[c->mate[i] - 1] & S_ALIVE;
  }
}
// 아무 일도 없이 지금의 노인만 센다. out: alone[regions]
void w_elders(World *w, u32 *out) {
  for (int k = 0; k < CHUNKS; k++) {
    Tally t = {.alone = out};
    sim_elders(&w->c[k], w->c[k].a, w->c[k].n, w->year - YEAR0, &t);
  }
}
u32 w_size(World *w, u32 k) { return w->c[k].n; }
u64 w_count(World *w) { u64 n = 0; for (int k = 0; k < CHUNKS; k++) n += w->c[k].n; return n; }
void w_threads(int n) { omp_set_num_threads(n); }
