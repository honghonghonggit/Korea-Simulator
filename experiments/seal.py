"""봉인한 예측. 아직 발표되지 않은 연말 인구를 먼저 적어 두고, 발표되면 채점한다.

파일 이름에 만든 날짜를 넣고, 한번 커밋한 파일은 고치지 않는다. 모형은 2025년까지의 자료만 쓴다.
모형을 고쳐 같은 날 다시 봉인할 때는 뒤에 붙일 이름을 준다(python experiments/seal.py v2). 둘 다 채점한다.
"""
import datetime
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "experiments"))
from backtest import panel  # noqa: E402
from sim import model  # noqa: E402
from sim.engine import World  # noqa: E402

BASE, SEEDS, YEARS = 2025, 5, 5


def main():
    path = ROOT / f"results/sealed/{datetime.date.today()}{'-' + sys.argv[1] if sys.argv[1:] else ''}.csv"
    if path.exists():
        sys.exit(f"{path.name}은 이미 봉인했다")
    m = model.fit(panel.until(BASE), YEARS)
    tables = [m.tables(year=h) for h in range(YEARS)]
    total = np.zeros((YEARS, len(panel.regions)))
    for s in range(SEEDS):
        w = World(panel.pop[BASE].astype(np.uint32), BASE, model.GROUP_TABLE, seed=s + 1)
        for h in range(YEARS):
            total[h] += w.step(tables[h]).pop.sum((1, 2)) / SEEDS
    width = half_widths()
    size = np.digitize(panel.pop[BASE].sum((1, 2)), [50_000, 300_000])
    rows = []
    for h in range(YEARS):
        for r, name in enumerate(panel.regions):
            w90 = width[h + 1, size[r]]
            rows.append((BASE + h + 1, name, round(total[h, r]), round(total[h, r] * np.exp(-w90)), round(total[h, r] * np.exp(w90))))
    path.parent.mkdir(exist_ok=True)
    pd.DataFrame(rows, columns=["year_end", "region", "predicted", "low90", "high90"]).to_csv(path, index=False)
    print(path, [int(x.sum()) for x in total])


def half_widths(level=0.9):
    """지금까지 채점이 끝난 모든 예측이 틀린 폭의 90% 지점. [몇 년 뒤, 인구 규모 등급]"""
    d = pd.read_csv(ROOT / "results/backtest_regions.csv.gz")
    d = d[d.method == "한 명씩"]
    base = {(y, r): v for y in range(2014, 2025) for r, v in zip(panel.regions, panel.pop[y].sum((1, 2)))}
    d["size"] = np.digitize([base[t, r] for t, r in zip(d.origin, d.region)], [50_000, 300_000])
    e = np.log(d.actual / d.predicted).abs()
    return e.groupby([d.horizon, d["size"]]).quantile(level, interpolation="higher")


if __name__ == "__main__":
    main()
