"""같은 규칙의 기댓값을 사람 없이 칸 단위로 계산한다(코호트요인법).

두 가지로 쓴다. 엔진이 맞는지 확인하는 독립 계산이고, 과거 채점에서 이겨야 하는 비교 대상이다.
"""
import numpy as np

BOY = 0.5125


def step(pop, r, group_table):
    pop = np.asarray(pop, float)
    alive = pop * (1 - r.die) * (1 - r.gone)
    births = alive * r.birth
    leave = alive * r.move
    stay_kids = births * (1 - r.move)
    move_kids = births * r.move
    now = alive - leave
    born = stay_kids.sum((1, 2))
    table = group_table.reshape(2, -1)
    for g in range(r.dest.shape[0]):
        for s in (0, 1):
            m = table[s] == g
            if m.any():
                now[:, s, m] += r.dest[g].T @ leave[:, s, m]
                born = born + r.dest[g].T @ move_kids[:, s, m].sum(1)
    now += alive * r.arrive                                 # 새로 등록되는 사람은 이사 전 지역에 나타난다
    out = np.zeros_like(now)
    out[:, :, 1:] = now[:, :, :-1]
    out[:, :, -1] += now[:, :, -1]
    out[:, 0, 0] = born * BOY
    out[:, 1, 0] = born * (1 - BOY)
    return out
