"""Offline clock/seed audit. No console, no automated input, no rewritten forecasts."""
import csv
from collections import Counter
import hashlib
import json
from pathlib import Path
from experiments.timer_ns_evidence import ARCHIVE, OUT, rows, settings, clocks, signed
from experiments.timer_ns_sound_report import ARCHIVE as SOUND, summary
from experiments.timer_mailbox import unpack, FRAME
from experiments.switch_cold import read_nx

TITLE_TABLE = OUT.parents[2]/"ten-lines-frlg-held-items/public/generated/fr_eng_nx.bin"


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def title_rows():
    rows_by_seed={k:[] for k in (0xe475,0x2cee)}
    for row in read_nx(TITLE_TABLE)["mono_h_a"]:
        if row.seed in rows_by_seed:rows_by_seed[row.seed].append(row)
    if any(len(v)!=1 for v in rows_by_seed.values()):
        raise ValueError("Seed row is not unique")
    target=rows_by_seed[0x2cee][0]
    for directory in (OUT/"ns_phase_setup",ARCHIVE,SOUND):
        for path in sorted(directory.glob("*.json")):
            if "plan" in path.name:continue
            d=read(path)
            row=rows_by_seed[d["seed"]][0]
            timeline=d["timeline"]
            i,=[i for i,q in enumerate(timeline) if q.get("command")=="clickSeq +A,W2100,-A"]
            p=timeline[i]
            s=p["sound"]
            if s["rng"]!=p["rng"]:raise ValueError("inconsistent RNG copies")
            yield dict(record=path.relative_to(OUT).as_posix(), seed=f"{row.seed:04X}",
                index=row.index, row_delta=row.index-target.index, table_ms=row.ms,
                table_delta_ms=row.ms-target.ms, vb=p["vb"], rng=p["rng"], task=p["task"],
                song=s["song"], clock=s["clock"], counter=s["counter"], beat=s["beat_origin"],
                pcm=s["pcm_origin"], c15=s["c15_origin"], keys=p["keys"],held=p["held"],
                vb_consistent=p["consistent"],attempt=p["attempt"],rtt_ms=p["rtt"],
                late_ms=p["late_ms"],send_ms=p["send_ms"],next_vb=timeline[i+1]["vb"],
                actual_edge=None,sha256=hashlib.sha256(path.read_bytes()).hexdigest())


def title_counts(data):
    groups={}
    for r in data:
        key=tuple(r[k] for k in ("vb","rng","task","song","clock","counter","beat","pcm","c15","keys","held"))
        groups.setdefault(key,Counter())[r["seed"]]+=1
    return groups


def segment_rows():
    # Epoch is VBlank of the read frame. Use positive intervals modulo
    # 2^16 for differences within one window, signed residuals across runs.
    with (OUT/"ns_sound_emulator.csv").open(encoding="utf8") as f:
        em={r["arm"]:r for r in csv.DictReader(f)}
    measured=list(rows(ARCHIVE))
    raw_sound,_=summary(SOUND)
    output=[]
    for arm,label,i in (("A","A1",1),("B","down_late_A",3)):
        game=measured[i-1]
        if not game["qualified"]:raise ValueError("unqualified edge")
        for source in ("mGBA","Switch"):
            a=em[label] if source=="mGBA" else game
            n=game["n"]
            start,read_at,tid=(int(a[k]) for k in ("start_phase","read_phase","tid"))
            if (n*FRAME+read_at-start)&65535!=tid:raise ValueError("elapsed cycles")
            before=mix=tail=None
            if source=="mGBA":
                before,mix,tail=(int(a[k]) for k in ("before","mix_window","tail"))
                if before+mix!=int(a["after"]):raise ValueError("wrong mGBA reference")
            else:
                sr=next(r for r in raw_sound if r["arm"]==arm)
                if sr.get("failed")==[]:
                    packet=read(SOUND/f"trial-{sr['trial']}.json")["packet"]
                    edge=unpack(bytes.fromhex(packet["raw"])[64:],b"T1R1")
                    check=clocks(packet,settings()["calibration"])
                    if (check["start_phase"],check["read_phase"],edge.value)!=(start,read_at,tid):
                        raise ValueError("sound trial changed edges")
                    mix=(edge.after-edge.before)&65535
                    tail=(tid-edge.after)&65535
                    before=read_at-tail-mix
            if mix is not None and (min(before,mix,tail)<0 or before+mix+tail!=read_at):
                raise ValueError("bad split")
            output.append(dict(arm=arm,source=source,n=n,start=start,before=before,window=mix,tail=tail,
                               read=read_at,tid=tid,forecast=game["forecast"] if source=="Switch" else None))
    return output


def closure(data):
    em_a,ns_a,em_b,ns_b=data
    def diff(field):
        return signed((ns_b[field]-ns_a[field])-(em_b[field]-em_a[field]))
    error=signed(ns_b["tid"]-ns_b["forecast"])
    if ns_a["forecast"]!=ns_a["tid"] or signed(ns_a["tid"]+em_b["tid"]-em_a["tid"]-ns_b["forecast"]):
        raise ValueError("not the original forecast")
    if diff("n") or diff("start") or diff("read")!=error or diff("tid")!=error:
        raise ValueError("clock identity does not close")
    parts=("before","window","tail")
    return dict(frame_residual=diff("n"),start_residual=diff("start"),
                read_residual=diff("read"),tid_residual=error,
                segment_residuals={k:diff(k) if ns_b[k] is not None else None for k in parts})


def write(name,data):
    with (OUT/name).open("w",encoding="utf8",newline="") as f:
        w=csv.DictWriter(f,fieldnames=list(data[0]))
        w.writeheader()
        w.writerows(data)


if __name__=="__main__":
    t=list(title_rows())
    s=segment_rows()
    print(title_counts(t))
    print(closure(s))
    write("ns_title_review.csv",t)
    write("ns_cycle_review.csv",s)
