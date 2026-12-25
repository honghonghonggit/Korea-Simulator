// 확률표 만들기. 실험(파이썬)과 화면(브라우저)이 이 코드를 함께 써야 채점한 것과 보여 주는 것이 같다.
// 곱셈-덧셈을 합치는 명령은 기계마다 끝자리가 달라서 컴파일할 때 끈다(-ffp-contract=off).
#include "sim.h"

u32 fix(double p) {
  if (!(p > 0)) return 0;
  p *= 4294967296.0;
  return p >= 4294967295.0 ? 4294967295u : (u32)(p + 0.5);
}

// 갈 곳 하나를 고르는 별칭표(Vose). 지역이 몇 개든 난수 하나로 고른다. w의 합은 total, tmp는 2*n칸.
void alias(const double *w, double total, u32 n, u32 *cut, u32 *other, double *q, u32 *stack) {
  u32 small = 0, large = n;
  for (u32 i = 0; i < n; i++) {
    q[i] = total > 0 ? w[i] / total * n : 1;
    other[i] = i;
    cut[i] = 0xffffffffu;
    if (q[i] < 1) stack[small++] = i; else stack[--large] = i;
  }
  while (small && large < n) {
    u32 s = stack[--small], g = stack[large];
    cut[s] = fix(q[s]);
    other[s] = g;
    q[g] -= 1 - q[s];
    if (q[g] < 1) { large++; stack[small++] = g; }
  }
}

static void cells(const Model *m, const Policy *p, u32 y, u32 *die, u32 *left, u32 *arrive, u32 *birth) {
  for (u32 r = 0; r < m->regions; r++) for (u32 w = 0; w < CELLS; w++) {
    u32 i = r * CELLS + w;
    double d = m->die[i], b = 0;
    die[i] = fix(d);
    left[i] = fix(d + (1 - d) * m->gone[y * CELLS + w]);
    arrive[i] = fix(m->arrive[y * CELLS + w]);
    if (w >= AGES) b = (double)m->birth_level[y * m->regions + r] * m->birth_curve[w - AGES] * (p ? p->birth[r] : 1);
    birth[i] = fix(b);
  }
}

// 이사: 확률(출발->도착) = 최근 이동 확률 x 도착지 끌림 / 출발지 끌림 x 이사율 배율 x 정책 배율.
// 표에는 정책 전의 이사를 담고, 정책이 늘린 몫만 extra에 따로 담는다. 줄인 몫은 sim.c가 이사를 취소해 반영한다.
void build_tables(const Model *m, const Policy *p, u32 y, u32 *out[TABLES], double *work) {
  u32 R = m->regions;
  if (y >= m->years) y = m->years - 1;
  double *w = work, *q = work + R, *more = work + 3 * R;
  u32 *stack = (u32 *)(work + 2 * R);
  cells(m, p, y, out[0], out[1], out[2], out[4]);
  for (u32 g = 0; g < m->groups; g++) for (u32 o = 0; o < R; o++) {
    const u32 *f = m->flow + ((u64)m->band[g] * R + o) * R;
    const float *a = m->pull + (y * m->groups + g) * R;
    double c = m->level[y * m->groups + g] / ((double)a[o] * m->people[g * R + o]), total = 0, kept = 0, added = 0;
    for (u32 d = 0; d < R; d++) {
      double x = policy_factor(p, g, o, d);
      w[d] = (double)f[d] * a[d] * c;
      total += w[d];
      kept += x < 1 ? w[d] * x : w[d];
      more[d] = x > 1 ? w[d] * (x - 1) : 0;
      added += more[d];
    }
    u32 row = (g * R + o) * R, move = fix(total < 0.9 ? total : 0.9), extra = 0;
    if (out[5]) alias(w, total, R, out[5] + row, out[6] + row, q, stack);  // 정책이 바꾸지 않는 표라 0을 주면 건너뛴다
    // 원래 이사가 일어나지 않은 사람에게만 더하므로 그 확률로 나눈다.
    if (added > 0) {
      double e = added / (1 - kept);
      extra = fix(e < 0.9 ? e : 0.9);
      alias(more, added, R, out[8] + row, out[9] + row, q, stack);
    }
    for (u32 x = 0; x < CELLS; x++) if (m->group[x] == g) { out[3][o * CELLS + x] = move; out[7][o * CELLS + x] = extra; }
  }
}
