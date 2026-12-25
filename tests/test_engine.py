from dataclasses import replace

import numpy as np

from sim import expected
from sim.engine import AGES, Rates, World, set_threads

R = 12
AGE = np.arange(AGES)
BAND = np.digitize(AGE, [20, 35, 65]).astype(np.uint8)
GROUP = np.concatenate([BAND, BAND + 4])  # 남녀가 서로 다른 이사 묶음을 쓴다


def toy(seed=0, people=400_000, birth=1.0):
    g = np.random.default_rng(seed)
    w = g.dirichlet(np.ones(R))[:, None, None] * np.exp(-((AGE - 45) / 30.0) ** 2) * np.ones((1, 2, 1))
    pop = np.round(w / w.sum() * people).astype(np.uint32)
    die = np.clip(2e-5 * np.exp(0.095 * AGE), 0, 0.5) * g.uniform(0.8, 1.2, (R, 2, 1))
    move = (0.03 + 0.12 * np.exp(-((AGE - 28) / 8.0) ** 2)) * g.uniform(0.5, 1.5, (R, 2, 1))
    gone = np.where(AGE > 90, 0.01, 0.001) * np.ones((R, 2, 1))
    arrive = np.where(AGE < 2, 0.04, 0.002) * np.ones((R, 2, 1))
    b = np.zeros((R, 2, AGES))
    b[:, 1] = 0.12 * np.exp(-((AGE - 32) / 4.5) ** 2) * g.uniform(0.7, 1.3, (R, 1)) * birth
    b[:, 1, :15] = b[:, 1, 50:] = 0
    dest = g.dirichlet(np.ones(R) * 2, (8, R))
    dest[:, np.arange(R), np.arange(R)] = 0
    dest /= dest.sum(-1, keepdims=True)
    return pop, Rates(die, gone, arrive, move, b, dest)


def test_matches_independent_calculation():
    """시드 40개의 평균이 칸 단위 계산과 같은지 본다. 지역 x 성 x 10세 묶음별 z값의 퍼짐이 1이어야 한다."""
    pop, r = toy()
    exact = pop.astype(float)
    for _ in range(10):
        exact = expected.step(exact, r, GROUP)
    runs = []
    for s in range(40):
        w = World(pop, 2020, GROUP, seed=s + 1)
        for _ in range(10):
            y = w.step(r)
        runs.append(y.pop.astype(float))
    fold = lambda x: np.add.reduceat(x, np.arange(0, AGES, 10), axis=-1)
    runs, exact = fold(np.array(runs)), fold(exact)
    ok = exact > 30
    z = ((runs.mean(0) - exact) / (runs.std(0, ddof=1) / 40**0.5))[ok]
    assert abs(z.mean()) < 0.25 and 0.85 < z.std() < 1.2 and abs(z).max() < 5


def test_threads_do_not_change_result():
    pop, r = toy()
    prints = []
    for t in (1, 2, 4):
        set_threads(t)
        w = World(pop, 2020, GROUP, seed=7)
        for _ in range(15):
            w.step(r)
        prints.append(w.fingerprint())
    set_threads(4)
    assert len(set(prints)) == 1


def test_everyone_is_accounted_for():
    pop, r = toy()
    w, before = World(pop, 2020, GROUP), int(pop.sum())
    for _ in range(20):
        y = w.step(r)
        assert int(y.pop.sum()) == before + int(y.born.sum()) + int(y.arrived.sum()) - int(y.dead.sum()) - int(y.gone.sum())
        assert y.moved_in.sum() == y.moved_out.sum()
        before = int(y.pop.sum())


def test_same_policy_changes_nobody():
    pop, r = toy()
    w = World(pop, 2020, GROUP, paired=True)
    for _ in range(15):
        a, b = w.step(r, r)
    assert (a.pop == b.pop).all() and not any(w.diff().values())


def test_policy_touches_only_people_it_can_reach():
    """출산율만 올리면 이미 있던 사람은 아무도 바뀌지 않고, 새로 태어난 사람만 늘어야 한다."""
    pop, r = toy()
    more = replace(r, move=r.move, birth=r.birth * 1.3)
    w = World(pop, 2020, GROUP, paired=True)
    for _ in range(15):
        a, b = w.step(r, more)
    d = w.diff()
    assert d["only_b"] > 0 and d["only_a"] == d["other_region"] == d["alive_differs"] == 0
    assert int(b.pop.sum()) > int(a.pop.sum())


def test_paired_world_equals_running_alone():
    """두 세계를 묶어 돌려도 각각 따로 돌린 결과와 같아야 한다."""
    pop, r = toy()
    more = replace(r, move=r.move * 0.7, birth=r.birth * 1.3)
    both, alone = World(pop, 2020, GROUP, paired=True), World(pop, 2020, GROUP)
    for _ in range(15):
        _, b = both.step(r, more)
        c = alone.step(more)
    assert (b.pop == c.pop).all()


def test_browser_engine_is_identical(tmp_path):
    import subprocess
    from pathlib import Path
    root = Path(__file__).resolve().parent.parent
    subprocess.run(["make", "-s", "web/core.wasm"], cwd=root, check=True)
    pop, r = toy()
    more = replace(r, move=r.move * 0.7, birth=r.birth * 1.3)
    r.packed(), more.packed()
    np.cumsum(pop.reshape(-1).astype(np.uint64)).tofile(tmp_path / "cum")
    GROUP.tofile(tmp_path / "group")
    for name, x in (("a", r), ("b", more)):
        for i, t in enumerate(x._t):
            t.tofile(tmp_path / f"{name}{i}")
    subprocess.run(["node", root / "tests/web_parity.mjs", tmp_path, str(R), "12", "5", "2020"], check=True)
    w = World(pop, 2020, GROUP, seed=5, paired=True)
    for _ in range(12):
        res = w.step(r, more)
    mine = np.concatenate([np.concatenate([y.pop.reshape(-1), y.born, y.dead, y.moved_in, y.moved_out, y.arrived, y.gone]) for y in res])
    assert (np.fromfile(tmp_path / "out", np.uint32) == mine).all()
