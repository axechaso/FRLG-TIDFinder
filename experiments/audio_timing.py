"""Optional TID timing control. Run from the project root as python -m experiments.audio_timing."""
import csv
import statistics
import sys

from emulator import Emulator, GAMES, u32
from finder import HOME, delta, read_json


def series(key, path, first):
    with Emulator(key, path) as em:
        em.step(first - em.boot())
        em.begin_name()
        em.type_name()
        em.step(550 - 131)
        ready = em.state()
        # The m4a driver checks SoundInfo.ident before doing work. This is a
        # private in-memory control state. It is never used for the search table.
        addr = u32(ready, 0x19000 + 0x7FF0)
        offset = addr - 0x03000000 + 0x19000 if addr >= 0x03000000 else addr - 0x02000000 + 0x21000
        if not 0x19000 <= offset < 0x61000 or u32(ready, offset) != 0x68736D53:
            raise RuntimeError("无法定位本版本的声音驱动状态。")
        control = bytearray(ready)
        control[offset:offset + 4] = bytes(4)
        for initial in (ready, bytes(control)):
            em.restore(initial)
            ids = []
            for _ in range(65):
                branch = em.state()
                ids.append(em.confirm_name())
                em.restore(branch)
                em.step()
            yield ids


def residuals(values):
    return [delta(b, a + 18752) for a, b in zip(values, values[1:])]


def main():
    paths = read_json(HOME / "games.json", {})
    writer = csv.writer(sys.stdout, lineterminator="\n")
    writer.writerow(["game", "F1", "F2", "normal_tid", "control_tid", "normal_delta", "control_delta"])
    for key in GAMES:
        a = 2653 if key == "us" else 2093
        normal, control = series(key, paths[key], a)
        dx, dy = residuals(normal), residuals(control)
        for i, (x, y) in enumerate(zip(normal, control)):
            writer.writerow([key, a, 550+i, x, y, dx[i-1] if i else "", dy[i-1] if i else ""])
        print(key, "median absolute residual", statistics.median(map(abs, dx)),
              statistics.median(map(abs, dy)), file=sys.stderr)


if __name__ == "__main__":
    main()
