"""받은 원본(data/raw)을 229개 시군구(2025년 말 경계)로 맞춰 data/panel.npz로 만든다.

원본과 받는 곳은 docs/DATA.md에 있다. 공식 합계와 어긋나면 만들지 않고 멈춘다.
"""
import io
import re
import zipfile
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
RAW = ROOT / "data/raw"
YEARS = list(range(2008, 2027))
DEATH_YEARS = list(range(2008, 2026))
FLOW_YEARS = list(range(2006, 2026))
FLOW_AGES = ["10세이하", "10대", "20대", "30대", "40대", "50대", "60대", "70대이상"]

SIDO = {"강원도": "강원특별자치도", "전라북도": "전북특별자치도", "제주도": "제주특별자치도"}
RENAMED = {
    "인천광역시 남구": "인천광역시 미추홀구", "경기도 여주군": "경기도 여주시",
    "충청남도 당진군": "충청남도 당진시", "충청남도 연기군": "세종특별자치시",
    "충청북도 청원군": "충청북도 청주시", "경상북도 군위군": "대구광역시 군위군",
    "제주특별자치도 북제주군": "제주특별자치도 제주시", "제주특별자치도 남제주군": "제주특별자치도 서귀포시",
    "경상남도 마산시": "경상남도 창원시", "경상남도 진해시": "경상남도 창원시",
    # 2026년에 갈라진 곳. 중구와 동구는 섞여 나뉘어서 2026년 채점 때 둘을 합쳐 본다.
    "인천광역시 제물포구": "인천광역시 동구", "인천광역시 영종구": "인천광역시 중구",
    "인천광역시 서해구": "인천광역시 서구", "인천광역시 검단구": "인천광역시 서구",
}
GWANGJU = {"동구", "서구", "남구", "북구", "광산구"}


def region_name(full):
    """'경기도 수원시 장안구'처럼 구가 붙은 이름도 시 단위 이름으로 돌려준다. 시도 자체면 None."""
    t = full.split()
    if not t:
        return None
    t[0] = SIDO.get(t[0], t[0])
    if t[0] == "전남광주통합특별시" and len(t) > 1:
        t[0] = "광주광역시" if t[1] in GWANGJU else "전라남도"
    if t[0] == "세종특별자치시":
        return t[0]
    if len(t) == 1 or "출장소" in t[-1]:
        return None
    return RENAMED.get(" ".join(t[:2]), " ".join(t[:2]))


def read_zip(path):
    z = zipfile.ZipFile(path)
    text = z.read(z.namelist()[0])
    skip = 0 if text.split(b"\n", 1)[0].count(b",") > 3 else 1
    d = pd.read_csv(io.BytesIO(text), encoding="cp949", index_col=False, low_memory=False, skiprows=skip)
    for c in d.columns:
        if not pd.api.types.is_numeric_dtype(d[c]):
            d[c] = d[c].astype(str).str.strip("' ")
    return d


