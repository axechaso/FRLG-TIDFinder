"""Diagnostic mGBA instrumentation for the VBlank busy loop, not the production core."""
from experiments import timer_dma_build as dma
from experiments.timer_dma_build import argparse, Path, build3

FIELDS7 = dma.FIELDS6 + "wait0 wait1 wait2 wait_last wait_count".split()


def patch(src):
    dma.patch(src)
    p = src / "src/gba/memory.c"
    body = p.read_text(encoding="utf8")
    needle = "uint32_t GBALoad16(struct ARMCore* cpu, uint32_t address, int* cycleCounter) {"
    if body.count(needle) != 1:
        raise ValueError(needle)
    body = body.replace(needle, needle + """
    if (address==0x0300239c && cpu->gprs[15]==0x080008be) {
        ft.wait_last=mTimingCurrentTime(&((struct GBA*)cpu->master)->timing);
        switch (ft.wait_count++) {
        case 0: ft.wait0=ft.wait_last; break;
        case 1: ft.wait1=ft.wait_last; break;
        case 2: ft.wait2=ft.wait_last; break;
        }
    }""")
    p.write_text(body, encoding="utf8")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("archive", type=Path)
    ap.add_argument("dest", type=Path)
    ap.add_argument("--cmake", default="cmake")
    ap.add_argument("--ninja", default="ninja")
    args = ap.parse_args()
    build3.FIELDS = FIELDS7
    build3.patch = patch
    build3.build(args.archive, args.dest, args.cmake, args.ninja)
