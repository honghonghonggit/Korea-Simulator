#include "sim.h"

enum { EV_DIE, EV_MOVE, EV_DEST, EV_BIRTH, EV_SEX, EV_CHILD, EV_ARRIVE };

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

enum { KID = 1, ARRIVAL = 2 };

// 한 사람의 한 해. 이 사람 옆에 새로 생길 사람을 비트로 돌려준다(KID 아이, ARRIVAL 새로 등록된 또래).
// 새로 등록된 사람은 이사 전 지역(*from)에 나타난다.
static inline u32 live(u32 *ps, u32 key, u32 year, u32 seed, u32 regions, const unsigned char *group,
                       const Rates *r, Tally *t, u32 *from) {
  u32 s = *ps;
  if (!(s & S_ALIVE)) return 0;
  u32 by = S_BIRTH(s), age = year - 1 - YEAR0 - by, reg = S_REGION(s), sex = S_SEX(s);
  if (age > AGES - 1) age = AGES - 1;
  u32 who = sex * AGES + age, cell = reg * CELLS + who, made = 0;
  u32 fate = draw(seed, key, by, year, EV_DIE);
  if (fate < r->left[cell]) {
    *ps = s & ~S_ALIVE;
    (fate < r->die[cell] ? t->dead : t->gone)[reg]++;
    return 0;
  }
  *from = reg;
  // 출산은 이사 전 지역의 출산율을 따르고, 아이는 이사한 뒤의 지역에 등록된다.
  if (r->birth[cell] && draw(seed, key, by, year, EV_BIRTH) < r->birth[cell]) made |= KID;
  if (r->arrive[cell] && draw(seed, key, by, year, EV_ARRIVE) < r->arrive[cell]) made |= ARRIVAL;
  if (draw(seed, key, by, year, EV_MOVE) < r->move[cell]) {
    u32 row = (group[who] * regions + reg) * regions;
    u64 w = (u64)draw(seed, key, by, year, EV_DEST) * regions;
    u32 j = (u32)(w >> 32);
    u32 to = (u32)w < r->alias_p[row + j] ? j : r->alias_j[row + j];
    t->out[reg]++; t->in[to]++;
    reg = to;
    *ps = s = (s & ~S_REGION_MASK) | to << 9;
  }
  if (age < AGES - 1) age++;
  t->pop[reg * CELLS + sex * AGES + age]++;
  return made;
}

static inline void place(u32 *slot, u32 base, u32 reg, u32 age, Tally *t) {
  *slot = base | reg << 9 | S_ALIVE | S_BORN;
  t->pop[reg * CELLS + S_SEX(base) * AGES + (age < AGES - 1 ? age : AGES - 1)]++;
}

// 1년을 진행한다. 자리가 모자라면 0이 아닌 값을 돌려준다.
int sim_step(Chunk *c, u32 year, u32 seed, u32 regions, const unsigned char *group,
             const Rates *ra, const Rates *rb, Tally *ta, Tally *tb) {
  u32 n = c->n, m = n;
  for (u32 i = 0; i < n; i++) {
    u32 key = i < c->n0 ? c->first + c->stride * i : c->key[i - c->n0], fa = 0, fb = 0;
    u32 ka = live(&c->a[i], key, year, seed, regions, group, ra, ta, &fa);
    u32 kb = c->b ? live(&c->b[i], key, year, seed, regions, group, rb, tb, &fb) : 0;
    if (!(ka | kb)) continue;
    if (m + 2 > c->cap) return 1;
    u32 mine = c->a[i] | (c->b ? c->b[i] : 0), by = S_BIRTH(mine);
    // 같은 엄마가 같은 해에 낳은 아이는 두 세계에서 같은 사람이다. 한쪽에서만 태어나면 그쪽에만 존재한다.
    for (u32 kind = KID; kind <= ARRIVAL; kind++) {
      if (!((ka | kb) & kind)) continue;
      u32 born = kind == KID ? year - YEAR0 : by, age = year - YEAR0 - born;
      u32 k = draw(seed, key, by, year, EV_CHILD) ^ (kind == KID ? 0 : 0x5bd1e995u);
      u32 sex = kind == KID ? draw(seed, k, born, year, EV_SEX) >= 2201170739u : S_SEX(mine);  // 남아 비율 0.5125
      u32 base = born | sex << 8;
      c->key[m - c->n0] = k;
      c->mother[m - c->n0] = i | (kind == KID ? 0 : 1u << 31);
      c->a[m] = base;
      if (c->b) c->b[m] = base;
      if (ka & kind) {
        u32 r = kind == KID ? S_REGION(c->a[i]) : fa;
        (kind == KID ? ta->born : ta->arrived)[r]++;
        place(&c->a[m], base, r, age, ta);
      }
      if (kb & kind) {
        u32 r = kind == KID ? S_REGION(c->b[i]) : fb;
        (kind == KID ? tb->born : tb->arrived)[r]++;
        place(&c->b[m], base, r, age, tb);
      }
      m++;
    }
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
