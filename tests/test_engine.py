import subprocess
from pathlib import Path

import numpy as np

from sim import expected
from sim.engine import AGES, FAMILY, TYPES, Family, Model, Policy, World, set_threads

ROOT = Path(__file__).resolve().parent.parent
R = 12
AGE = np.arange(AGES)
BAND = np.digitize(AGE, [20, 35, 65])
GROUP = np.concatenate([BAND, BAND + 4]).astype(np.uint8)  # 남녀가 서로 다른 이사 묶음을 쓴다


def toy(seed=0, people=400_000):
    """시험용 가짜 인구 12개 지역."""
    g = np.random.default_rng(seed)
    w = g.dirichlet(np.ones(R))[:, None, None] * np.exp(-((AGE - 45) / 30.0) ** 2) * np.ones((1, 2, 1))
    pop = np.round(w / w.sum() * people).astype(np.uint32)
    die = np.clip(2e-5 * np.exp(0.095 * AGE), 0, 0.5) * g.uniform(0.8, 1.2, (R, 2, 1))
    flow = g.integers(1, 200, (4, R, R))
    flow[:, np.arange(R), np.arange(R)] = 0
    size = np.array([0.02, 0.13, 0.05, 0.02] * 2)[:, None] * g.uniform(0.5, 1.5, (8, R))
    band = np.array([0, 1, 2, 3] * 2)
    return pop, Model(
        die=die.reshape(R, -1), gone=np.tile(np.where(AGE > 90, 0.01, 0.001), (2, 2)), arrive=np.tile(np.where(AGE < 2, 0.04, 0.002), (2, 2)),
        birth_level=g.uniform(0.7, 1.3, (2, R)), birth_curve=np.where((AGE > 14) & (AGE < 50), 0.12 * np.exp(-((AGE - 32) / 4.5) ** 2), 0),
        flow=flow, people=flow.sum(-1)[band] / size, pull=g.uniform(0.8, 1.2, (2, 8, R)), level=g.uniform(0.9, 1.1, (2, 8)), band=band, group=GROUP)


def kin():
    """시험용 가족 확률. 남편이 0~4살 많고 엄마가 25~34살 많다."""
    couple = np.zeros((R, 2, 15))
    couple[:, 0, 3:], couple[:, 1, 3:] = 0.6, 0.1
    gap, mother = np.zeros((15, 25)), np.zeros((19, 35))
    gap[:, 8:13], mother[:, 10:20] = 0.2, 0.1
    return Family(couple=couple, gap=gap, mother=mother, marry=np.where((AGE > 24) & (AGE < 40), 0.05, 0))


def tables(m, years, p=None):
    return [m.tables(p, y) for y in range(years)]


def policy(birth=1.0, move=1.0, into=1.0):
    young, all_ = np.tile([0, 1, 0, 0], 2), np.ones(R)
    rules = [(young, all_, np.arange(R) < 3, move)] if move != 1 else []
    return Policy(np.full(R, birth), rules + ([(np.ones(8), all_, np.arange(R) == 2, into)] if into != 1 else []))


def test_matches_independent_calculation():
    """시드 40개의 평균이 칸 단위 계산과 같은지 본다. 지역 x 성 x 10세 묶음별 z값의 퍼짐이 1이어야 한다."""
    pop, m = toy()
    p = policy(1.2, 0.5, 3.0)
    exact, t = pop.astype(float), tables(m, 10, p)
    for y in range(10):
        exact = expected.step(exact, m.rates(p, y))
    runs = []
    for s in range(40):
        w = World(pop, 2020, GROUP, seed=s + 1)
        for x in t:
            y = w.step(x)
        runs.append(y.pop.astype(float))
    fold = lambda x: np.add.reduceat(x, np.arange(0, AGES, 10), axis=-1)
    runs, exact = fold(np.array(runs)), fold(exact)
    ok = exact > 30
    z = ((runs.mean(0) - exact) / (runs.std(0, ddof=1) / 40**0.5))[ok]
    assert abs(z.mean()) < 0.25 and 0.85 < z.std() < 1.2 and abs(z).max() < 5


def test_threads_do_not_change_result():
    pop, m = toy()
    prints, t, f = [], tables(m, 15), kin()
    for n in (1, 2, 4):
        set_threads(n)
        w = World(pop, 2020, GROUP, seed=7, family=f)
        for x in t:
            w.step(x)
        prints.append(w.fingerprint())
    set_threads(4)
    assert len(set(prints)) == 1


def test_everyone_is_accounted_for():
    pop, m = toy()
    w, before = World(pop, 2020, GROUP, family=kin()), int(pop.sum())
    for t in tables(m, 20):
        y = w.step(t)
        assert int(y.pop.sum()) == before + int(y.born.sum()) + int(y.arrived.sum()) - int(y.dead.sum()) - int(y.gone.sum())
        assert y.moved_in.sum() == y.moved_out.sum()
        before = int(y.pop.sum())


def test_same_policy_changes_nobody():
    pop, m = toy()
    w, t = World(pop, 2020, GROUP, paired=True, family=kin()), m.tables()
    for _ in range(15):
        a, b = w.step(t, m.tables(policy()))
    assert (a.pop == b.pop).all() and not any(w.diff().values())


