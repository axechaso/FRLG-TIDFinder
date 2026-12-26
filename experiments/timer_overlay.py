"""Build an offline Timer1 probe from a verified, local English Switch FireRed.
Do not commit or distribute the generated game file. Writes only in the lab.
"""
import hashlib
from pathlib import Path
import struct
import subprocess
from tempfile import TemporaryDirectory

from experiments.timer_probe import SRC, LAB, PROBE, ROOT

BASE = SRC / "pokefirered_switch.gba"
BASE_SHA1 = "baa452d0b24629dd7782cfc07a8984085dde1311"
ASM = ROOT / "switch-plugin/timer1/edges.s"
ARM = LAB / "clockwork/host/opt/devkitpro/devkitARM/bin"
WORK = PROBE.parent / "timer1-local"
TEST = WORK / "test.gba"
OVERLAY = WORK / "sd/atmosphere/contents/0100554023408000/romfs/FireRed_e.gba"
CODE = 0xf00000


def assemble():
    with TemporaryDirectory(dir=PROBE.parent) as tmp:
        obj = Path(tmp) / "edges.o"
        elf = Path(tmp) / "edges.elf"
        out = Path(tmp) / "edges.bin"
        def arm(name, *args):
            return subprocess.run([ARM / ("arm-none-eabi-" + name + ".exe"), *args],
                                  capture_output=False, stdout=subprocess.PIPE, check=True).stdout
        arm("as", "-mcpu=arm7tdmi", "-mthumb", "-o", obj, ASM)
        arm("ld", "-Ttext=0x08f00000", "-e", "start_entry", "-o", elf, obj)
        arm("objcopy", "-O", "binary", "-j", ".text", elf, out)
        table = arm("nm", "--defined-only", elf).decode().splitlines()
        symbols = {line.split()[-1]: int(line.split()[0], 16) for line in table if line.strip()}
        return out.read_bytes(), symbols


def branch(pc, dst):
    off = dst - pc - 4
    if off & 1 or not -(1 << 22) <= off < (1 << 22):
        raise ValueError("invalid Thumb BL")
    return struct.pack("<HH", 0xf000 | ((off >> 12) & 2047), 0xf800 | ((off >> 1) & 2047))


def image():
    rom = bytearray(BASE.read_bytes())
    if len(rom) != 0x1000000 or hashlib.sha1(rom).hexdigest() != BASE_SHA1:
        raise ValueError("Only the verified English Switch FireRed revision is supported")
    code, symbols = assemble()
    if (rom[0xd0:0x100] != b"\xff"*48 or set(rom[CODE:CODE+len(code)]) != {255}
            or rom[0xa1118:0xa111c] != branch(0xa1118, 0x568)
            or rom[0xa17dc:0xa17e0] != branch(0xa17dc, 0x574)):
        raise ValueError("unexpected prefix or occupied padding")
    # Two WS0 destinations with original instruction alignment. The D0 load
    # references the same register via a relocated literal; no extra operation
    # until after the TM1 write (D4) and TM1 read (E0), respectively.
    rom[0xd0:0xda] = struct.pack("<H", 0x4907) + rom[0x56a:0x56e] + struct.pack("<HH", 0x4b04, 0x4718)
    rom[0xdc:0xe6] = rom[0x574:0x57a] + struct.pack("<HH", 0x4902, 0x4708)
    struct.pack_into("<III", rom, 0xe8, symbols["start_entry"] | 1, symbols["read_entry"] | 1, 0x04000106)
    struct.pack_into("<I", rom, 0xf8, 0x04000104)
    rom[0xa1118:0xa111c] = branch(0xa1118, 0xd0)
    rom[0xa17dc:0xa17e0] = branch(0xa17dc, 0xdc)
    rom[CODE:CODE+len(code)] = code
    return bytes(rom)


def stage():
    payload = image()
    TEST.parent.mkdir(exist_ok=True, parents=True)
    TEST.write_bytes(payload)
    return hashlib.sha256(payload).hexdigest()


if __name__ == "__main__":
    print(stage(), TEST)
