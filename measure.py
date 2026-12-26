"""Rebuild timing tables, run a fresh ID search, or replay given inputs."""
import argparse
from pathlib import Path
import sys

from emulator import CORE_BUILD, Emulator, GAMES, naming_phase, timer_origin
from finder import HOME, MIN_F2, ROUTE, Profile, read_json, replay, verify_batch, write_json


def collect(game, path, output, n_start=1550, n_stop=3450):
    if output.exists():
        raise ValueError("输出文件已经存在，请换一个文件名。")
    if not 1 <= n_start <= n_stop <= 20000:
        raise ValueError("采样数量应满足 1 ≤ 起点数 ≤ 终点数 ≤ 20000。")
    starts, stops, phases = [], [], []
    with Emulator(game, path) as em:
        first = em.boot()
        anchor = em.state()
        for i in range(n_start):
            before = em.state()
            starts.append(em.begin_name())
            em.type_name()
            phases.append(naming_phase(em.state(), em.english))
            em.restore(before)
            em.step()
            if i % 100 == 0:
                print(f"进入取名 {i+1} / {n_start}", flush=True)
        em.restore(anchor)
        em.begin_name()
        em.type_name()
        em.step(MIN_F2 - 131)
        for j in range(n_stop):
            before = em.state()
            if timer_origin(before) != starts[0]:
                raise ValueError("Timer1 起点发生了变化。")
            stops.append((em.confirm_name() + starts[0]) & 65535)
            em.restore(before)
            em.step()
            if j % 100 == 0:
                print(f"退出取名 {j+1} / {n_stop}", flush=True)
    write_json(output, dict(version=CORE_BUILD, game=game, sha1=GAMES[game][1], first=first,
                            starts=starts, stops=stops, phases=phases, route=ROUTE, verified=[], cold=[]))


def main():
    parser = argparse.ArgumentParser(description="火叶 TIDFinder 实验工具")
    parser.add_argument("game", choices=GAMES)
    parser.add_argument("--rom", type=Path, help="本地 GBA 或 ZIP，可沿用桌面版设置")
    cmds = parser.add_subparsers(dest="cmd", required=True)
    cmd = cmds.add_parser("table", help="从头采集起点和终点")
    cmd.add_argument("output", type=Path)
    cmd.add_argument("--starts", type=int, default=1550)
    cmd.add_argument("--stops", type=int, default=3450)
    cmd = cmds.add_parser("replay", help="从冷启动独立复验")
    for name in ("f1", "f2"):
        cmd.add_argument(name, type=int)
    cmd = cmds.add_parser("search", help="按目标 TID 搜索并做冷启动复验")
    cmd.add_argument("tid", type=int)
    cmd.add_argument("--limit", type=int, default=128)
    cmd.add_argument("--blind", action="store_true", help="不使用已有的精确命中记录")
    a = parser.parse_args()
    path = a.rom or read_json(HOME / "games.json", {}).get(a.game)
    if not path:
        parser.error("请指定 --rom 文件。")
    if a.cmd == "table":
        collect(a.game, path, a.output, a.starts, a.stops)
        return 0
    profile = Profile.load(a.game, cached=False)
    if a.cmd == "replay":
        pair = a.f1, a.f2
    else:
        if a.limit < 1:
            parser.error("验证数量需为正数。")
        if a.blind:
            profile.known.clear()
            profile.cold.clear()
        candidates = profile.search(a.tid)
        pair = next((r.pair for r in candidates if r.actual == a.tid), None)
        if pair is None:
            plan = profile.plan(candidates, a.tid)[:a.limit]
            for i, (r, v) in enumerate(verify_batch(profile, path, plan, a.tid, lambda: False), 1):
                print(f"{i:3}  {r.f1} / {r.f2}  预测 {r.predicted:05d}  实测 {v:05d}", flush=True)
                if v == a.tid:
                    pair = r.pair
        if pair is None:
            print("本轮未找到精确命中。")
            return 1
    t = replay(profile, path, *pair)
    print(f"{GAMES[a.game][0]}  F1={pair[0]}  F2={pair[1]}  TID={t:05d}")
    return int(a.cmd == "search" and t != a.tid)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ValueError, RuntimeError, OSError) as exc:
        sys.exit(str(exc))
