"""Isolated SELECT checks. Run: python -m experiments.select_timing [fr|lg|us]."""
import argparse
import csv
import sys

from emulator import Emulator, GAMES
from finder import HOME, Profile, read_json

SELECT = 1 << 2  # Libretro joypad index. mGBA Lua uses the GBA key mask.
CASES = ((), (180,), (181,), (230,), (180, 230), (180, 230, 280))
HEADER = ("game", "F1", "F2", "SELECT_count", "SELECT_at_F2", "timer_start", "naming_tid", "new_game_tid")


def measure(key):
    path = read_json(HOME / "games.json", {})[key]
    profile = Profile.load(key, cached=False)
    f1, f2 = profile.first + 453, 587
    for taps in CASES:
        # Replay the entire route independently. Except SELECT, all input
        # indices (including the final A) are identical across cases.
        with Emulator(key, path, render=True) as em:
            em.step(f1 - em.boot())
            origin = em.begin_name()
            if origin != profile.starts[f1 - profile.first]:
                raise ValueError("取名起始时钟不一致。")
            em.type_name()
            cursor = 131
            for frame in taps:
                em.step(frame - cursor)
                em.step(1, SELECT)
                cursor = frame + 1
            em.step(f2 - cursor)
            tid = em.confirm_name()
            active = em.finish(tid)
            yield (key, f1, f2, len(taps), " ".join(map(str, taps)), origin,
                   f"{tid:05d}", f"{active:05d}")


def main():
    parser = argparse.ArgumentParser(description="保持 F1、F2 和主角名不变，逐次冷启动核对 SELECT。")
    parser.add_argument("game", choices=GAMES, nargs="?")
    options = parser.parse_args()
    writer = csv.writer(sys.stdout, lineterminator="\n")
    writer.writerow(HEADER)
    for key in ([options.game] if options.game else GAMES):
        for record in measure(key):
            writer.writerow(record)
            sys.stdout.flush()


if __name__ == "__main__":
    main()
