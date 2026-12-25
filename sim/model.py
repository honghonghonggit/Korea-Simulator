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


def balance(flow, want, rounds=60):
    """이동 인원 [출발, 도착]에 지역별 끌림 v를 곱하고 나눠 순이동을 want만큼 바꾼다.

    들어오는 길은 v배, 나가는 길은 1/v배가 된다. 사람이 사라지거나 생기지 않고 이동만 바뀐다. v를 돌려준다.
    """
    v = np.ones(len(flow))
    net = flow.sum(0) - flow.sum(1) + want
    for _ in range(rounds):
        a, b = flow.T @ (1 / v), flow @ v          # 끌림 1일 때의 유입, 유출
        root = np.sqrt(net**2 + 4 * a * b)
        target = np.where(net > 0, (net + root) / (2 * np.maximum(a, 1e-9)), 2 * b / np.maximum(root - net, 1e-9))
        v = np.sqrt(v * np.clip(target, 0.05, 20))
        v /= np.exp(np.log(v).mean())
    return v


def fit(k, years=1):
    """기준 연도까지의 자료로 엔진에 넣을 확률표를 만든다.

    1. 사망, 출산, 이동 통계로 확률을 만든다.
    2. 최근 years년을 다시 예측해 보고 남은 차이를 고친다. 지역 사이의 차이는 이동을 조정해 맞추고,
       전국 합계의 차이(국외 이동, 늦은 출생신고, 말소)는 나이별 등록·말소 확률로 둔다.
    """
    die, birth, flow = rates_at(k)
    gap = base = prev = 0
    for y in range(k.year - years + 1, k.year + 1):
        gap = gap + k.pop[y] - one_year(k.pop[y - 1], die, birth, flow)
        base = base + k.pop[y]
        prev = prev + k.pop[y - 1]
    # 연말 나이 a의 차이를 전년 말 나이로 옮긴다. 0세는 출산율에서 이미 맞췄다.
    shift = lambda x: np.concatenate([x[:, :, 1:-1], x[:, :, -2:-1], x[:, :, -1:]], -1)
    gap, base = shift(gap), shift(base)
    national = gap.sum(0) / np.maximum(base.sum(0), 1)
    regional = gap - base * national
    R = len(die)
    pull, push = np.ones((2 * GROUPS, R)), np.ones((2 * GROUPS, R))
    count, people = flow_counts(k)
    alive = prev * (1 - die)
    for s in (0, 1):
        for g in range(GROUPS):
            m = MOVE_GROUP == g
            band = FLOW_BAND[np.argmax(m)]
            want = regional[:, s][:, m].sum(1)
            v = balance(flow[s, band] * alive[:, s][:, m].sum(1)[:, None], want - want.mean())
            pull[s * GROUPS + g] = v
            push[s * GROUPS + g] = 1 / (v * people[s, band])
    first = [FLOW_BAND[np.argmax(MOVE_GROUP == g)] for g in range(GROUPS)]
    return Model(die=die.reshape(R, -1), gone=np.clip(-national, 0, 1).reshape(-1), arrive=np.clip(national, 0, 1).reshape(-1),
                 birth_level=fertility(k), birth_curve=birth_curve(k), flow=count.reshape(-1, R, R), pull=pull, push=push,
                 band=first + [b + len(FLOW_EDGE) - 1 for b in first], group=GROUP_TABLE)


GROUP_TABLE = np.concatenate([MOVE_GROUP, MOVE_GROUP + GROUPS]).astype(np.uint8)  # [성*101+나이]
