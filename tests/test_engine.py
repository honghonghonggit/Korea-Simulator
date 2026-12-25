import subprocess
from pathlib import Path

import numpy as np

from sim import expected
from sim.engine import AGES, TYPES, Model, Policy, World, set_threads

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
        die=die.reshape(R, -1), gone=np.tile(np.where(AGE > 90, 0.01, 0.001), 2), arrive=np.tile(np.where(AGE < 2, 0.04, 0.002), 2),
        birth_level=g.uniform(0.7, 1.3, R), birth_curve=np.where((AGE > 14) & (AGE < 50), 0.12 * np.exp(-((AGE - 32) / 4.5) ** 2), 0),
        flow=flow, pull=np.ones((8, R)), push=size / flow.sum(-1)[band], band=band, group=GROUP)


def policy(birth=1.0, move=1.0, into=1.0):
    young, all_ = np.tile([0, 1, 0, 0], 2), np.ones(R)
    rules = [(young, all_, np.arange(R) < 3, move)] if move != 1 else []
    return Policy(np.full(R, birth), rules + ([(np.ones(8), all_, np.arange(R) == 2, into)] if into != 1 else []))


def test_matches_independent_calculation():
    """시드 40개의 평균이 칸 단위 계산과 같은지 본다. 지역 x 성 x 10세 묶음별 z값의 퍼짐이 1이어야 한다."""
    pop, m = toy()
    p = policy(1.2, 0.5, 3.0)
    exact, r, t = pop.astype(float), m.rates(p), m.tables(p)
    for _ in range(10):
        exact = expected.step(exact, r)
    runs = []
    for s in range(40):
        w = World(pop, 2020, GROUP, seed=s + 1)
        for _ in range(10):
            y = w.step(t)
        runs.append(y.pop.astype(float))
    fold = lambda x: np.add.reduceat(x, np.arange(0, AGES, 10), axis=-1)
    runs, exact = fold(np.array(runs)), fold(exact)
    ok = exact > 30
    z = ((runs.mean(0) - exact) / (runs.std(0, ddof=1) / 40**0.5))[ok]
    assert abs(z.mean()) < 0.25 and 0.85 < z.std() < 1.2 and abs(z).max() < 5


def test_threads_do_not_change_result():
    pop, m = toy()
    prints, tables = [], m.tables()
    for t in (1, 2, 4):
        set_threads(t)
        w = World(pop, 2020, GROUP, seed=7)
        for _ in range(15):
            w.step(tables)
        prints.append(w.fingerprint())
    set_threads(4)
    assert len(set(prints)) == 1


def test_everyone_is_accounted_for():
    pop, m = toy()
    w, before, t = World(pop, 2020, GROUP), int(pop.sum()), m.tables()
    for _ in range(20):
        y = w.step(t)
        assert int(y.pop.sum()) == before + int(y.born.sum()) + int(y.arrived.sum()) - int(y.dead.sum()) - int(y.gone.sum())
        assert y.moved_in.sum() == y.moved_out.sum()
        before = int(y.pop.sum())


def test_same_policy_changes_nobody():
    pop, m = toy()
    w, t = World(pop, 2020, GROUP, paired=True), m.tables()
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


def test_paired_world_equals_running_alone():
    """두 세계를 묶어 돌려도 각각 따로 돌린 결과와 같아야 한다."""
    pop, m = toy()
    base, more = m.tables(), m.tables(policy(1.3, 0.5))
    both, alone = World(pop, 2020, GROUP, paired=True), World(pop, 2020, GROUP)
    for _ in range(15):
        _, b = both.step(base, more)
        c = alone.step(more)
    assert (b.pop == c.pop).all()


def test_life_replay_matches_what_happened():
    """한 사람만 다시 살게 해서 얻은 일생의 끝이 전체를 돌린 결과와 같아야 한다. 새로 태어난 사람도 포함한다."""
    pop, m = toy(people=30_000)
    tables = m.tables(), m.tables(policy(1.3, 0.5))
    w = World(pop, 2020, GROUP, seed=3, paired=True)
    for _ in range(40):
        w.step(*tables)
    seen = 0
    for chunk in range(0, 64, 7):
        for i in range(w.size(chunk)):
            for other in (False, True):
                now = w.peek(chunk, i, other)
                life = w.life(chunk, i, tables[other], 2060, other)
                if now >> 20 & 1:
                    last = life[np.flatnonzero(life)[-1]]
                    assert last == now, (chunk, i, other)
                    seen += 1
                else:
                    assert not life.any()
    assert seen > 5000


def test_browser_engine_is_identical(tmp_path):
    """브라우저 엔진이 확률표 만들기부터 결과까지 한 명도 다르지 않아야 한다."""
    subprocess.run(["make", "-s", "web/core.wasm"], cwd=ROOT, check=True)
    pop, m = toy()
    p = policy(1.3, 0.5)
    np.cumsum(pop.reshape(-1).astype(np.uint64)).tofile(tmp_path / "cum")
    for n in TYPES:
        getattr(m, n).tofile(tmp_path / n)
    p.birth.astype(np.float32).tofile(tmp_path / "policy_birth")
    for n, x in zip(("rule_group", "rule_from", "rule_to"), p.rules[0]):
        np.asarray(x).astype(np.uint8).tofile(tmp_path / n)
    subprocess.run(["node", ROOT / "tests/web_parity.mjs", tmp_path, str(R), "8", "12", "5", "2020", "0.5"], check=True)
    w = World(pop, 2020, GROUP, seed=5, paired=True)
    a, b = m.tables(), m.tables(p)
    for _ in range(12):
        res = w.step(a, b)
    mine = np.concatenate([np.concatenate([y.pop.reshape(-1), y.born, y.dead, y.moved_in, y.moved_out, y.arrived, y.gone]) for y in res])
    assert (np.fromfile(tmp_path / "out", np.uint32) == mine).all()
