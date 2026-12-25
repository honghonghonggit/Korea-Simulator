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
    text = (ROOT / "README.md").read_text(encoding="utf-8")
    for tag, body in (("score", "\n" + "\n".join(score) + "\n"), ("cover", "\n" + "\n".join(cover) + "\n"),
                      ("known", f"5년 뒤 {known[5]:.2f}%, 10년 뒤 {known[10]:.2f}%")):
        text = re.sub(f"(<!--{tag}-->).*?(<!--/{tag}-->)", lambda x: x[1] + body + x[2], text, flags=re.S)
    (ROOT / "README.md").write_text(text, encoding="utf-8")


if __name__ == "__main__":
    main()
