"""Isolated mGBA trace with separate CPU read and subsequent DMA timestamps."""
from experiments import timer_rfu_build as rfu
from experiments.timer_rfu_build import argparse, Path, build3

FIELDS6 = rfu.FIELDS5 + "first_tick first_pc first_line first_vb ref0 ref1 ref2 ref3".split()


def patch(src):
    rfu.patch(src)
    p = src / "src/gba/io.c"
    body = p.read_text(encoding="utf8")
    needle = "ft.reads++; ft.read=gba->timers[1].lastEvent;"
    if body.count(needle) != 1:
        raise ValueError(needle)
    body = body.replace(needle, """
        switch (ft.reads) {
        case 0:
            ft.first_tick=gba->timers[1].lastEvent;
            ft.first_pc=gba->cpu->gprs[15];
            ft.first_line=gba->video.vcount;
            ft.first_vb=gba->memory.iwram[frlg_vb/4];
            break;
        case 1: ft.ref0=gba->timers[1].lastEvent; break;
        case 2: ft.ref1=gba->timers[1].lastEvent; break;
        case 3: ft.ref2=gba->timers[1].lastEvent; break;
        case 4: ft.ref3=gba->timers[1].lastEvent; break;
        }
        """ + needle)
    p.write_text(body, encoding="utf8")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("archive", type=Path)
    ap.add_argument("dest", type=Path)
    ap.add_argument("--cmake", default="cmake")
    ap.add_argument("--ninja", default="ninja")
    args = ap.parse_args()
    build3.FIELDS = FIELDS6
    build3.patch = patch
    build3.build(args.archive, args.dest, args.cmake, args.ninja)
