"""같은 규칙의 기댓값을 사람 없이 칸 단위로 계산한다(코호트요인법).

두 가지로 쓴다. 엔진이 맞는지 확인하는 독립 계산이고, 과거 채점에서 이겨야 하는 비교 대상이다.
"""
import numpy as np

BOY = 0.5125


def step(pop, r, age_group):
    pop = np.asarray(pop, float)
    alive = pop * (1 - r.die)
    births = (alive * r.birth).sum(1)                      # [지역, 나이] 이사 전 지역 기준
    leave = alive * r.move
    stay = alive - leave
    moved = np.zeros_like(alive)
    kids = births * (1 - r.move[:, 1])
    kid_leave = births * r.move[:, 1]
    born = kids.sum(1)
    for g in range(r.dest.shape[0]):
        m = age_group == g
        moved[:, :, m] = np.einsum("fsa,ft->tsa", leave[:, :, m], r.dest[g])
        born += kid_leave[:, m].sum(1) @ r.dest[g]
    now = stay + moved
    out = np.zeros_like(now)
    out[:, :, 1:] = now[:, :, :-1]
    out[:, :, -1] += now[:, :, -1]
    out[:, 0, 0] = born * BOY
    out[:, 1, 0] = born * (1 - BOY)
    return out
