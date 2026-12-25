#include "sim.h"

enum { EV_DIE, EV_MOVE, EV_DEST, EV_BIRTH, EV_SEX, EV_CHILD };

// 난수는 순서대로 뽑지 않고 (사람, 해, 사건)에서 바로 계산한다.
// 그래서 스레드 수와 무관하게 결과가 같고, 정책을 바꿔도 관계없는 사람의 운은 그대로다.
// 출생연도를 섞는 이유: 신생아 열쇠는 32비트 해시라 드물게 겹치는데, 출생연도까지 같아야 같은 운을 갖게 된다.
static inline u32 draw(u32 seed, u32 key, u32 birth, u32 year, u32 event) {
  u64 x = ((u64)key << 32 | (u64)(year * 8 + event) << 8 | birth) ^ (u64)seed * 0x9e3779b97f4a7c15ULL;
  x ^= x >> 33; x *= 0xff51afd7ed558ccdULL;
  x ^= x >> 33; x *= 0xc4ceb9fe1a85ec53ULL;
  return (u32)(x >> 32);
}
u32 sim_draw(u32 s, u32 k, u32 b, u32 y, u32 e) { return draw(s, k, b, y, e); }

// cum: 칸(region*CELLS+sex*AGES+age)별 누적 인원. 전국 번호 순서대로 칸을 채운다.
void sim_init_chunk(Chunk *c, const u64 *cum, u32 regions, u32 year) {
  u32 cell = 0;
  for (u32 i = 0; i < c->n0; i++) {
    u64 id = c->first + (u64)c->stride * i;
    while (cell < regions * CELLS && cum[cell] <= id) cell++;
    u32 r = cell / CELLS, sx = cell % CELLS / AGES, age = cell % AGES;
    u32 s = (year - YEAR0 - age) | sx << 8 | r << 9 | S_ALIVE | S_BORN;
    c->a[i] = s;
    if (c->b) c->b[i] = s;
  }
  c->n = c->n0;
}

// 한 사람의 한 해. 아이가 태어나면 1을 돌려준다.
static inline u32 live(u32 *ps, u32 key, u32 year, u32 seed, u32 regions, const unsigned char *age_group,
                       const Rates *r, Tally *t) {
  u32 s = *ps;
  if (!(s & S_ALIVE)) return 0;
  u32 by = S_BIRTH(s), age = year - 1 - YEAR0 - by, reg = S_REGION(s), sex = S_SEX(s);
  if (age > AGES - 1) age = AGES - 1;
  u32 cell = reg * CELLS + sex * AGES + age, kid = 0;
  if (draw(seed, key, by, year, EV_DIE) < r->die[cell]) {
    *ps = s & ~S_ALIVE;
    t->dead[reg]++;
    return 0;
  }
  // 출산은 이사 전 지역의 출산율을 따르고, 아이는 이사한 뒤의 지역에 등록된다.
  if (r->birth[cell]) kid = draw(seed, key, by, year, EV_BIRTH) < r->birth[cell];
  if (draw(seed, key, by, year, EV_MOVE) < r->move[cell]) {
    u32 row = (age_group[age] * regions + reg) * regions;
    u64 w = (u64)draw(seed, key, by, year, EV_DEST) * regions;
    u32 j = (u32)(w >> 32);
    u32 to = (u32)w < r->alias_p[row + j] ? j : r->alias_j[row + j];
    t->out[reg]++; t->in[to]++;
    reg = to;
    *ps = s = (s & ~S_REGION_MASK) | to << 9;
  }
  if (age < AGES - 1) age++;
  t->pop[reg * CELLS + sex * AGES + age]++;
  return kid;
}

// 1년을 진행한다. 자리가 모자라면 0이 아닌 값을 돌려준다.
int sim_step(Chunk *c, u32 year, u32 seed, u32 regions, u32 groups, const unsigned char *age_group,
             const Rates *ra, const Rates *rb, Tally *ta, Tally *tb) {
  (void)groups;
  u32 n = c->n, m = n;
  for (u32 i = 0; i < n; i++) {
    u32 key = i < c->n0 ? c->first + c->stride * i : c->key[i - c->n0];
    u32 ka = live(&c->a[i], key, year, seed, regions, age_group, ra, ta);
    u32 kb = c->b ? live(&c->b[i], key, year, seed, regions, age_group, rb, tb) : 0;
    if (!(ka | kb)) continue;
    // 같은 엄마가 같은 해에 낳은 아이는 두 세계에서 같은 사람이다. 한쪽에서만 태어나면 그쪽에만 존재한다.
    if (m == c->cap) return 1;
    u32 mb = S_BIRTH(c->a[i] | (c->b ? c->b[i] : 0));
    u32 k = draw(seed, key, mb, year, EV_CHILD);
    u32 sex = draw(seed, k, year - YEAR0, year, EV_SEX) >= 2201170739u;  // 남아 비율 0.5125
    u32 base = (year - YEAR0) | sex << 8;
    c->key[m - c->n0] = k;
    c->mother[m - c->n0] = i;
    c->a[m] = base;
    if (c->b) c->b[m] = base;
    if (ka) {
      u32 r = S_REGION(c->a[i]);
      c->a[m] |= r << 9 | S_ALIVE | S_BORN;
      ta->born[r]++; ta->pop[r * CELLS + sex * AGES]++;
    }
    if (kb) {
      u32 r = S_REGION(c->b[i]);
      c->b[m] |= r << 9 | S_ALIVE | S_BORN;
      tb->born[r]++; tb->pop[r * CELLS + sex * AGES]++;
    }
    m++;
  }
  c->n = m;
  return 0;
}

void sim_diff(const Chunk *c, Diff *d) {
  if (!c->b) return;
  for (u32 i = 0; i < c->n; i++) {
    u32 a = c->a[i], b = c->b[i];
    if (a == b) continue;
    if (!(b & S_BORN)) d->only_a++;
    else if (!(a & S_BORN)) d->only_b++;
    else if ((a ^ b) & S_ALIVE) d->alive_differs++;
    else if (a & S_ALIVE) d->other_region++;
  }
}
