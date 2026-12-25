"""인구총조사의 가구 표(data/raw/house)를 229개 시군구로 맞춰 data/house.npz로 만든다.

couple: 배우자와 함께 사는 가구주 수, single: 혼자 사는 가구 수. [해, 지역, 남녀, 15~19세부터 85세 이상까지 5세 묶음]
"""
import numpy as np
import pandas as pd

from build_data import RAW, ROOT, read_zip, region_name

YEARS = [2015, 2020, 2025]
BANDS = 15


def main():
    names = pd.read_csv(ROOT / "data/regions.csv").name.tolist()
    index = {n: i for i, n in enumerate(names)}
    couple, single = (np.zeros((len(YEARS), len(names), 2, BANDS), np.int32) for _ in range(2))
    for k, y in enumerate(YEARS):
        t = read_zip(RAW / f"house/{y}.zip")
        c = list(t.columns)
        num = lambda x: pd.to_numeric(x, errors="coerce").fillna(0)  # 5가구 미만은 X로 가려져 있다
        both = sum(num(t[n]) for n in c[7:] if "부부" in n.split("_")[-1])
        alone = num(t[next(n for n in c if n.startswith("1인가구"))])
        t = t.assign(code=t[c[0]].astype(str), sex=t[c[3]], age=t[c[5]].str.strip(), both=both, alone=alone)
        sido = dict(t.loc[t.code.str.len() == 2, ["code", c[1]]].drop_duplicates().values)
        ages = [a for a in dict.fromkeys(t.age) if a not in ("합계", "15세미만")]
        assert len(ages) == BANDS, ages
        for code, name, sex, age, b, a in t.loc[t.sex.isin(["남자", "여자"]) & t.age.isin(ages), ["code", c[1], "sex", "age", "both", "alone"]].values:
            if len(code) != 5 or code[-1] != "0" and code[:2] != "29" or code[2:] in ("003", "004", "005"):
                continue
            r = index.get(region_name(f"{sido[code[:2]]} {name.strip()}"))
            assert r is not None, (code, name)
            couple[k, r, int(sex == "여자"), ages.index(age)] += int(b)
            single[k, r, int(sex == "여자"), ages.index(age)] += int(a)
        nation = t[(t.code == "00") & t.age.isin(ages) & t.sex.isin(["남자", "여자"])]
        for x, col in ((couple, "both"), (single, "alone")):
            gap = 1 - x[k].sum() / nation[col].sum()
            print(y, col, int(nation[col].sum()), "지역 합", int(x[k].sum()), f"차이 {gap:.4%}")
            assert abs(gap) < 0.005 and (x[k].sum((1, 2)) > 0).all(), [names[i] for i in np.flatnonzero(x[k].sum((1, 2)) == 0)]
    np.savez_compressed(ROOT / "data/house.npz", years=YEARS, couple=couple, single=single)


if __name__ == "__main__":
    main()
