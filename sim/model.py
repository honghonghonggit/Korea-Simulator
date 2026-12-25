"""기준 연도까지의 자료만으로 앞으로의 사망·출산·이동 확률을 만든다."""
import numpy as np

from .data import FLOW_EDGE
from .engine import AGES, Model

A = np.arange(AGES)
DEATH_LO = np.array([0, 1, 5, 10, 15, 20, 25, 30, 35, 40, 45, 50, 55, 60, 65, 70, 75, 80, 85, 90, 101])


def band_sum(x, edge):
    """마지막 축(나이)을 묶음별로 더한다."""
    c = np.concatenate([np.zeros(x.shape[:-1] + (1,)), np.cumsum(x, -1)], -1)
    return c[..., edge[1:]] - c[..., edge[:-1]]


def mortality(k, years=3):
    """[지역, 성, 전년 말 나이] 1년 안에 죽을 확률."""
    ys = [y for y in sorted(k.death) if y - 1 in k.pop][-years:]
    dead = sum(k.death[y] for y in ys)
    mid = sum((k.pop[y] + k.pop[y - 1]) / 2 for y in ys)
    rate = dead.sum(0) / band_sum(mid.sum(0), DEATH_LO)          # 전국 [성, 묶음]
    center = np.append((DEATH_LO[:-2] + DEATH_LO[1:-1]) / 2, 93.0)
    m = np.stack([np.exp(np.interp(A + 1.0, center, np.log(r))) for r in rate])
    m[:, 93:] = m[:, 92:93] * np.exp(0.09 * (A[93:] - 92))
    start = sum(k.pop[y - 1] for y in ys)
    # 나이 하나하나로 펼친 뒤에도 묶음별 사망자 수가 실제와 같게 맞춘다.
    # 올해 b세로 죽은 사람은 작년 말 b-1세 또는 b세였으므로 절반씩 나눈다.
    for _ in range(20):
        q = 1 - np.exp(-m)
        d = start.sum(0) * q
        by_age = d / 2
        by_age[:, 1:] += d[:, :-1] / 2
        by_age[:, -1] += d[:, -1] / 2
        ratio = dead.sum(0) / np.maximum(band_sum(by_age, DEATH_LO), 1)
        band = np.searchsorted(DEATH_LO, np.minimum(A + 1, 100), side="right") - 1
        m *= ratio[:, band]
    q = 1 - np.exp(-m)
    # 지역 차이는 크게 세 나이대의 비율로만 준다. 작은 군은 사망자가 적어 전국 쪽으로 당긴다.
    out = np.zeros_like(start)
    big = np.digitize(DEATH_LO[:-1], [65, 80])
    age_big = np.digitize(np.minimum(A + 1, 100), [65, 80])
    expect = start * q
    for g in range(3):
        o = dead[:, :, big == g].sum((1, 2))
        e = expect[:, :, age_big == g].sum((1, 2))
        smr = (o + 100) / (e * o.sum() / e.sum() + 100)
        out[:, :, age_big == g] = q[None][:, :, age_big == g] * smr[:, None, None]
    return np.minimum(out, 1)


def fertility_curve(mean_age):
    """엄마 나이별 출산율의 모양(합 1). 전년 말 나이가 a인 사람은 그해에 평균 a+1세다.

    폭 3.8은 공표된 2015년, 2024년, 2025년 5세별 출산율에 맞춘 값(3.7~3.8)이다.
    """
    c = np.where((A >= 14) & (A <= 49), np.exp(-(((A + 1 - mean_age) / 3.8) ** 2) / 2), 0)
    return c / c.sum()


def birth_curve(k):
    return fertility_curve(k.mother_age[max(k.mother_age)])


def fertility(k, years=3):
    """[지역] 출산 수준. birth_curve를 곱하면 여성이 1년 안에 낳아 연말에 0세로 등록될 아이 수가 된다.

    전국 수준은 마지막 해 그대로, 지역 사이의 높낮이는 최근 몇 해 평균을 쓴다.
    """
    curve = birth_curve(k)
    ys = [y for y in sorted(k.pop) if y - 1 in k.pop][-years:]
    b = sum(k.pop[y][:, :, 0].sum(1) for y in ys)
    e = sum(k.pop[y - 1][:, 1] @ curve for y in ys)
    region = (b + 50 * b.sum() / e.sum()) / (e + 50)
    last = k.pop[ys[-1]][:, :, 0].sum() / ((k.pop[ys[-1] - 1][:, 1] @ curve) * region).sum()
    return region * last