def test_policy_touches_only_people_it_can_reach():
    """출산율만 올리면 이미 있던 사람은 아무도 바뀌지 않고, 새로 태어난 사람만 늘어야 한다."""
    pop, m = toy()
    w, base, more = World(pop, 2020, GROUP, paired=True), m.tables(), m.tables(policy(birth=1.3))
    for _ in range(15):
        a, b = w.step(base, more)
    d = w.diff()
    assert d["only_b"] > 0 and d["only_a"] == d["other_region"] == d["alive_differs"] == 0
    assert int(b.pop.sum()) > int(a.pop.sum())


def test_move_policy_leaves_unrelated_moves_alone():
    """0~2번 지역으로 가는 청년 이사만 줄이면, 첫해에 달라진 사람은 모두 원래 그리로 갔을 청년이어야 한다."""
    pop, m = toy()
    w = World(pop, 2020, GROUP, paired=True)
    w.step(m.tables(), m.tables(policy(move=0.5)))
    changed = 0
    for k in range(64):
        for i in range(w.size(k)):
            a, b = w.peek(k, i), w.peek(k, i, True)
            if a != b and i * 64 + k < pop.sum():
                changed += 1
                assert (a >> 9 & 1023) < 3 and 20 <= 120 - (a & 255) < 35
    assert changed > 100


def test_base_world_ignores_the_other():
    """기준 세계는 바꾼 세계에서 무슨 일이 있든 혼자 돌린 것과 같아야 한다. 가족이 없으면 바꾼 세계도 그렇다."""
    pop, m = toy()
    base, more = m.tables(), m.tables(policy(1.3, 0.5))
    for f in (None, kin()):
        both, one, two = World(pop, 2020, GROUP, paired=True, family=f), World(pop, 2020, GROUP, family=f), World(pop, 2020, GROUP)
        for _ in range(25):
            a, b = both.step(base, more)
            c, d = one.step(base), two.step(more)
            assert (a.pop == c.pop).all() and (a.alone == c.alone).all()
        assert f or (b.pop == d.pop).all()


def test_families_are_consistent_and_move_together():
    """배우자는 서로를 가리키고, 부부와 미성년 자녀는 언제나 같은 지역에 산다."""
    pop, m = toy()
    f = kin()
    w = World(pop, 2020, GROUP, family=f)
    want = (pop.reshape(R, 2, AGES)[:, :, 30:] * np.array([0.6, 0.1])[None, :, None]).sum()
    assert abs(w.partnered(2020)[0].sum() / want - 1) < 0.06  # 시험 인구는 작아서 맞는 짝이 없는 사람이 조금 있다
    region = lambda s: s >> 9 & 1023
    for t in tables(m, 25):
        w.step(t)
    pairs = kids = born = 0
    for k in range(0, 64, 5):
        for i in range(w.size(k)):
            s = w.peek(k, i)
            if not s >> 19 & 1:
                continue
            j = w.kin(k, i, mate=True)
            if j >= 0:
                o = w.peek(k, j)
                assert w.kin(k, j, mate=True) == i and (s ^ o) >> 8 & 1
                if o >> 19 & 1:
                    pairs += 1
                    assert region(s) == region(o)
            e = w.kin(k, i)
            if e >= 0:
                mom = w.peek(k, e)
                assert mom >> 8 & 1 and 15 <= (s & 255) - (mom & 255) <= 50
                if 145 - (s & 255) < 19 and mom >> 19 & 1:
                    kids += 1
                    born += (s & 255) > 120
                    assert region(s) == region(mom)
    assert pairs > 1000 and kids > 300 and born > 300


def test_browser_engine_is_identical(tmp_path):
    """브라우저 엔진이 확률표 만들기부터 결과까지 한 명도 다르지 않아야 한다. 다시 돌려 본 일생도 전체 결과와 맞아야 한다."""
    subprocess.run(["make", "-s", "web/core.wasm"], cwd=ROOT, check=True)
    pop, m = toy()
    p, f = policy(1.3, 0.5), kin()
    np.cumsum(pop.reshape(-1).astype(np.uint64)).tofile(tmp_path / "cum")
    for n in TYPES:
        getattr(m, n).tofile(tmp_path / n)
    for n in FAMILY:
        getattr(f, n).tofile(tmp_path / n)
    p.birth.astype(np.float32).tofile(tmp_path / "policy_birth")
    for n, x in zip(("rule_group", "rule_from", "rule_to"), p.rules[0]):
        np.asarray(x).astype(np.uint8).tofile(tmp_path / n)
    subprocess.run(["node", ROOT / "tests/web_parity.mjs", tmp_path, str(R), "8", "2", "12", "5", "2020", "0.5"], check=True)
    w = World(pop, 2020, GROUP, seed=5, paired=True, family=f)
    for a, b in zip(tables(m, 12), tables(m, 12, p)):
        res = w.step(a, b)
    mine = np.concatenate([np.concatenate([y.pop.reshape(-1), y.born, y.dead, y.moved_in, y.moved_out, y.arrived, y.gone, y.alone]) for y in res])
    assert (np.fromfile(tmp_path / "out", np.uint32) == mine).all()
