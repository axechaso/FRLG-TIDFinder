"""Reconstruct the two sound intervals using only stored packets."""
import csv
import json
from experiments.timer_ns_sound_pair import RUN, OUT, FROZEN, PLAN, split
from experiments.timer_ns_evidence import ARCHIVE as PREVIOUS, clocks, settings
import hashlib

ARCHIVE=OUT/"ns_sound_raw"


def summary(path):
    raw=(path/"plan.json").read_bytes()
    if hashlib.sha256(raw).hexdigest()!=FROZEN or raw!=PLAN.read_bytes():
        raise ValueError("changed plan")
    plan=json.loads(raw)
    result=[]
    for arm in plan["inputs"]:
        p=path/f"trial-{arm['round']}.json"
        if not p.is_file() or not p.stat().st_size:continue
        trial=json.loads(p.read_text(encoding="utf8"))
        if trial["arm"]!=arm or trial["plan_hash"]!=FROZEN:raise ValueError("arm mismatch")
        row=dict(trial=arm["round"],arm=arm["arm"],status=trial["status"],
                 seed=f"{trial.get('seed',0):04X}",story=trial.get("story"))
        if trial.get("completed"):
            row.update(split(trial,plan))
            base=json.loads((PREVIOUS/f"trial-{arm['reference']}.json").read_text(encoding="utf8"))
            original=clocks(base["packet"],settings()["calibration"])
            for edge in ["start","read"]:
                if row[edge]!=original[edge+"_phase"]:row["failed"].append(edge+"_phase")
            if row["before"] is not None:
                row["after"]=row["before"]+row["window"]
                row["readback"]=row["after"]+row["tail"]
                if row["readback"]!=row["read"]:raise ValueError("split")
        result.append(row)
    delta={}
    if len(result)==2 and all(r.get("failed")==[] for r in result):
        for key in ("before","window","tail","read"):
            emu=plan["emulator"]["total" if key=="read" else key]
            hardware=result[1][key]-result[0][key]
            delta[key]=dict(emulator=emu,hardware=hardware,difference=hardware-emu)
        for key in ("emulator","hardware","difference"):
            if sum(delta[stage][key] for stage in ("before","window","tail"))!=delta["read"][key]:
                raise ValueError("segment sum")
    return result,delta


def archive():
    a=summary(RUN)
    if len(a[0])!=2:raise ValueError("incomplete")
    ARCHIVE.mkdir(exist_ok=True)
    for source in RUN.glob("*.json"):
        dest=ARCHIVE/source.name
        if not dest.is_file():
            with dest.open("xb") as f:f.write(source.read_bytes())
        if source.read_bytes()!=dest.read_bytes():raise ValueError("archive")
    if summary(ARCHIVE)!=a:raise ValueError("replay failed")
    with (OUT/"ns_sound_results.csv").open("w",encoding="utf8",newline="") as f:
        w=csv.DictWriter(f,fieldnames=list(dict.fromkeys(k for r in a[0] for k in r)))
        w.writeheader()
        w.writerows(a[0])
    return a


if __name__=="__main__":
    print(summary(ARCHIVE if ARCHIVE.exists() else RUN))