def flow_counts(k, years=3):
    """최근 이동 인원 [성, 나이대, 출발, 도착]과 그 기간의 인구 [성, 나이대, 지역]."""
    ys = sorted(k.flow)[-years:]
    f = sum(k.flow[y].astype(np.int64) for y in ys)
    mid = sum((k.pop[y] + k.pop[y - 1]) / 2 for y in ys)
    return f, np.maximum(band_sum(mid, np.array(FLOW_EDGE)).transpose(1, 2, 0), 1)


def flow_rates(k, years=3):
    """[성, 나이대, 출발, 도착] 1년 동안 옮길 확률."""
    f, n = flow_counts(k, years)
    return f / n[..., None]


def rates_at(k):
    """기준 연도의 확률: die, birth [지역,성,나이], flow [성,나이대,출발,도착]."""
    birth = np.zeros_like(next(iter(k.pop.values())))
    birth[:, 1] = fertility(k)[:, None] * birth_curve(k)
    return mortality(k), birth, flow_rates(k)


# 이동 표의 나이대. 전년 말 나이가 a인 사람은 그해에 a+1세로 본다.
FLOW_BAND = np.searchsorted(FLOW_EDGE, np.minimum(A + 1, 100), side="right") - 1


def one_year(pop, die, birth, flow):
    """기댓값으로 1년. 보정값을 구하고 여러 설정을 빨리 비교할 때 쓴다."""
    alive = pop * (1 - die)
    kids = (alive * birth).sum((1, 2))
    now = alive.copy()
    for s in (0, 1):
        for g in range(len(FLOW_EDGE) - 1):
            m = FLOW_BAND == g
            x = alive[:, s][:, m]
            now[:, s, m] += flow[s, g].T @ x - x * flow[s, g].sum(1)[:, None]
    out = np.zeros_like(now)
    out[:, :, 1:] = now[:, :, :-1]
    out[:, :, -1] += now[:, :, -1]
    out[:, 0, 0], out[:, 1, 0] = kids * 0.5125, kids * 0.4875
    return out


# 이사율을 따로 두는 나이 묶음(그해 나이 기준). 진학, 입대, 취업이 몰린 15~30세를 잘게 나눈다.
MOVE_EDGE = np.array([0, 5, 10, 15, 18, 20, 22, 25, 28, 30, 35, 40, 45, 50, 55, 60, 65, 70, 75, 85, 101])
MOVE_GROUP = np.searchsorted(MOVE_EDGE, np.minimum(A + 1, 100), side="right") - 1
GROUPS = len(MOVE_EDGE) - 1


def balance(flow, net, rounds=60):
    """이동 인원 [출발, 도착]에 지역별 끌림 v를 곱하고 나눠 순이동이 net이 되게 한다.

    들어오는 길은 v배, 나가는 길은 1/v배가 된다. 사람이 사라지거나 생기지 않고 이동만 바뀐다. v를 돌려준다.
    """
    v = np.ones(len(flow))
    for _ in range(rounds):
        a, b = flow.T @ (1 / v), flow @ v          # 끌림 1일 때의 유입, 유출
        root = np.sqrt(net**2 + 4 * a * b)
        target = np.where(net > 0, (net + root) / (2 * np.maximum(a, 1e-9)), 2 * b / np.maximum(root - net, 1e-9))
        v = np.sqrt(v * np.clip(target, 0.05, 20))
        v /= np.exp(np.log(v).mean())
    return v


FIRST_BAND = [FLOW_BAND[np.argmax(MOVE_GROUP == g)] for g in range(GROUPS)]  # 이사 묶음이 쓰는 이동 표의 나이대
GROUP_TABLE = np.concatenate([MOVE_GROUP, MOVE_GROUP + GROUPS]).astype(np.uint8)  # [성*101+나이]
FADE, SHARE, STEADY = 0.85, 0.5, 3  # 2019년까지의 결과만 보고 골랐다(experiments/backtest.py --tune)


