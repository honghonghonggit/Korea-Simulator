#include "sim.h"

enum { EV_DIE, EV_MOVE, EV_DEST, EV_BIRTH, EV_SEX, EV_CHILD, EV_ARRIVE, EV_KEEP, EV_EXTRA, EV_EXTRA_DEST, EV_MARRY, EV_LINK };

// 난수는 순서대로 뽑지 않고 (사람, 해, 사건)에서 바로 계산한다.
// 그래서 스레드 수와 무관하게 결과가 같고, 정책을 바꿔도 관계없는 사람의 운은 그대로다.
// 출생연도를 섞는 이유: 신생아 열쇠는 32비트 해시라 드물게 겹치는데, 출생연도까지 같아야 같은 운을 갖게 된다.
static inline u32 draw(u32 seed, u32 key, u32 birth, u32 year, u32 event) {
  u64 x = ((u64)key << 32 | (u64)(year * 16 + event) << 8 | birth) ^ (u64)seed * 0x9e3779b97f4a7c15ULL;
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

static inline u32 pick(const u32 *cut, const u32 *other, u32 n, u32 u) {
  u64 w = (u64)u * n;
  u32 j = (u32)(w >> 32);
  return (u32)w < cut[j] ? j : other[j];
}

// 두 세계가 함께 쓰는 가족 줄을 따라가며, 그 세계에 살아 있는 가장 어린 미성년 아이를 찾는다.
static inline u32 youngest(const Chunk *c, const u32 *s, u32 w, u32 now) {
  for (u32 k = c->kid[w]; k; k = c->kid[k - 1]) {
    u32 x = s[k - 1];
    if (now - S_BIRTH(x) >= MINOR) return 0;
    if (x & S_ALIVE) return k;
  }
  return 0;
}

// 이 사람의 이사를 누가 정하나. 함께 사는 가족(부부와 미성년 자녀)은 같은 확률과 같은 난수로 함께 움직인다.
// 아이가 있으면 막내가 정한다: 아이의 이사율은 통계에 그대로 있고, 그 이사는 곧 아이를 둔 가족의 이사이기 때문이다.
// 난수는 집안의 여성(*home) 것을 쓴다. 막내의 것을 쓰면 정책으로 아이가 하나 더 생긴 집의 운이 통째로 바뀌어,
// 확률은 거의 그대로인데도 온 가족이 다른 곳에 살게 된다.
static inline u32 leader(const Chunk *c, const u32 *s, u32 i, u32 now, u32 *home) {
  u32 me = s[i], w = i;
  *home = i;
  if (now - S_BIRTH(me) < MINOR) {
    if (!c->mom[i]) return i;
    w = c->mom[i] - 1;
    if (!(s[w] & S_ALIVE) && !(c->mate[w] && s[c->mate[w] - 1] & S_ALIVE)) return i;  // 부모가 모두 없다
  } else if (!S_SEX(me)) {
    if (!c->mate[i]) return i;
    w = c->mate[i] - 1;
  }
  u32 k = youngest(c, s, w, now);
  if (!k && !(s[w] & S_ALIVE)) return i;
  *home = w;
  return k ? k - 1 : w;
}

static inline u32 key_of(const Chunk *c, u32 i) { return i < c->n0 ? c->first + c->stride * i : c->key[i - c->n0]; }

// 정책 전의 이사: 한 해 뒤에 사는 곳. s는 확률을 정하는 사람의 상태, key와 by는 난수를 정하는 사람의 열쇠와 출생연도다.
static inline u32 plain_move(u32 s, u32 key, u32 by, u32 year, u32 seed, u32 regions, const unsigned char *group, const Rates *r) {
  u32 age = year - 1 - YEAR0 - S_BIRTH(s), reg = S_REGION(s);
  if (age > AGES - 1) age = AGES - 1;
  u32 who = S_SEX(s) * AGES + age, row = (group[who] * regions + reg) * regions;
  if (draw(seed, key, by, year, EV_MOVE) >= r->move[reg * CELLS + who]) return reg;
  return pick(r->alias_p + row, r->alias_j + row, regions, draw(seed, key, by, year, EV_DEST));
}

// 정책이 있어도 원래의 이사와 행선지(to)는 같은 난수로 정하고, 정책이 건드린 이사만 취소하거나 더한다.
// 행선지 표를 통째로 바꾸면 정책과 관계없는 사람의 행선지까지 우연히 달라진다.
static inline u32 policy_move(u32 to, u32 s, u32 key, u32 by, u32 year, u32 seed, u32 regions, const unsigned char *group, const Rates *r) {
  u32 age = year - 1 - YEAR0 - S_BIRTH(s), reg = S_REGION(s);
  if (age > AGES - 1) age = AGES - 1;
  u32 who = S_SEX(s) * AGES + age, cell = reg * CELLS + who, row = (group[who] * regions + reg) * regions;
  if (to != reg) {
    double f = policy_factor(r->policy, group[who], reg, to);
    if (f < 1 && draw(seed, key, by, year, EV_KEEP) >= f * 4294967296.0) to = reg;
  }
  if (to == reg && r->extra[cell] && draw(seed, key, by, year, EV_EXTRA) < r->extra[cell])
    to = pick(r->extra_p + row, r->extra_j + row, regions, draw(seed, key, by, year, EV_EXTRA_DEST));
  return to;
}

// 기준 세계에서 이미 계산한 값. 바꾼 세계에서도 상태가 같은 사람은 다시 계산하지 않고 물려받는다(대부분이 그렇다).
typedef struct { u32 fate, home, state, to; } Same;

// 한 사람의 한 해. 다음 상태를 *next에 적고, 옆에 새로 생길 사람을 비트로 돌려준다(KID 아이, ARRIVAL 새로 등록된 또래).
static inline u32 live(const Chunk *c, const u32 *state, u32 i, u32 key, u32 year, u32 seed, u32 regions,
                       const unsigned char *group, const Rates *r, Tally *t, u32 *next, Same *same, int known) {
  u32 s = state[i];
  *next = s;
  if (!(s & S_ALIVE)) return 0;
  u32 by = S_BIRTH(s), age = year - 1 - YEAR0 - by, reg = S_REGION(s), sex = S_SEX(s);
  if (age > AGES - 1) age = AGES - 1;
  u32 cell = reg * CELLS + sex * AGES + age, made = 0;
  u32 fate = known ? same->fate : draw(seed, key, by, year, EV_DIE);
  same->fate = fate;
  if (fate < r->left[cell]) {
    *next = s & ~S_ALIVE;
    (fate < r->die[cell] ? t->dead : t->gone)[reg]++;
    return 0;
  }
  // 출산은 이사 전 지역의 출산율을 따르고, 아이는 이사한 뒤의 지역에 등록된다.
  if (r->birth[cell] && draw(seed, key, by, year, EV_BIRTH) < r->birth[cell]) made |= KID;
  if (r->arrive[cell] && draw(seed, key, by, year, EV_ARRIVE) < r->arrive[cell]) made |= ARRIVAL;
  u32 home, j = leader(c, state, i, year - 1 - YEAR0, &home);
  u32 boss = state[j], luck = home == i ? key : key_of(c, home), when = S_BIRTH(state[home]), to;
  if (known && home == same->home && boss == same->state) to = same->to;
  else to = plain_move(boss, luck, when, year, seed, regions, group, r);
  *same = (Same){fate, home, boss, to};
  if (r->policy) to = policy_move(to, boss, luck, when, year, seed, regions, group, r);
  if (t->lead) { t->lead[cell] += j == i; t->went[cell] += to != reg; }
  if (to != reg) {
    t->out[reg]++; t->in[to]++;
    reg = to;
    *next = (s & ~S_REGION_MASK) | to << 9;
  }
  if (age < AGES - 1) age++;
  t->pop[reg * CELLS + sex * AGES + age]++;
  return made;
}

static inline void place(u32 *slot, u32 base, u32 reg, u32 age, Tally *t) {
  *slot = base | reg << 9 | S_ALIVE | S_BORN;
  t->pop[reg * CELLS + S_SEX(base) * AGES + (age < AGES - 1 ? age : AGES - 1)]++;
}

// 배우자 없는 여성 가운데 올해 아이를 낳았거나 결혼할 차례인 사람에게 같은 지역의 짝을 찾아 준다.
// 짝은 기준 세계에서 정하고 바꾼 세계도 그대로 쓴다. 두 세계에서 따로 고르면 한 명의 이사가 모든 사람의 결혼을 흔든다.
static void marry(Chunk *c, u32 n, u32 year, u32 seed, u32 regions, const Family *f, const u32 *made, u32 *list) {
  u32 off[1025] = {0}, now = year - YEAR0;
  #define SINGLE(i) (!c->mate[i] || !(c->a[c->mate[i] - 1] & S_ALIVE))
  #define BACHELOR(i) ((c->a[i] & S_ALIVE) && !S_SEX(c->a[i]) && now - S_BIRTH(c->a[i]) - 20 < 40 && SINGLE(i))
  for (u32 i = 0; i < n; i++) if (BACHELOR(i)) off[S_REGION(c->a[i]) + 1]++;
  for (u32 r = 0; r < regions; r++) off[r + 1] += off[r];
  for (u32 i = n; i-- > 0;) if (BACHELOR(i)) list[--off[S_REGION(c->a[i]) + 1]] = i;
  // 이제 off[r+1]이 지역 r의 시작이고 off[r+2]가 끝이다(마지막 지역의 끝은 따로 둔다)
  u32 total = 0;
  for (u32 i = 0; i < n; i++) total += BACHELOR(i);
  for (u32 i = 0; i < n; i++) {
    u32 s = c->a[i], age = now - S_BIRTH(s);
    if (!(s & S_ALIVE) || !S_SEX(s) || age - 20 >= 40 || !SINGLE(i)) continue;
    u32 key = key_of(c, i), by = S_BIRTH(s), r = S_REGION(s);
    if (!(made[i] & KID) && draw(seed, key, by, year, EV_MARRY) >= fix(f->marry[age])) continue;
    u32 lo = off[r + 1], many = (r + 1 < regions ? off[r + 2] : total) - lo;
    for (u32 q = 0; q < 24 && many; q++) {
      u32 j = list[lo + (u32)((u64)draw(seed, key, by, 100 + q, EV_LINK) * many >> 32)];
      int gap = (int)by - (int)S_BIRTH(c->a[j]);
      if (gap < (q < 12 ? -2 : -5) || gap > (q < 12 ? 6 : 12) || !SINGLE(j)) continue;
      c->mate[i] = j + 1; c->mate[j] = i + 1;
      break;
    }
  }
}

// 배우자와 함께 살지 않는 65세 이상을 센다.
void sim_elders(const Chunk *c, const u32 *s, u32 n, u32 now, Tally *t) {
  for (u32 i = 0; i < n; i++)
    if (s[i] & S_ALIVE && now - S_BIRTH(s[i]) >= 65 && !(c->mate[i] && s[c->mate[i] - 1] & S_ALIVE)) t->alone[S_REGION(s[i])]++;
}

// 1년을 진행한다. 자리가 모자라면 0이 아닌 값을 돌려준다.
// 가족은 서로의 올해 상태를 보고 움직이므로, 다음 상태를 모두 계산한 뒤에 한꺼번에 바꾼다.
int sim_step(Chunk *c, u32 year, u32 seed, u32 regions, const unsigned char *group, const Family *f,
             const Rates *ra, const Rates *rb, Tally *ta, Tally *tb, u32 *work) {
  u32 n = c->n, m = n, *na = work, *nb = work + c->cap, *made = work + 2 * (u64)c->cap, *more = work + 3 * (u64)c->cap;
  for (u32 i = 0; i < n; i++) {
    u32 key = key_of(c, i);
    Same same;
    made[i] = live(c, c->a, i, key, year, seed, regions, group, ra, ta, &na[i], &same, 0);
    if (c->b) made[i] |= live(c, c->b, i, key, year, seed, regions, group, rb, tb, &nb[i], &same, c->a[i] == c->b[i]) << 2;
  }
  for (u32 i = 0; i < n; i++) {
    if (!made[i]) continue;
    if (m + 2 > c->cap) return 1;
    u32 mine = c->a[i] | (c->b ? c->b[i] : 0), by = S_BIRTH(mine), key = key_of(c, i);
    // 같은 엄마가 같은 해에 낳은 아이는 두 세계에서 같은 사람이다. 한쪽에서만 태어나면 그쪽에만 존재한다.
    for (u32 kind = KID; kind <= ARRIVAL; kind++) {
      if (!((made[i] | made[i] >> 2) & kind)) continue;
      u32 born = kind == KID ? year - YEAR0 : by, age = year - YEAR0 - born;
      u32 k = draw(seed, key, by, year, EV_CHILD) ^ (kind == KID ? 0 : 0x5bd1e995u);
      u32 sex = kind == KID ? draw(seed, k, born, year, EV_SEX) >= 2201170739u : S_SEX(mine);  // 남아 비율 0.5125
      u32 base = born | sex << 8;
      c->key[m - c->n0] = k;
      c->mom[m] = c->mate[m] = c->kid[m] = 0;
      // 엄마가 미성년이면 잇지 않는다. 그 칸은 아직 형제 줄로 쓰고 있다.
      if (f && kind == KID && year - YEAR0 - by > MINOR) { c->mom[m] = i + 1; c->kid[m] = c->kid[i]; c->kid[i] = m + 1; }
      na[m] = nb[m] = base;
      // 아이는 엄마가 이사한 곳에, 새로 등록된 사람은 이사 전 지역에 나타난다.
      if (made[i] & kind) {
        u32 r = S_REGION(kind == KID ? na[i] : c->a[i]);
        (kind == KID ? ta->born : ta->arrived)[r]++;
        place(&na[m], base, r, age, ta);
      }
      if (made[i] >> 2 & kind) {
        u32 r = S_REGION(kind == KID ? nb[i] : c->b[i]);
        (kind == KID ? tb->born : tb->arrived)[r]++;
        place(&nb[m], base, r, age, tb);
      }
      m++;
    }
  }
  __builtin_memcpy(c->a, na, 4 * (u64)m);
  if (c->b) __builtin_memcpy(c->b, nb, 4 * (u64)m);
  c->n = m;
  if (f) {
    marry(c, n, year, seed, regions, f, made, more);
    sim_elders(c, c->a, m, year - YEAR0, ta);
    if (c->b) sim_elders(c, c->b, m, year - YEAR0, tb);
  }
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

// ── 처음 가족 잇기 ─────────────────────────────────────────
// 처음 인구는 지역, 성, 나이 순서로 늘어서 있어 한 칸의 사람들이 묶음 안에서도 이어져 있다.
typedef struct { const Chunk *c; const u64 *cum; u32 seed, key, by, tries; } Seeker;
static u32 roll(Seeker *k) { return draw(k->seed, k->key, k->by, k->tries++, EV_LINK); }
static u32 first_at(const Seeker *k, u32 cell) {
  u64 from = cell ? k->cum[cell - 1] : 0;
  return from <= k->c->first ? 0 : (u32)((from - k->c->first + k->c->stride - 1) / k->c->stride);
}
// 지역, 성, 나이가 맞는 사람 하나를 아무나. 없으면 0, 있으면 칸 번호+1
static u32 someone(Seeker *k, u32 region, u32 sex, int age) {
  if (age < 0 || age >= AGES) return 0;
  u32 cell = region * CELLS + sex * AGES + age, lo = first_at(k, cell), hi = first_at(k, cell + 1);
  return hi > lo ? lo + (u32)((u64)roll(k) * (hi - lo) >> 32) + 1 : 0;
}
// p의 누적 합이 난수를 넘는 자리. 합이 1보다 작으면 n(해당 없음)이 나올 수 있다.
static u32 spin(Seeker *k, const float *p, u32 n) {
  double u = roll(k) / 4294967296.0;
  for (u32 j = 0; j < n; j++) if ((u -= p[j]) < 0) return j;
  return n;
}

static u32 someone_free(Seeker *k, u32 region, u32 sex, int age) {
  for (u32 t = 0; t < 4; t++) {
    u32 j = someone(k, region, sex, age);
    if (j && !k->c->mate[j - 1]) return j;
  }
  return 0;
}

void sim_link(Chunk *c, const u64 *cum, u32 regions, u32 year, u32 seed, const Family *f, unsigned char *count) {
  u32 now = year - YEAR0;
  for (u32 i = 0; i < c->n0; i++) { c->mom[i] = c->mate[i] = c->kid[i] = 0; count[i] = 0; }
  // 부부: 가구주인 남편이 아내를, 가구주인 아내가 남편을 고른다.
  for (u32 i = 0; i < c->n0; i++) {
    u32 s = c->a[i], age = now - S_BIRTH(s), sex = S_SEX(s), r = S_REGION(s), me = i + 1;
    if (age < MINOR) continue;
    if (age > AGES - 1) age = AGES - 1;
    u32 band = age > 84 ? COUPLE_BANDS - 1 : age / 5 - 3;
    Seeker k = {c, cum, seed, key_of(c, i), S_BIRTH(s), 0};
    if (roll(&k) / 4294967296.0 >= f->couple[(r * 2 + sex) * COUPLE_BANDS + band]) continue;
    // 이미 누군가의 배우자로 뽑혔으면 같은 나이의 다른 사람이 가구주가 된다. 그냥 넘어가면 부부가 통계보다 모자란다.
    if (c->mate[i]) me = someone_free(&k, r, sex, age);
    for (u32 t = 0; t < 24 && me; t++) {
      int gap = (int)spin(&k, f->gap + band * GAPS, GAPS) - 8, other = sex ? (int)age + gap : (int)age - gap;
      u32 j = other < MINOR ? 0 : someone_free(&k, r, !sex, other);
      if (!j) continue;
      c->mate[me - 1] = j; c->mate[j - 1] = me;
      break;
    }
  }
  // 미성년 자녀의 엄마: 나이 차이를 뽑아 같은 지역에서 찾는다. 나이가 많은 아이부터 줄에 넣어 막내가 맨 앞에 온다.
  // 세 명을 보고 아이가 적고 배우자가 있는 쪽을 고른다. 아무나 고르면 아이가 몇 명에게 몰린다.
  for (u32 age = MINOR; age-- > 0;) for (u32 r = 0; r < regions; r++) for (u32 sex = 0; sex < 2; sex++) {
    Seeker k = {c, cum, seed, 0, now - age, 0};
    u32 cell = r * CELLS + sex * AGES + age, hi = first_at(&k, cell + 1);
    for (u32 i = first_at(&k, cell); i < hi; i++) {
      u32 best = 0, cost = 0;
      k.key = key_of(c, i); k.tries = 50;
      u32 g = spin(&k, f->mother + age * MOTHER_GAPS, MOTHER_GAPS);
      if (g == MOTHER_GAPS) continue;
      for (u32 t = 0; t < 6 && (t < 3 || !best); t++) {
        int old = (int)(age + g + 15) + (t < 3 ? 0 : t == 3 ? 1 : t == 4 ? -1 : 2);
        u32 j = old > MINOR ? someone(&k, r, 1, old) : 0;
        if (!j) continue;
        u32 x = count[j - 1] * 2 + (c->mate[j - 1] ? 0 : 5) + 1;
        if (!best || x < cost) { best = j; cost = x; }
      }
      if (!best) continue;
      c->mom[i] = best; count[best - 1]++;
      c->kid[i] = c->kid[best - 1]; c->kid[best - 1] = i + 1;
    }
  }
}
