"""Offline Timer1 packet reader. No controller commands, no USB polling during naming."""
import argparse
from dataclasses import asdict, dataclass
import hashlib
import json
from pathlib import Path
import struct

from switch_usb import TRAINER, Session, StopTest, elapsed, get_usb, output_path
from experiments.switch_soft import EN_FR, KEYBOARD

MAILBOX = TRAINER + (0x0203FE00 - 0x02020000)
SIZE = 128
PACKET = struct.Struct("<4sII10H8H6HI")
LINE = 1232
FRAME = 280896
PERIOD = 1254
RELOAD = 65536 - PERIOD
# mGBA trace7 values, fixed before hardware use. The unknown HBlank/DMA
# latency on Switch can shift both absolute phases by a common constant.
REF = 68 * LINE + 1008 + 1
START_LAG, READ_LAG = 80, 65
# From the independent 587-frame compatibility record. Frozen before ABBA.
NS_START_LAG, NS_READ_LAG = 101, 78


@dataclass(frozen=True)
class Edge:
    vb: int
    rng: int
    value: int
    line: int
    control: int
    rfu: int
    dma0: int
    dispstat: int
    ie: int
    ime: int
    flags: int
    status: int
    samples: tuple
    lines: tuple
    before: int
    after: int
    tm0_a: int
    tm1: int
    tm0_b: int
    held: int
    vb_after: int


def unpack(raw, tag):
    if len(raw) != PACKET.size:
        raise ValueError("truncated Timer1 edge")
    magic, *v = PACKET.unpack(raw)
    if magic != tag:
        raise ValueError("missing Timer1 edge " + tag.decode())
    return Edge(*v[:12], tuple(v[12:20:2]), tuple(v[13:20:2]), *v[20:])


