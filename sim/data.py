"""data/panel.npz와 이동 표를 읽고, 기준 연도 뒤의 자료를 잘라 낸다."""
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
FLOW_EDGE = [0, 10, 20, 30, 40, 50, 60, 70, 101]


@dataclass
class Known:
    """기준 연도(year)까지 알 수 있는 자료만 담는다. 예측 코드는 이것만 받는다."""
    year: int
    pop: dict    # 연도 -> [지역, 성, 나이] 연말 인구
    flow: dict   # 연도 -> [성, 나이대, 출발, 도착]
    death: dict  # 연도 -> [지역, 성, 5세 묶음]
    mother_age: dict  # 연도 -> 엄마의 평균 출산 나이


class Panel:
    def __init__(self):
        z = np.load(ROOT / "data/panel.npz", allow_pickle=False)
        flow = np.load(ROOT / "data/raw/flow.npy", mmap_mode="r")
        self.regions = pd.read_csv(ROOT / "data/regions.csv").name.tolist()
        self.pop = {int(y): z["pop"][i].astype(float) for i, y in enumerate(z["pop_years"])}
        self.death = {int(y): z["death"][i].astype(float) for i, y in enumerate(z["death_years"])}
        self.mother_age = dict(pd.read_csv(ROOT / "data/mother_age.csv").itertuples(index=False))
        self.flow = {int(y): flow[i] for i, y in enumerate(z["flow_years"])}

    def until(self, year):
        cut = lambda d: {y: v for y, v in d.items() if y <= year}
        return Known(year, cut(self.pop), cut(self.flow), cut(self.death), cut(self.mother_age))
