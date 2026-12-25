"""README의 점수 부분을 results/에서 만든다. 손으로 고치지 않는다."""
import re
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
HORIZONS = [1, 3, 5, 10]
NAMES = {"한 명씩": "**이 시뮬레이터**", "코호트 변화율": "코호트 변화율법", "최근 추세": "최근 추세 그대로", "변화 없음": "변화 없음"}


def main():
    m = pd.read_csv(ROOT / "results/backtest.csv").groupby(["method", "horizon"])[["mape", "median"]].mean()
    score = ["| 방법 | " + " | ".join(f"{h}년 뒤" for h in HORIZONS) + " |", "|---" * 5 + "|"]
    for k, name in NAMES.items():
        score.append(f"| {name} | " + " | ".join(f"{m.mape[k, h]:.2f}% ({m['median'][k, h]:.2f})" for h in HORIZONS) + " |")
    known = pd.read_csv(ROOT / "results/known_rates.csv").groupby("horizon").mape.mean()
    c = pd.read_csv(ROOT / "results/intervals.csv").groupby("level")[["n", "inside"]].sum()
    cover = ["| 말한 확률 | 실제로 들어온 비율 |", "|---|---|"] + [f"| {l:.0%} | {r.inside / r.n:.1%} |" for l, r in c.iterrows()]
    ccr, both = m.mape["코호트 변화율", 5], m["median"]
    cell = lambda big, small: f'<td align="center" width="25%"><b>{big}</b><br>{small}</td>'
    summary = ["<table>", "<tr>", cell("5,112만 명", "표본이 아닌 전 국민"), cell("약 36초", "두 세계의 25년(4코어, 서버 없음)"),
               cell(f"{m.mape['한 명씩', 5]:.2f}%", f"5년 뒤 시군구 인구 오차(널리 쓰는 방법 {ccr:.2f}%)"),
               cell(f"{c.inside[0.9] / c.n[0.9]:.1%}", "“90% 확률”이라 한 예측이 맞은 비율"), "</tr>", "</table>"]
    other = "코호트 변화율(전국 합계 맞춤)"
    weak = ", ".join(f"{h}년 뒤 {both[other, h]:.2f}%(이 시뮬레이터 {both['한 명씩', h]:.2f}%)" for h in (5, 10))
    f = pd.read_csv(ROOT / "results/family.csv").set_index(["what", "who", "horizon"]).value
    family = (f"부부 수가 실제의 {f['부부 수 예측/실제', '가족과 함께', 5]:.1%}, 그중 아내가 20~34세인 부부는 {f['부부 수 예측/실제', '아내 20~34세', 5]:.1%}였습니다. "
              f"인구 오차는 가족을 넣어도 {f['인구 mape', '가족과 함께', 5]:.2f}%로 넣지 않았을 때({f['인구 mape', '모두 혼자', 5]:.2f}%)와 같은 수준입니다")
    text = (ROOT / "README.md").read_text(encoding="utf-8")
    for tag, body in (("summary", "\n" + "\n".join(summary) + "\n"), ("weak", weak), ("family", family), ("score", "\n" + "\n".join(score) + "\n"), ("cover", "\n" + "\n".join(cover) + "\n"),
                      ("known", f"5년 뒤 {known[5]:.2f}%, 10년 뒤 {known[10]:.2f}%")):
        text = re.sub(f"(<!--{tag}-->).*?(<!--/{tag}-->)", lambda x: x[1] + body + x[2], text, flags=re.S)
    (ROOT / "README.md").write_text(text, encoding="utf-8")


if __name__ == "__main__":
    main()
