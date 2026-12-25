"""가족 부분의 과거 채점. 2020년 인구총조사까지만 보고 2025년을 맞힌 뒤 2025년 인구총조사와 비교한다.

가구 표는 2015, 2020, 2025년에만 있어 이 구간 하나만 채점할 수 있다. 결과는 results/family.csv.
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "experiments"))
from backtest import grade, people, panel  # noqa: E402
from sim import family, model  # noqa: E402
from sim.engine import World  # noqa: E402

HOUSE = np.load(ROOT / "data/house.npz")
COUPLES = dict(zip(HOUSE["years"].tolist(), HOUSE["couple"]))


def world(year, seed=1):
    k = panel.until(year)
    f = family.build(k, COUPLES[year], COUPLES[year - 5])
    return k, f, World(panel.pop[year].astype(np.uint32), year, model.GROUP_TABLE, seed=seed, family=f)


def main(start=2020, end=2025):
    k, f, w = world(start)
    old = lambda y: panel.pop[y][:, :, 65:].sum((1, 2))
    before = w.elders() / old(start)
    m = family.settle(model.fit(k, end - start), k, f)
    w = world(start, seed=2)[2]
    together = [w.step(m.tables(year=y)) for y in range(end - start)]
    single = people(k, end - start, seed=2)
    rows = []
    for h, (a, b) in enumerate(zip(together, single), 1):
        for name, p in (("가족과 함께", a.pop.astype(float)), ("모두 혼자", b)):
            rows += [(f"인구 {c}", name, h, v) for c, v in grade(p, panel.pop[start + h]).items()]
    truth = world(end, seed=3)[2]
    real, last = truth.elders() / old(end), together[-1]
    guess = last.alone / last.pop[:, :, 65:].sum((1, 2))
    for name, x in (("가족과 함께", guess), ("5년 전 비율 그대로", before)):
        rows += [("배우자 없는 노인 비율 오차(%p)", name, end - start, np.abs(x - real).mean() * 100)]
    have, now = w.partnered(end)[0], truth.partnered(end)[0]
    rows.append(("부부 수 예측/실제", "가족과 함께", end - start, have.sum() / now.sum()))
    rows += [("부부 수 예측/실제", f"아내 {lo}~{hi - 1}세", end - start, have[lo:hi].sum() / now[lo:hi].sum())
             for lo, hi in ((20, 35), (35, 50), (50, 65), (65, 80), (80, 101))]
    d = pd.DataFrame(rows, columns=["what", "who", "horizon", "value"]).round(4)
    d.to_csv(ROOT / "results/family.csv", index=False)
    print(d[d.horizon.isin([1, 3, 5])].to_string())


if __name__ == "__main__":
    main()
