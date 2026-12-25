"""화면이 읽을 파일을 만든다: web/data/model.bin(모형과 처음 인구), web/data/meta.json(이름, 지도, 채점표)."""
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from experiments.backtest import SCORED, panel  # noqa: E402
from experiments.family import world  # noqa: E402
from experiments.seal import half_widths  # noqa: E402
from sim import family, model  # noqa: E402
from sim.engine import FAMILY, TYPES  # noqa: E402

BASE, YEARS = 2025, 25
OUT = ROOT / "web/data"


def map_paths():
    """시군구 경계(미터)를 화면 좌표의 SVG 경로로 바꾼다."""
    g = json.loads((ROOT / "data/map.geojson").read_text())
    rings = {f["properties"]["r"]: [r for p in (f["geometry"]["coordinates"] if f["geometry"]["type"] == "MultiPolygon"
             else [f["geometry"]["coordinates"]]) for r in p] for f in g["features"]}
    # 울릉도는 본토에서 멀어 지도를 줄이므로 안쪽으로 당겨 그린다.
    ulleung = panel.regions.index("경상북도 울릉군")
    rings[ulleung] = [[[x - 105_000, y] for x, y in r] for r in rings[ulleung]]
    xy = np.array([p for r in rings.values() for ring in r for p in ring])
    x0, y1 = xy[:, 0].min(), xy[:, 1].max()
    k = 1000 / (xy[:, 1].max() - xy[:, 1].min())
    paths, centers = [], []
    for i in range(len(panel.regions)):
        d = ""
        best = max(rings[i], key=lambda r: abs(area(r)))
        for r in rings[i]:
            pts = [(round((x - x0) * k, 1), round((y1 - y) * k, 1)) for x, y in r]
            d += "M" + "L".join(f"{a:g} {b:g}" for a, b in pts[:-1]) + "Z"
        paths.append(d)
        c = np.array(best).mean(0)
        centers.append([round((c[0] - x0) * k, 1), round((y1 - c[1]) * k, 1)])
    return paths, centers, round((xy[:, 0].max() - x0) * k)


def area(r):
    a = np.array(r)
    return ((a[:-1, 0] * a[1:, 1]) - (a[1:, 0] * a[:-1, 1])).sum() / 2


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    k, f, start = world(BASE)
    m = family.settle(model.fit(k, YEARS), k, f)
    pop = panel.pop[BASE]
    parts, table, at = [], {}, 0
    # 처음 인구는 누적 인원(64비트)으로, 나머지는 core/sim.h의 Model 배열 그대로 싣는다.
    arrays = {"cum": np.cumsum(pop.reshape(-1).astype(np.uint64)), **{n: getattr(m, n) for n in TYPES}, **{n: getattr(f, n) for n in FAMILY}}
    arrays["pop"] = pop.reshape(-1).astype(np.uint32)
    del arrays["cum"]  # pop에서 바로 구할 수 있어 싣지 않는다
    assert arrays["flow"].max() < 65536
    arrays["flow"] = arrays["flow"].astype(np.uint16)
    for n, a in arrays.items():
        raw = a.tobytes()
        raw += b"\0" * (-len(raw) % 8)
        table[n] = [at, a.size, a.dtype.name]
        parts.append(raw)
        at += len(raw)
    (OUT / "model.bin").write_bytes(b"".join(parts))

    paths, centers, width = map_paths()
    bt = pd.read_csv(ROOT / "results/backtest.csv")
    br = pd.read_csv(ROOT / "results/backtest_regions.csv.gz")
    br = br[br.method == "한 명씩"]
    iv = pd.read_csv(ROOT / "results/intervals.csv")
    past = {}
    for (t, r), g in br.groupby(["origin", "region"]):
        past.setdefault(str(t), {})[r] = g.sort_values("horizon").predicted.astype(int).tolist()
    cover = iv.groupby("level")[["n", "inside"]].sum()
    hw = half_widths()
    meta = {
        "base": BASE, "R": len(panel.regions), "G": m.G, "Y": m.Y, "arrays": table,
        "regions": panel.regions, "paths": paths, "centers": centers, "mapWidth": width, "scored": SCORED.tolist(),
        "alone": start.elders().tolist(),
        "ageEdge": model.MOVE_EDGE.tolist(),
        "history": {str(y): panel.pop[y].sum((1, 2)).astype(int).tolist() for y in range(2010, BASE + 1)},
        "past": {t: [p.get(r) for r in panel.regions] for t, p in past.items()},
        "score": [{"method": a, "horizon": int(h), **{c: round(float(v), 2) for c, v in g[["mape", "median", "age_cells"]].mean().items()}}
                  for (a, h), g in bt.groupby(["method", "horizon"])],
        "coverage": {str(l): round(v.inside / v.n * 100, 1) for l, v in cover.iterrows()},
        "halfWidth": {str(h): [round(float(hw[h, z]), 4) for z in range(3)] for h in range(1, 12)},
    }
    (OUT / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, separators=(",", ":")))
    print({p.name: p.stat().st_size for p in OUT.iterdir()})


if __name__ == "__main__":
    main()
