// 한 명을 32비트 하나로 담는다. 5,170만 명이 약 200MB라 브라우저 탭에 들어간다.
#pragma once
#include <stdint.h>
typedef uint32_t u32;
typedef uint64_t u64;

#define AGES 101          // 0~99세, 100세 이상
#define YEAR0 1900        // 출생연도는 1900년부터 8비트
#define CELLS (2 * AGES)  // 성별 x 나이

#define S_BIRTH(s) ((s) & 255u)
#define S_SEX(s) ((s) >> 8 & 1u)  // 0 남, 1 여
#define S_REGION(s) ((s) >> 9 & 1023u)
#define S_ALIVE (1u << 19)
#define S_BORN (1u << 20)  // 이 세계에 태어난 적이 있다
#define S_REGION_MASK (1023u << 9)

// 한 해의 확률표. 확률 p는 p*2^32로 저장한다(실수 연산이 없어 어느 기계에서나 결과가 같다).
// 각 표의 크기는 regions*CELLS, 색인은 region*CELLS + sex*AGES + age(전년 말 나이).
typedef struct {
  const u32 *die, *left;      // left는 사망+말소를 합친 확률(한 난수로 둘을 가른다)
  const u32 *arrive, *move, *birth;
  const u32 *alias_p, *alias_j;  // [이사 묶음][출발][도착], 이동할 곳을 고르는 별칭표
  // 정책이 이사를 바꾸는 부분. 원래 이사는 배율만큼만 받아들이고(1보다 작을 때), 늘어난 몫은 따로 뽑는다.
  const u32 *extra, *extra_p, *extra_j;
  const struct Policy *policy;
} Rates;

typedef struct {
  u32 n0, n, cap;   // 처음 인원, 현재 인원, 최대 인원
  u32 first, stride;  // 전국 번호 = first + stride*칸. 번호를 건너뛰며 나눠야 묶음마다 나이와 지역이 고르게 섞인다
  u32 *a, *b;       // 기준 세계와 바꾼 세계의 상태(같은 칸은 같은 사람). b가 0이면 한 세계만 돈다
  u32 *mother;      // n0번째부터: 이 묶음 안에서 엄마의 칸. 새로 등록된 사람은 최상위 비트를 켠다
  u32 *key;         // n0번째부터: 난수 열쇠
} Chunk;

typedef struct {
  u32 *pop;                   // [regions*CELLS] 연말 인구
  u32 *born, *dead, *in, *out, *arrived, *gone;  // [regions]
} Tally;
#define EXTRA 6

typedef struct {
  u32 other_region, only_a, only_b, alive_differs;
} Diff;

void sim_init_chunk(Chunk *c, const u64 *cum, u32 regions, u32 year);
int sim_step(Chunk *c, u32 year, u32 seed, u32 regions, const unsigned char *group,
             const Rates *ra, const Rates *rb, Tally *ta, Tally *tb);
void sim_diff(const Chunk *c, Diff *d);
u32 sim_draw(u32 seed, u32 key, u32 birth, u32 year, u32 event);

// 기준 연도까지의 자료로 맞춘 모형(sim/model.py가 만든다)
typedef struct {
  u32 regions, groups;
  const float *die;                       // [regions*CELLS]
  const float *gone, *arrive;             // [CELLS] 말소, 새로 등록
  const float *birth_level, *birth_curve;  // [regions], [AGES]
  const u32 *flow;                        // [이동 표 묶음][출발][도착] 최근 이동 인원
  const float *pull, *push;               // [groups][regions]
  const unsigned char *band, *group;      // [groups] 이동 표 묶음 번호, [CELLS] 이사 묶음 번호
} Model;
typedef struct { const unsigned char *group, *from, *to; double factor; } Rule;
typedef struct Policy { const float *birth; u32 rules; const Rule *rule; } Policy;
static inline double policy_factor(const Policy *p, u32 g, u32 from, u32 to) {
  double f = 1;
  for (u32 k = 0; p && k < p->rules; k++) {
    const Rule *z = &p->rule[k];
    if (z->group[g] && z->from[from] && z->to[to]) f *= z->factor;
  }
  return f;
}
#define TABLES 10
void build_tables(const Model *m, const Policy *p, u32 *out[TABLES], double *work);
u32 sim_trace(const Chunk *c, u32 i, u32 world_b, u32 start, u32 end, u32 seed, u32 regions,
              const unsigned char *group, const Rates *r, const u64 *cum, u32 *out);