def main():
    regions = pd.read_csv(ROOT / "data/regions.csv")
    index = {n: i for i, n in enumerate(regions.name)}
    R = len(regions)
    # 2006년 7월 전의 제주 옛 코드. 북제주군은 제주시, 남제주군은 서귀포시에 합쳐졌다.
    jeju, seogwi = index["제주특별자치도 제주시"], index["제주특별자치도 서귀포시"]
    code_to_region = {49110: jeju, 49710: jeju, 49130: seogwi, 49720: seogwi}

    pop = np.zeros((len(YEARS), R, 2, 101), np.int64)
    for k, y in enumerate(YEARS):
        p = pd.read_csv(RAW / f"pop/{y}.csv", encoding="cp949", thousands=",", dtype={0: str})
        label = p.iloc[:, 0].str.extract(r"^(.*?)\s*\((\d{10})\)")
        name = label[0].str.split().str.join(" ")
        ages = [p.loc[:, [c for c in p.columns if f"_{s}_" in c and re.search(r"_(\d+세|100세 이상)$", c)]].to_numpy()
                for s in ("남", "여")]
        assert all(a.shape[1] == 101 for a in ages), [a.shape for a in ages]
        city = {n for n in name if len(n.split()) == 2}
        for i, n in enumerate(name):
            r = region_name(n)
            if r is None:
                continue
            code_to_region[int(label[1][i][:5])] = index[r]
            # 구가 있는 시는 시 전체 줄이 따로 있으면 그 줄만 쓴다.
            if len(n.split()) == 3 and " ".join(n.split()[:2]) in city:
                continue
            if n == "세종특별자치시" and (name[:i] == n).any():
                continue
            pop[k, index[r], 0] += ages[0][i]
            pop[k, index[r], 1] += ages[1][i]
        sido = name.map(lambda n: len(n.split()) == 1 and "출장소" not in n) & ~name.duplicated()
        official = sum(a[sido].sum() for a in ages)
        assert pop[k].sum() == official, (y, pop[k].sum(), official)

    # 이동: 출발지와 도착지가 있는 표. 시군구 안에서 옮긴 것은 뺀다.
    f = pd.read_parquet(RAW / "od.parquet", filters=[("dataset", "==", "flow"), ("unit", "==", "sgg")])
    f = f[(f.ori != f.des) & (f.ageGroup != "전체") & (f.gender != "전체")]
    unknown = (set(f.ori) | set(f.des)) - set(code_to_region)
    assert not unknown, f"이름을 모르는 지역 코드 {sorted(unknown)}"
    o, d = f.ori.map(code_to_region).to_numpy(), f.des.map(code_to_region).to_numpy()
    keep = o != d
    f, o, d = f[keep], o[keep], d[keep]
    flow = np.zeros((len(FLOW_YEARS), 2, len(FLOW_AGES), R, R), np.int32)
    np.add.at(flow, (f.year.to_numpy() - FLOW_YEARS[0], (f.gender == "여성").to_numpy().astype(int),
                     f.ageGroup.map(FLOW_AGES.index).to_numpy(), o, d), f.flow.to_numpy())

    # 사망: 5세 묶음. 통계 코드는 시 전체가 0으로 끝나고 그 안의 구는 1~9로 끝난다. 시 전체 줄만 쓴다.
    bands = None
    unplaced = {}
    for k, y in enumerate(DEATH_YEARS):
        t = read_zip(RAW / f"dth/{y}.zip")
        c = list(t.columns)
        t = t[t[c[1]].isin(["남자", "여자"]) & ~t[c[3]].isin(["계", "80세 이상"])]
        v = pd.to_numeric(t[c[7]], errors="coerce").fillna(0).astype(int)
        if bands is None:
            bands = [b for b in dict.fromkeys(t[c[3]]) if b != "연령미상"]
            death = np.zeros((len(DEATH_YEARS), R, 2, len(bands)), np.int64)
        code, name = t[c[4]], t[c[5]].str.replace(r"\(.*\)", "", regex=True).str.strip()
        sido = dict(zip(code[code.str.len() == 2], name[code.str.len() == 2]))
        for cd, nm, sx, ag, n in zip(code, name, t[c[1]], t[c[3]], v):
            if len(cd) != 5 or cd[-1] != "0" or n == 0 or ag == "연령미상":
                continue
            r = region_name(f"{sido[cd[:2]]} {nm}")
            if r not in index:
                unplaced[r] = unplaced.get(r, 0) + n
                continue
            death[k, index[r], int(sx == "여자"), bands.index(ag)] += n
        national = int(v[(code == "00") & (t[c[3]] != "연령미상")].sum())
        gap = abs(int(death[k].sum()) - national) / national
        print(y, "사망", national, "지역 합", int(death[k].sum()))
        assert gap < 0.001, (y, gap, unplaced)

    # 공식 시군구별 전입·전출 합계와 이동 표가 맞는지 확인한다.
    worst = 0
    for y in range(2015, 2026):
        t = read_zip(RAW / f"mig/{y}.zip")
        c = list(t.columns)
        t = t[(t[c[2]] == "0") & (t[c[4]] == "000") & (t[c[0]].str.len() == 5)]
        t = t.assign(o=t[c[12]].astype(float) + t[c[14]].astype(float), i=t[c[11]].astype(float) + t[c[13]].astype(float))
        s = t.groupby(c[0])[["o", "i"]].sum()
        one = {}  # 구가 없는 지역만 그대로 비교된다
        for cd in s.index:
            one.setdefault(code_to_region.get(int(cd), -1), []).append(cd)
        g = flow[y - FLOW_YEARS[0]].sum((0, 1))
        for r, cds in one.items():
            if r >= 0 and len(cds) == 1 and s.o[cds[0]] > 0:
                worst = max(worst, abs(g[r].sum() - s.o[cds[0]]) / s.o[cds[0]], abs(g[:, r].sum() - s.i[cds[0]]) / s.i[cds[0]])
    print("이동 표와 공식 합계의 가장 큰 차이", worst)

    np.savez_compressed(ROOT / "data/panel.npz", pop=pop.astype(np.int32), pop_years=YEARS, flow_years=FLOW_YEARS,
                        flow_ages=FLOW_AGES, death=death.astype(np.int32), death_years=DEATH_YEARS, death_bands=bands)
    np.save(RAW / "flow.npy", flow)


if __name__ == "__main__":
    main()