def by_group(x):
    """[지역, 성, 나이]를 [성*묶음, 지역]으로 더한다."""
    return np.stack([x[:, s][:, MOVE_GROUP == g].sum(1) for s in (0, 1) for g in range(GROUPS)])


def back(x):
    """연말 나이로 센 값을 전년 말 나이 자리로 옮긴다. 0세는 뺀다."""
    return np.concatenate([x[:, :, 1:-1], x[:, :, -2:-1], x[:, :, -1:]], -1)


class Recent:
    """최근 years년을 다시 예측해 보고 남은 차이로 구한 보정값.

    지역 사이의 차이는 지역마다의 끌림 v로, 전국 합계의 차이(국외 이동, 늦은 출생신고, 말소)는 나이별 비율로 둔다.
    """

    def __init__(self, k, rates, count, years):
        die, birth, flow = rates
        gap = base = prev = 0
        for y in range(k.year - years + 1, k.year + 1):
            gap = gap + k.pop[y] - one_year(k.pop[y - 1], die, birth, flow)
            base = base + k.pop[y]
            prev = prev + k.pop[y - 1]
        gap, base = back(gap), back(base)
        # 2021년에는 100세 이상 말소가 한꺼번에 몰려 남은 사람보다 많았다. 비율이 -1을 넘지 않게 막는다.
        self.national = np.maximum(gap.sum(0) / np.maximum(base.sum(0), 1), -0.95)
        want, people = by_group(gap - base * self.national), by_group(prev * (1 - die))
        self.v = np.ones_like(want)
        for i in range(2 * GROUPS):
            f = flow[i // GROUPS, FIRST_BAND[i % GROUPS]] * people[i][:, None]
            self.v[i] = balance(f, f.sum(0) - f.sum(1) + want[i] - want[i].mean())


def move(alive, f, v):
    """이사한 뒤의 인구. f는 [묶음, 출발, 도착] 확률, v는 [묶음, 지역] 끌림. alive는 [지역, 성, 나이]나 [지역, 아이]."""
    now = alive.copy()
    for i in range(2 * GROUPS):
        m = MOVE_GROUP == i % GROUPS
        x = alive[:, i // GROUPS][:, m]
        g = f[i] * v[i] / v[i][:, None]
        now[:, i // GROUPS, m] += g.T @ x - x * g.sum(1)[:, None]
    return now


def change_rates(k, n):
    """코호트 변화율법. 작년 a세가 올해 a+1세로 이어진 비율(최근 n년)과 여성 1명당 0세 아이 수."""
    ys = range(k.year - n + 1, k.year + 1)
    after, before = sum(k.pop[y] for y in ys), sum(k.pop[y - 1] for y in ys)
    c = np.zeros_like(after)
    c[:, :, 1:-1] = after[:, :, 1:-1] / np.maximum(before[:, :, :-2], 1)
    c[:, :, -1] = after[:, :, -1] / np.maximum(before[:, :, -2:].sum(-1), 1)
    return c, after[:, :, 0] / np.maximum(before[:, 1, 24:45].sum(1), 1)[:, None]


def change(p, c, baby):
    q = np.zeros_like(p)
    q[:, :, 1:-1] = p[:, :, :-2] * c[:, :, 1:-1]
    q[:, :, -1] = p[:, :, -2:].sum(-1) * c[:, :, -1]
    q[:, :, 0] = p[:, 1, 24:45].sum(1)[:, None] * baby
    return q


def forecast(k, years, fade=FADE, share=SHARE, steady=STEADY):
    """앞날의 인구 [해, 지역, 성, 나이]와 그 바탕이 된 값들.

    1. 최근 1년의 흐름에서 시작해 해마다 fade배씩 최근 steady년의 흐름 쪽으로 돌아간다. 한 해의 급증이 끝없이 이어지지 않는다.
    2. 지역 사이의 나눔은 코호트 변화율법과 반반(share) 섞는다. 서로 다른 방법을 섞으면 각자의 치우침이 줄어든다.
       전국의 성·나이별 인구는 1을 그대로 쓴다.
    """
    rates = die, birth, flow = rates_at(k)
    count, people = flow_counts(k)
    f = np.stack([flow[i // GROUPS, FIRST_BAND[i % GROUPS]] for i in range(2 * GROUPS)])
    now, long = Recent(k, rates, count, 1), Recent(k, rates, count, steady)
    p = q = k.pop[k.year]
    c, baby = change_rates(k, min(5, k.year - min(k.pop)))
    out, national = [], []
    for y in range(years):
        w = fade**y
        v = np.exp(w * np.log(now.v) + (1 - w) * np.log(long.v))
        national.append(w * now.national + (1 - w) * long.national)
        alive = p * (1 - die)
        kids = np.zeros_like(alive)
        kids[:, 1] = (alive * birth)[:, 1]
        after = back_to_age(move(alive * (1 + np.minimum(national[-1], 0)), f, v) + alive * np.maximum(national[-1], 0), move(kids, f, v))
        p, q = after, change(q, c, baby)
        mix = p ** (1 - share) * q**share
        out.append(mix * p.sum(0) / np.maximum(mix.sum(0), 1e-9))
    return np.array(out), np.array(national), rates, f, count, people


def back_to_age(now, kids):
    """이사한 뒤의 인구를 한 살씩 올리고 아이를 넣는다."""
    out = np.zeros_like(now)
    out[:, :, 1:] = now[:, :, :-1]
    out[:, :, -1] += now[:, :, -1]
    out[:, 0, 0], out[:, 1, 0] = kids.sum((1, 2)) * 0.5125, kids.sum((1, 2)) * 0.4875
    return out


def unage(x, alive):
    """연말 인구를 전년 말 나이 자리로 돌려놓는다. 100세 이상 칸에는 두 나이가 합쳐져 있어 원래 비율로 나눈다."""
    out = np.concatenate([x[:, :, 1:], x[:, :, -1:]], -1)
    part = alive[:, :, -2:] / np.maximum(alive[:, :, -2:].sum(-1, keepdims=True), 1e-9)
    out[:, :, -2:] = x[:, :, -1:] * part
    return out


def fit(k, years, **how):
    """기준 연도까지의 자료로 엔진에 넣을 확률표를 만든다. 엔진이 forecast의 인구를 따라가도록 해마다 끌림을 구한다."""
    goal, national, (die, birth, _), f, count, people = forecast(k, years, **how)
    R = len(die)
    pull, level = np.ones((years, 2 * GROUPS, R)), np.tile(fertility(k), (years, 1))
    curve = birth_curve(k)
    prev = k.pop[k.year]
    for y in range(years):
        alive = prev * (1 - die) * (1 + np.minimum(national[y], 0))
        want = by_group(unage(goal[y], alive) - alive - prev * (1 - die) * np.maximum(national[y], 0))
        there = by_group(alive)
        for i in range(2 * GROUPS):
            pull[y, i] = balance(f[i] * there[i][:, None], want[i] - want[i].mean())
        for _ in range(3):  # 아이는 엄마가 이사한 곳에 등록되므로 몇 번 되풀이해 맞춘다
            kids = np.zeros_like(alive)
            kids[:, 1] = alive[:, 1] * curve * level[y][:, None]
            level[y] *= np.clip(goal[y][:, :, 0].sum(1) / np.maximum(move(kids, f, pull[y]).sum((1, 2)), 1e-9), 0.5, 2)
        prev = goal[y]
    first = np.array(FIRST_BAND)
    flat = national.reshape(years, -1)
    m = Model(die=die.reshape(R, -1), gone=np.clip(-flat, 0, 1), arrive=np.clip(flat, 0, 1), birth_level=level, birth_curve=curve,
              flow=count.reshape(-1, R, R), people=np.concatenate([people[0][first], people[1][first]]), pull=pull,
              level=np.ones((years, 2 * GROUPS)), band=np.concatenate([first, first + len(FLOW_EDGE) - 1]), group=GROUP_TABLE)
    m.goal = goal
    return m
