"""Compare two predictions against the same independent TIDs. No profile updates."""
import argparse
import csv
from itertools import groupby
from pathlib import Path
from statistics import mean
import sys

from emulator import GAMES
from finder import HOME, MIN_F2, Profile, delta, measure_window, read_json

DATA = Path(__file__).with_suffix(".csv")
COLUMNS = ["game", "F1", "F2", "observed", "raw", "corrected", "raw_error", "corrected_error"]


def record(p, a, b, tid):
    row = p.at(a, b)
    if row.actual is not None:
        raise ValueError("留出样本不应出现在内置实测表中。")
    i = a - p.first
    raw = (p.stops[i + b - MIN_F2] - p.starts[i]) & 65535
    return [p.key, a, b, tid, raw, row.predicted, delta(tid, raw), delta(tid, row.predicted)]


def validation_groups():
    with DATA.open(encoding="utf-8", newline="") as f:
        reader = csv.reader(f)
        if next(reader) != COLUMNS:
            raise ValueError("样本文件格式不符。")
        for k, rows in groupby(reader, key=lambda r: r[0]):
            p = Profile.load(k, cached=False)
            yield p, [[k, *map(int, r[1:])] for r in rows]


def main():
    parser = argparse.ArgumentParser(description="用固定留出样本核验 8 帧修正")
    parser.add_argument("--remeasure", action="store_true", help="使用本机登记的游戏文件重新实测所有样本")
    args = parser.parse_args()
    paths = read_json(HOME / "games.json", {}) if args.remeasure else {}
    for p, saved in validation_groups():
        if args.remeasure:
            rows = [p.at(r[1], r[2]) for r in saved]
            values = measure_window(p, paths[p.key], rows, lambda: False)
            results = [record(p, *r.pair, value) for r, value in values]
        else:
            results = [record(p, *r[1:4]) for r in saved]
        if results != saved:
            raise ValueError(f"{GAMES[p.key][0]} 的结果与固定样本不符。")
        print(GAMES[p.key][0], len(saved), "组", flush=True)
        for col, name in [(-2, "原模型"), (-1, "修正后")]:
            e = [abs(r[col]) for r in results]
            print(f"{name}  平均绝对误差 {mean(e):.2f}  最大 {max(e)}  "
                  f"误差 ≤ 8 有 {sum(x <= 8 for x in e)}  误差 > 100 有 {sum(x > 100 for x in e)}")


if __name__ == "__main__":
    sys.exit(main())
