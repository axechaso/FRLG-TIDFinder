"""Offline analysis of frozen hardware trials. Does not connect to the console."""
import csv
import json
import hashlib
from pathlib import Path
from experiments.timer_mailbox import unpack, audio_phase, elapsed, LINE, FRAME, PERIOD, REF, RELOAD
from experiments.timer_ns_pair import PLAN, RUN, FROZEN, OUT
from experiments.switch_cold import game_steps

ARCHIVE = OUT / "ns_phase_raw"


def signed(n):
    return ((n + 32768) % 65536) - 32768


def settings():
    p = PLAN.read_bytes()
    if hashlib.sha256(p).hexdigest() != FROZEN:
        raise ValueError("changed plan")
    return json.loads(p)


def clocks(packet, calibration):
    raw = bytes.fromhex(packet["raw"])
    if len(raw) != 128 or hashlib.sha256(raw).hexdigest() != packet["fingerprint"]:
        raise ValueError("changed packet")
    a = unpack(raw[:64], b"T1S1")
    b = unpack(raw[64:], b"T1R1")
    n = elapsed(b.vb, a.vb)
    t0, t1, u0, u1 = b.samples
    if (calibration["period"], calibration["line"], calibration["hblank_reference"]) != (PERIOD, LINE, REF):
        raise ValueError("reference constants")
    r = dict(vb_start=a.vb, vb_read=b.vb, n=n,
             start_index=game_steps(a.value,a.rng), read_index=game_steps(a.value,b.rng),
             seed=f"{a.value:04X}", start_rfu=a.rfu, read_rfu=b.rfu,
             start_line=a.line, read_line=b.line, start_sound=a.after, read_sound=b.after,
             start_bracket=(a.tm0_b-a.tm0_a)%PERIOD, read_bracket=(b.tm0_b-b.tm0_a)%PERIOD,
             start_lag=a.tm1, read_lag=(b.tm1-b.value)&65535, tid=b.value,
             start_to_line1=(t1-n*FRAME)&65535, read_to_line1=(t1-b.value)&65535)
    problems=[]
    if b.value != packet["word"] or elapsed(packet["vb"],b.vb)>36000:
        problems.append("stale_TID")
    for key, edge in (("start",a),("read",b)):
        if edge.status or edge.control!=128 or edge.vb!=edge.vb_after or not 160<=edge.line<225:
            problems.append(key+"_invalid")
    if b.lines!=(0,1,2,3) or ((u1-t1)&65535)!=2*LINE:
        problems.append("DMA1_spacing")
    if min(t0,u0)<RELOAD or (u0-t0)%PERIOD!=(2*LINE)%PERIOD:
        problems.append("DMA0_spacing")
    if not problems:
        # These two calculations take no Timer1 value or TID as input.
        for key,edge,delay in (("start",a,"entry"),("read",b,"exit")):
            try:
                phase = audio_phase(edge,t0,calibration[delay],spacing=calibration["bracket"])
                r[key+"_phase"] = phase
                r[key+"_clock_error"] = signed(phase-REF-LINE+r[key+"_to_line1"])
                if r[key+"_clock_error"]:
                    problems.append(key+"_disagree")
            except ValueError:
                problems.append(key+"_ambiguous")
        if "start_phase" in r and "read_phase" in r:
            r["interval"] = FRAME*n+r["read_phase"]-r["start_phase"]
            r["tm0_check"] = r["interval"] & 65535
            if r["tm0_check"] != b.value:
                problems.append("duration")
    if (r["start_lag"],r["read_lag"])!=(calibration["entry"],calibration["exit"]):
        problems.append("sample_lag")
    r["clock_flags"]=",".join(problems)
    return r


def score(report, plan, i):
    arm=plan["inputs"][i-1]
    c=plan["common"]
    if report["plan_hash"]!=FROZEN or report["arm"]!=arm:
        raise ValueError("unplanned input")
    r=dict(trial=i, arm=arm["arm"], kind=arm["kind"], forecast=arm["forecast"],
           status=report["status"], story=report.get("story"), seed=f"{report.get('seed',0):04X}")
    if r["status"]!="captured" or not report["completed"]:
        return r
    packet=report["packet"]
    route=report["route"]
    r.update(clocks(packet,plan["calibration"]))
    r.update(usb_reads=route["keyboard_reads"], residual=signed(r["tid"]-r["forecast"]))
    conditions = {
        "seed": report["seed"]==c["seed"]==int(r["seed"],16),
        "identity": packet["name"]==route["player"]==c["player"] and
                    packet["gender"]==route["gender"]==c["gender"] and
                    route["identity_verified"] and int(route["tid"])==r["tid"],
        "RFU": r["start_rfu"]==r["read_rfu"]==1,
        "story": report["story"]==c["story"],
        "music": report["signature"]==c["signature"],
        "clock": not r["clock_flags"],
        "VB": [r["vb_start"],r["vb_read"]]==arm["expected_vb"],
        "RNG": [r["start_index"],r["read_index"]]==arm["rng_steps"],
        "USB": r["usb_reads"]==0,
    }
    r["gates_failed"]=",".join(k for k,v in conditions.items() if not v)
    r["exact"]=(r["residual"]==0)
    r["qualified"]=not r["gates_failed"]
    r["score"]=("off_route" if not r["qualified"] else
                "miss" if not r["exact"] else "replay" if arm["kind"]=="replay" else "exact_new")
    return r


def rows(directory):
    plan=settings()
    for i in range(1,5):
        p=directory/f"trial-{i}.json"
        if p.is_file() and p.stat().st_size:
            yield score(json.loads(p.read_text(encoding="utf8")),plan,i)


def archive():
    ok = list(rows(RUN))
    if len(ok)!=4 or (RUN/"plan.json").read_bytes()!=PLAN.read_bytes():
        raise ValueError("not a complete frozen series")
    ARCHIVE.mkdir(exist_ok=True)
    for p in RUN.glob("*.json"):
        copy=ARCHIVE/p.name
        if not copy.exists():
            with copy.open("xb") as f:
                f.write(p.read_bytes())
        if p.read_bytes()!=copy.read_bytes():raise ValueError("changed archive")
    if list(rows(ARCHIVE))!=ok:raise ValueError("replay mismatch")
    with (OUT/"ns_phase_results.csv").open("w",encoding="utf8",newline="") as f:
        w=csv.DictWriter(f,fieldnames=list(dict.fromkeys(k for row in ok for k in row)))
        w.writeheader()
        w.writerows(ok)


if __name__=="__main__":
    for row in rows(ARCHIVE if (ARCHIVE/"trial-4.json").exists() else RUN):
        print(row)