def audio_phase(edge, ref0, lag, *, spacing=4):
    # Does not inspect the TID, TM1 sample, duration, or other edge.
    # TM0 cycles exactly 224 times per video frame for this audio mode.
    if min(edge.tm0_a, edge.tm0_b, ref0) < RELOAD:
        raise ValueError("audio timer outside the expected reload range")
    if spacing not in (4, 6) or (edge.tm0_b - edge.tm0_a) % PERIOD != spacing:
        raise ValueError("unverified CPU spacing around TM1")
    # Midpoint between the two TM0 reads. VCOUNT is read just afterwards.
    residue = (REF + edge.tm0_a + spacing // 2 - ref0) % PERIOD
    lower = (edge.line - 160) * LINE
    point = lower + (residue - lower) % PERIOD
    if not 16 <= point - lower < LINE - 16:
        raise ValueError("ambiguous scanline near a VCOUNT transition")
    return point - lag


def decode(raw):
    if len(raw) != SIZE:
        raise ValueError("expected exactly 128 bytes")
    a = unpack(raw[:64], b"T1S1")
    b = unpack(raw[64:], b"T1R1")
    n = elapsed(b.vb, a.vb)
    # Select by the two independently observed TM0 spacings, never by TID.
    widths = tuple((e.tm0_b - e.tm0_a) % PERIOD for e in (a,b))
    if widths == (6,6):
        profile, spacing, entry_lag, exit_lag = "Switch", 6, NS_START_LAG, NS_READ_LAG
    else:
        profile, spacing, entry_lag, exit_lag = "mGBA", 4, START_LAG, READ_LAG
    data = dict(profile=profile, tm0_widths=widths, start=asdict(a), read=asdict(b), frames=n, tid=b.value,
                entry_lag=a.tm1, exit_lag=(b.tm1-b.value) & 65535,
                origin="mGBA HBlank calibration, unverified on Switch")
    issues = []
    data["issues"] = issues
    if widths != (spacing, spacing):
        issues.append("unverified CPU spacing around TM1")
    for label, edge in (("start", a), ("read", b)):
        if edge.vb != edge.vb_after or not 160 <= edge.line < 225:
            issues.append(label + " edge outside one VBlank")
        if edge.control != 128 or edge.status:
            issues.append(f"{label} status {edge.status}, control {edge.control}")
        if edge.rfu != 1:
            issues.append(label + " RFU is not 1")
    if a.value != 0x2cee:
        issues.append("seed is not 2CEE")
    if n not in (588, 589):
        issues.append("outside fixed frame controls")
    if b.lines != (0, 1, 2, 3):
        issues.append("unexpected DMA scanlines")
    t0, t1, u0, u1 = b.samples
    if min(t0, u0) < RELOAD or (u0 - t0) % PERIOD != (2 * LINE) % PERIOD:
        issues.append("TM0 reference spacing")
    if (u1 - t1) & 65535 != 2 * LINE:
        issues.append("TM1 reference spacing")
    if b.status == 0 and b.lines == (0, 1, 2, 3) and (u1-t1) & 65535 == 2 * LINE:
        # If a Switch CPU instruction takes a different number of cycles, keep
        # the raw event-relative observation, without certifying TM0 or adding
        # any correction to a prediction. These values need no DMA latency.
        data["cycles_to_line1_mod"] = dict(start=(t1-n*FRAME) & 65535,
                                             read=(t1-b.value) & 65535)
    if issues:
        return data
    # No final TID is used by either TM0 estimate. This checks the measured
    # interval after the fact; it is never counted as a pre-input prediction.
    try:
        start = audio_phase(a, t0, entry_lag, spacing=spacing)
        read = audio_phase(b, t0, exit_lag, spacing=spacing)
    except ValueError as exc:
        issues.append(str(exc))
        return data
    # Independent Timer1 comparisons anchored on the line-1 HBlank.
    tm1_start = (REF + LINE + n * FRAME - t1) & 65535
    tm1_read = (REF + LINE - t1 + b.value) & 65535
    interval = n * FRAME + read - start
    data.update(start_phase=start, read_phase=read, tm1_start_mod=tm1_start,
                tm1_read_mod=tm1_read, interval=interval, tm0_check=interval & 65535,
                start_to_ref=REF-start, read_to_ref=REF-read)
    if (data["entry_lag"], data["exit_lag"]) != (entry_lag, exit_lag):
        issues.append("CPU lags differ from " + profile)
    if start & 65535 != tm1_start:
        issues.append("start clocks disagree")
    if read & 65535 != tm1_read:
        issues.append("read clocks disagree")
    if interval & 65535 != b.value:
        issues.append("elapsed cycles disagree with game")
    return data


def collect(link):
    session = Session(link)
    session.identify()
    if session.title != EN_FR or session.plugin != "2.42":
        raise StopTest("仅支持英文火红和 USB 2.42。")
    session.clock = session.game.vb
    current = session.sample()
    if current.stage != "名字确认" or current.pointer != KEYBOARD:
        raise StopTest("请停在主角名字确认框。未执行按键。")
    tid = session.confirm_result(KEYBOARD, expected_name="A", expected_gender="male")
    def snapshot():
        session.guard()
        buf = link.read((MAILBOX, SIZE), (TRAINER, 2), (session.clock, 4))
        if len(buf) != SIZE + 6:
            raise StopTest("记录读取不完整。")
        value, vb = struct.unpack_from("<HI", buf, SIZE)
        if value != tid:
            raise StopTest("游戏内 TID 在读取过程中发生变化。")
        return buf[:SIZE], vb
    first, vb0 = snapshot()
    second, vb1 = snapshot()
    session.guard()
    if first != second or elapsed(vb1, vb0) > 120:
        raise StopTest("两次记录不一致或读取跨越了重启。")
    result = dict(source="Switch USB 2.42", title=f"{EN_FR:016X}", name="A", gender="male",
                  vb=vb0, word=tid, raw=first.hex(), fingerprint=hashlib.sha256(first).hexdigest())
    try:
        result["trace"] = trace = decode(first)
        if trace["tid"] != tid or elapsed(vb0, trace["read"]["vb"]) > 36000:
            trace["issues"].append("stale or mismatched record")
    except ValueError as exc:
        result["trace"] = dict(issues=[str(exc)])
    return result


def replay(result):
    packet = result.get("packet", result)
    if "raw" not in packet:
        return dict(issues=[result.get("status", result.get("error","no measurement packet"))])
    raw = bytes.fromhex(packet["raw"])
    if hashlib.sha256(raw).hexdigest() != packet["fingerprint"]:
        raise ValueError("packet fingerprint mismatch")
    trace = decode(raw)
    if trace["tid"] != packet["word"] or elapsed(packet["vb"], trace["read"]["vb"]) > 36000:
        trace["issues"].append("stale or mismatched record")
    if "packet" in result and not (result.get("completed") and result.get("matched")):
        trace["issues"].append("incomplete or mismatched run")
    return trace


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    group = ap.add_mutually_exclusive_group(required=True)
    group.add_argument("--usb", action="store_true")
    group.add_argument("--file", type=Path)
    args = ap.parse_args()
    if args.usb:
        with get_usb() as link:
            result = collect(link)
        path = output_path("timer1-offline", ".json")
        with path.open("x", encoding="utf8") as fp:
            json.dump(result, fp, ensure_ascii=False, indent=2)
        print(path)
        trace = result["trace"]
    else:
        result = json.loads(args.file.read_text(encoding="utf8"))
        trace = replay(result)
    print(json.dumps(trace, ensure_ascii=False, indent=2))
    if trace["issues"]:
        raise SystemExit(2)


if __name__ == "__main__":
    main()
