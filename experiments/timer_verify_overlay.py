"""Check exactly the four existing paths against unmodified FireRed + direct CPU tracing."""
import argparse
import csv
import hashlib
import json

from experiments.timer_probe import (A, START, PROBE, OUT, FRAME, actor, open_core,
                                     read_frame, setup, trainer_id, u16)
from experiments.timer_mailbox import decode, SIZE
from experiments.timer_overlay import stage, TEST, OVERLAY, BASE, BASE_SHA1, ASM
from experiments.timer_wait_build import FIELDS7

BOX = 0x21000 + 0x3fe00
FIELDS = ("vblank", "vb_store", "key_cycle", "key_value", "key_reads", "key_vb",
          "held_write", "new_write", "repeat_write", "raw_write", "sound_begin", "sound_end")
CASES = ("A1", "B1", "down_late_A", "down_late_B")


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def measure(probe, cases):
    with open_core(True, 0, probe=PROBE.parent / "trace7", fields=FIELDS7, test_overlay=probe) as em:
        root = bytearray(setup(em, 2673))
        require(root[0x1c22c] == 0, "unexpected initial RFU")
        root[0x1c22c] = 1
        em.restore(bytes(root))
        common = []
        for f in range(588):
            key = A if f < 3 or 90 <= f < 93 else START if 130 <= f < 133 else 0
            rec = read_frame(em, key)
            require(rec["starts"] == int(f == 24) and not rec["stops"], ("entry", f))
            if f == 24:
                start = rec
            common.append(rec)
        pivot = em.state()
        results = {}
        for name, row in cases.items():
            em.restore(pivot)
            frames = common.copy()
            wait = int(row["input"]) - 588
            width = int(row["width"])
            for i in range(25 + wait):
                rec = read_frame(em, A if wait <= i < wait+width else 0)
                frames.append(rec)
            snap = em.state()
            require(rec["stops"] == 1 and not rec["starts"], "missing timer stop")
            require(actor(em, snap) == ("bbff", 0) and snap[0x1c22c] == 1, "wrong player/RFU")
            require((start["start"], rec["first_tick"], trainer_id(snap)) ==
                    tuple(int(row[key]) for key in ("start", "read", "tid")), ("CPU edge mismatch", name))
            require((rec["first_tick"]-start["start"]) & 65535 == trainer_id(snap), "duration")
            packet = snap[BOX:BOX+SIZE]
            if probe:
                t = decode(packet)
                require(not t["issues"], t)
                require(t["start_phase"] == start["start"]-start["vblank"]+FRAME, "start calibration")
                require(t["read_phase"] == rec["first_tick"]-rec["vblank"]+FRAME, "read calibration")
                require(t["start"]["vb"] == start["start_vb"] and t["read"]["vb"] == rec["first_vb"],
                        "VBlank mismatch")
                require(start["first_tick"] - start["start"] == t["entry_lag"] and
                        rec["ref0"] - rec["first_tick"] == t["exit_lag"], "bracket mismatch")
                require(rec["first_pc"] == 0x080000e4 and rec["first_line"] == int(row["read_line"]),
                        "first CPU read location")
                require(rec["ref1"] - rec["vblank"] + FRAME == 86017, "reference clock")
                require(rec["dma0"] and not start["dma0"], "DMA outside post-read window")
                require(t["tid"] == trainer_id(snap), "packet does not match gTrainerId")
                for offset, field in ((0x600, "ie"), (0x608, "ime"), (0x4ba, "dma0")):
                    require(u16(snap, offset) == t["read"][field], ("restore", field, u16(snap, offset)))
            else:
                require(not rec["dma0"] and not start["reads"] and rec["reads"] == 1, "stock timer")
            em.step(180)
            late = em.state()
            require(actor(em, late) == ("bbff", 0) and trainer_id(late) == trainer_id(snap), "player lost")
            if probe:
                require(packet == late[BOX:BOX+SIZE], "mailbox lost")
            results[name] = frames, packet
    return results


def verify(export=False):
    sha = stage()
    with (OUT / "fixed_edges.csv").open(encoding="utf-8-sig") as f:
        cases = {r["arm"]: r for r in csv.DictReader(f) if r["arm"] in CASES}
    require(tuple(cases) == CASES, "controls changed")
    baseline = measure(False, cases)
    measured = measure(True, cases)
    result = dict(original=BASE_SHA1, local_sha256=sha, stage="mGBA only",
                  assembly_sha256=hashlib.sha256(ASM.read_bytes()).hexdigest(),
                  fields=FIELDS, cases={})
    for name in CASES:
        original = baseline[name][0]
        frames, packet = measured[name]
        require(len(frames) == len(original), "frame count")
        for i, (x, y) in enumerate(zip(original, frames)):
            for k in FIELDS:
                require(x[k] == y[k], (name, i, k, x[k], y[k]))
        wait = frames[24]["wait1"] - original[24]["wait1"]
        period = original[24]["wait2"] - original[24]["wait1"]
        require(wait == 288 and period == 16 and original[24]["wait_last"] == frames[24]["wait_last"],
                "non-integral wait perturbation")
        t = decode(packet)
        r = dict(entry_cycle=frames[24]["start"], read_cycle=frames[-1]["first_tick"],
                 stock_stop=original[-1]["stop"], probe_stop=frames[-1]["stop"],
                 wait_change=wait, wait_period=period, checked_frames=len(frames), raw=packet.hex(),
                 **{k:t[k] for k in ("frames","tid","start_phase","read_phase","tm0_check","entry_lag","exit_lag")})
        result["cases"][name] = r
        print(name, r["tid"], r["start_phase"], r["read_phase"], r["checked_frames"], "OK")
    if export:
        require(hashlib.sha1(BASE.read_bytes()).hexdigest() == BASE_SHA1, "base changed")
        payload = TEST.read_bytes()
        require(hashlib.sha256(payload).hexdigest() == sha, "staged file changed")
        OVERLAY.parent.mkdir(exist_ok=True, parents=True)
        if not OVERLAY.exists():
            with OVERLAY.open("xb") as f:
                f.write(payload)
        require(OVERLAY.read_bytes() == payload, "existing local overlay differs")
        (OUT / "timer1_overlay.json").write_text(json.dumps(result, indent=2)+"\n", encoding="utf8")
        print(sha, OVERLAY)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--export-local", action="store_true")
    verify(parser.parse_args().export_local)
