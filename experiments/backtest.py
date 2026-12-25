"""과거 채점. 기준 연도까지의 자료만 주고 그 뒤를 예측시켜 실제 주민등록 인구와 비교한다.

모든 방법이 같은 기준 연도, 같은 자료, 같은 시군구를 쓴다. 모형의 '최근 몇 해를 볼지'와 코호트 변화율의
'최근 몇 해를 볼지'는 2019년까지의 결과만 보고 정했고(--tune), 그 뒤 연도의 채점에는 손대지 않았다.
세종시는 2012년에 새로 생겨 과거 자료가 이어지지 않으므로 채점에서 뺀다.
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from sim import expected, model  # noqa: E402
from sim.data import Panel  # noqa: E402
from sim.engine import World  # noqa: E402

FIRST, LAST = 2014, 2025
MODEL_YEARS, CCR_YEARS, TREND_YEARS = 1, 5, 1
panel = Panel()
SCORED = np.array([r != "세종특별자치시" for r in panel.regions])


def same(k, h):
    return [k.pop[k.year]] * h


def trend(k, h, n=TREND_YEARS):
    """시군구 총인구가 최근 n년과 같은 비율로 계속 변한다."""
    now, old = k.pop[k.year], k.pop[k.year - n]
    g = (now.sum((1, 2)) / old.sum((1, 2))) ** (1 / n)
    return [now * (g ** (i + 1))[:, None, None] for i in range(h)]


def ccr(k, h, n=CCR_YEARS):
    """코호트 변화율법. 작년 a세가 올해 a+1세로 이어진 비율을 그대로 되풀이한다. 시군구 추계에서 널리 쓰는 간단한 방법이다."""
    ys = range(k.year - n + 1, k.year + 1)
    after, before = sum(k.pop[y] for y in ys), sum(k.pop[y - 1] for y in ys)
    c = np.zeros_like(after)
    c[:, :, 1:-1] = after[:, :, 1:-1] / np.maximum(before[:, :, :-2], 1)
    c[:, :, -1] = after[:, :, -1] / np.maximum(before[:, :, -2:].sum(-1), 1)
    women = lambda p: p[:, 1, 24:45].sum(1)
    baby = after[:, :, 0] / np.maximum(women(before), 1)[:, None]
    p, out = k.pop[k.year], []
    for _ in range(h):
        q = np.zeros_like(p)
        q[:, :, 1:-1] = p[:, :, :-2] * c[:, :, 1:-1]
        q[:, :, -1] = p[:, :, -2:].sum(-1) * c[:, :, -1]
        q[:, :, 0] = women(p)[:, None] * baby
        p = q
        out.append(p)
    return out


def cells(k, h, n=MODEL_YEARS):
    r, p, out = model.fit(k, n).rates(), k.pop[k.year], []
    for _ in range(h):
        p = expected.step(p, r)
        out.append(p)
    return out


def people(k, h, seed=1):
    """이 프로젝트의 엔진으로 전 국민을 한 명씩 돌린다."""
    r = model.fit(k, MODEL_YEARS).tables()
    w = World(k.pop[k.year].astype(np.uint32), k.year, model.GROUP_TABLE, seed=seed)
    return [w.step(r).pop.astype(float) for _ in range(h)]


METHODS = {"변화 없음": same, "최근 추세": trend, "코호트 변화율": ccr, "한 명씩": people}


def grade(p, actual):
    a, b = p.sum((1, 2))[SCORED], actual.sum((1, 2))[SCORED]
    e = np.abs(a / b - 1) * 100
    return {"mape": e.mean(), "median": np.median(e), "within5": (e < 5).mean() * 100,
            "age_cells": np.abs(p - actual)[SCORED].sum() / actual[SCORED].sum() * 100,
            "national": (p.sum() / actual.sum() - 1) * 100}


def tune():
    rows = []
    for t in range(FIRST, 2019):
        k = panel.until(t)
        for n in (1, 2, 3, 4) if t == 2014 else (1, 2, 3, 4, 5):
            for name, f in (("모형", cells), ("코호트 변화율", ccr), ("최근 추세", trend)):
                for h, p in enumerate(f(k, 2019 - t, n), 1):
                    rows.append({"방법": name, "본 햇수": n, "기준": t, "h": h, **grade(p, panel.pop[t + h])})
    d = pd.DataFrame(rows)
    d = d[(d["본 햇수"] <= 4) | (d["기준"] > 2014)]
    common = d[(d["기준"] > 2014)]
    print(common.groupby(["방법", "본 햇수"])[["mape", "median", "age_cells"]].mean().round(3).to_string())


def known_rates(t, h):
    """그해의 실제 사망·출산·이동 통계를 알려 줬을 때. 인구 자료로 되맞추는 보정은 끄므로, 서로 다른 통계가
    한 사람 단위 규칙으로 이어 붙여도 맞아떨어지는지를 본다. 남는 오차는 모형과 자료 탓이다."""
    p, out = panel.pop[t], []
    for y in range(t + 1, t + h + 1):
        k = panel.until(y)
        birth = np.zeros_like(p)
        birth[:, 1] = model.fertility(k, 1)[:, None] * model.birth_curve(k)
        p = model.one_year(p, model.mortality(k, 1), birth, model.flow_rates(k, 1))
        out.append(p)
    return out


def intervals(region):
    """예측 범위 채점. 범위는 기준 연도까지 이미 채점이 끝난 예측들이 틀린 폭으로만 정한다.

    같은 앞날(h년 뒤)을 예측했던 과거 오차를 인구 규모 세 등급으로 나눠 크기 순으로 세우고 90% 지점을 쓴다.
    """
    d = region[region.method == "한 명씩"].copy()
    d["error"] = np.log(d.actual / d.predicted)
    d["target"] = d.origin + d.horizon
    base = {(t, r): v for t in range(FIRST, LAST) for r, v in zip(panel.regions, panel.pop[t].sum((1, 2)))}
    d["size"] = np.digitize([base[t, r] for t, r in zip(d.origin, d.region)], [50_000, 300_000])
    rows = []
    for (t, h), now in d.groupby(["origin", "horizon"]):
        past = d[(d.horizon == h) & (d.target <= t)]
        if past.empty:
            continue
        for z in range(3):
            e, x = np.sort(past.error[past["size"] == z].abs()), now[now["size"] == z]
            for level in (0.5, 0.8, 0.9):
                half = e[min(len(e) - 1, int(np.ceil((len(e) + 1) * level)) - 1)]
                rows.append((t, h, z, level, half, len(x), int((x.error.abs() <= half).sum())))
    return pd.DataFrame(rows, columns=["origin", "horizon", "size", "level", "half_width", "n", "inside"])


def main():
    rows, region = [], []
    for t in range(FIRST, LAST):
        k = panel.until(t)
        for name, f in METHODS.items():
            for h, p in enumerate(f(k, LAST - t), 1):
                act = panel.pop[t + h]
                rows.append({"method": name, "origin": t, "horizon": h, **grade(p, act)})
                for i in np.flatnonzero(SCORED):
                    region.append((name, t, h, panel.regions[i], round(p[i].sum()), int(act[i].sum())))
    pd.DataFrame(rows).round(4).to_csv(ROOT / "results/backtest.csv", index=False)
    pd.DataFrame(region, columns=["method", "origin", "horizon", "region", "predicted", "actual"]).to_csv(
        ROOT / "results/backtest_regions.csv.gz", index=False)
    region = pd.DataFrame(region, columns=["method", "origin", "horizon", "region", "predicted", "actual"])
    iv = intervals(region)
    iv.round(5).to_csv(ROOT / "results/intervals.csv", index=False)
    g = iv.groupby(["level", "horizon"])[["n", "inside"]].sum()
    print((g.inside / g.n * 100).round(1).unstack(0).to_string())
    g = iv.groupby("level")[["n", "inside"]].sum()
    print((g.inside / g.n * 100).round(1).to_string())
    known = pd.DataFrame([{"origin": t, "horizon": h, **grade(p, panel.pop[t + h])}
                          for t in range(FIRST, LAST) for h, p in enumerate(known_rates(t, LAST - t), 1)])
    known.round(4).to_csv(ROOT / "results/known_rates.csv", index=False)
    print(known[known.horizon.isin([1, 3, 5, 10])].groupby("horizon")[["mape", "median", "age_cells", "national"]].mean().round(2).to_string())
    d = pd.DataFrame(rows)
    print(d[d.horizon.isin([1, 3, 5, 10])].groupby(["horizon", "method"])[["mape", "median", "within5", "age_cells"]].mean().round(2).to_string())


if __name__ == "__main__":
    tune() if "--tune" in sys.argv else main()
