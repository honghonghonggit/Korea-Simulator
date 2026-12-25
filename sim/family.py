"""처음 가족(부부, 엄마와 자녀)을 잇는 확률과 결혼 확률을 만든다.

사람마다의 진짜 가족 관계는 공개되지 않는다. 공개 통계에 있는 비율에 맞춰 만든 가상의 가족이다.
"""
import numpy as np
import pandas as pd

from .data import ROOT
from .engine import AGES, Family, World
from .model import GROUP_TABLE, balance, birth_curve, by_group, fertility, fertility_curve, unage

A = np.arange(AGES)
BANDS, GAPS, MOTHER_GAPS = 15, np.arange(-8, 17), np.arange(15, 50)
BAND = np.clip(A // 5 - 3, 0, BANDS - 1)


def mother_shape(year, mother_age):
    """그해에 태어난 아이의 엄마 나이 분포(15~49세)."""
    rates = pd.read_csv(ROOT / "data/birth_rates.csv", index_col="year")
    if year <= rates.index[-1]:
        p = rates.loc[year].to_numpy()
        x = np.interp(MOTHER_GAPS, np.arange(17, 50, 5), p)
    else:  # 2011~2013년은 앞뒤 값 사이를 잇는다
        mean = np.interp(year, [2010, *mother_age], [31.26, *mother_age.values()])
        x = np.r_[fertility_curve(mean)[14:49]]
    return x / x.sum()


def gap_table():
    """[남편 나이대, 나이 차이]. 평균 초혼연령의 남녀 차이(1990년 3.1세, 2025년 2.2세)를 따르고,
    퍼짐 3.3세는 2025년 초혼에서 아내가 연상인 비율 20.2%와 맞는 값이다. 재혼과 1990년 이전 결혼도 같다고 본다."""
    mean = np.interp(np.arange(BANDS) * 5 + 17, [32, 62], [2.2, 3.1])
    p = np.exp(-(((GAPS - mean[:, None]) / 3.3) ** 2) / 2)
    return p / p.sum(1, keepdims=True)


def marriages(k, now, past, years):
    """여성의 나이별 결혼 확률. 최근 years년 동안 같은 또래의 부부 비율이 늘어난 만큼이다. 아이를 낳으며 결혼하는 몫은 뺀다.

    한 해의 나이별 비율만 보면 결혼이 많던 윗세대를 아랫세대가 그대로 따라간다고 보게 되어 결혼이 크게 부풀려진다.
    """
    smooth = lambda x: np.convolve(x, np.ones(5) / 5, "same")
    grown = 1 - np.clip((1 - smooth(now)[20 + years:50]) / (1 - smooth(past)[20:50 - years]), 0, 1)
    step = np.zeros(AGES)
    step[20:46] = np.interp(np.arange(20, 46), np.arange(20, 50 - years) + years / 2, 1 - (1 - grown) ** (1 / years))
    birth = np.zeros(AGES)
    birth[1:] = (birth_curve(k) * fertility(k).mean())[:-1]
    return np.clip(step - birth, 0, 1)


def build(k, couples, past, years=5):
    """couples, past: 그해와 years년 전 인구총조사의 부부 가구 [지역, 가구주 성별, 나이대]."""
    def parts(year, couples):
        pop = k.pop[year]
        people = np.stack([pop[:, :, (BAND == b) & (A >= 15)].sum(-1) for b in range(BANDS)], -1)
        mother = np.stack([mother_shape(year - a, k.mother_age) for a in range(19)])
        return dict(couple=couples / np.maximum(people, 1), gap=gap_table(), mother=mother)

    def share(year, p):
        world = World(k.pop[year].astype(np.uint32), year, GROUP_TABLE, family=Family(marry=np.zeros(AGES), **p))
        have, women = world.partnered(year)
        return have / np.maximum(women, 1)

    now = parts(k.year, couples)
    marry = marriages(k, share(k.year, now), share(k.year - years, parts(k.year - years, past)), years)
    return Family(marry=marry, **now)


def settle(m, k, family, seed=1, rounds=3):
    """가족이 함께 움직여도 지역별 인구가 m.goal을 따라가도록 이사 확률을 다시 맞춘다. m을 고쳐서 돌려준다.

    함께 사는 가족의 이사는 한 사람이 정한다. 그래서 스스로 정하는 사람만의 끌림과 이사율을 조금씩 고쳐 가며
    모든 사람을 합친 순이동과 이사 횟수가 통계와 같아지게 한다.
    """
    G, first = m.G, m.band
    rate = m.flow.astype(float)[first] / m.people[:, :, None]
    want_v = m.pull.astype(float).copy()
    pull, level = want_v.copy(), np.ones((m.Y, G))
    world = World(k.pop[k.year].astype(np.uint32), k.year, GROUP_TABLE, seed=seed, family=family)
    before = k.pop[k.year]
    die = m.die.reshape(before.shape)
    for y in range(m.Y):
        alive = before * (1 - die) * (1 - m.gone[y].reshape(before.shape[1:]))
        there, goal = by_group(alive), by_group(unage(m.goal[y], alive))
        full = [rate[g] * there[g][:, None] * want_v[y, g] / want_v[y, g][:, None] for g in range(G)]
        moves = np.array([f.sum() for f in full])
        if y:  # 지난해에 고친 만큼에서 시작한다
            pull[y] *= pull[y - 1] / want_v[y - 1]
            level[y] = level[y - 1]
        for _ in range(rounds):
            m.pull[y], m.level[y] = pull[y], level[y]
            trial = world.copy()
            now = trial.step(m.tables(year=y), who=True)
            gap = goal - by_group(unage(now.pop.astype(float), alive))
            lead, went = by_group(now.lead.astype(float)), by_group(now.went.astype(float)).sum(1)
            for g in range(G):
                f = rate[g] * lead[g][:, None]
                own = level[y, g] * f * pull[y, g] / pull[y, g][:, None]
                level[y, g] = np.clip(level[y, g] * (1 + (moves[g] - went[g]) / max(own.sum(), 1)), 0.1, 4)
                net = own.sum(0) - own.sum(1) + gap[g] - gap[g].mean()
                pull[y, g] = balance(level[y, g] * f, net)
        m.pull[y], m.level[y] = pull[y], level[y]
        before = world.step(m.tables(year=y)).pop.astype(float)
    return m
