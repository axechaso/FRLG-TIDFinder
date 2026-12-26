"""Distinguish exact TIDs from uncertain game polls in the four transfer rounds."""
from experiments.timer_console import OUT,PLAN,frozen
from experiments.timer_usb_audit import bracket
from experiments.timer_inverse import write_csv,delta
from experiments.switch_cold import game_steps
from switch_usb import DATA
from pathlib import Path
from statistics import median
import hashlib,json,sys

SOURCE='transfer-rfu-20261226-162610-724837.jsonl'
def review(source=DATA/SOURCE):
    plans=frozen()
    events=[json.loads(x) for x in source.read_bytes().splitlines()]
    if not 0<len(events)<=len(plans):raise ValueError("rounds")
    results=[];keys=[]
    for e,p in zip(events,plans):
        if any(e[k]!=v for k,v in p.items()):raise ValueError("console plan changed")
        tid=e.get("tid")
        calls=e["read_ms"]
        downs=[]
        previous=None
        for t in e["timeline"]:
            stage=t.get("label",t.get("edge"))
            if stage not in ("进取名","首字","START","结束 A"):continue
            method,lo,hi=bracket(t) or ("unknown",None,None)
            sound=t.get("sound") or {}
            s=dict(round=e['round'],hold_ms=e['hold_ms'],tid=tid,stage=stage,kind="down" if t.get("label") else "extra",
                vb=t["vb"],new=t["keys"],held=t["held"],repeat=t["repeat"],method=method,
                conditional_low=lo,conditional_high=hi,consistent=t["consistent"],
                rng_pre=t.get("rng_pre"),rng=t.get("rng"),rfu=t.get("rfu"),arrow=t.get("arrow"),
                cursor=t.get("cursor"),before=sound.get("before"),after=sound.get("after"),
                rtt=t.get("rtt"),after_ms=t.get("after_ms"),vb_gap=None,rng_steps=None)
            if previous and previous["rng"] is not None and s["rng"] is not None:
                s.update(vb_gap=s["vb"]-previous["vb"],rng_steps=game_steps(previous["rng"],s["rng"]))
            keys.append(s)
            if s['kind']=="down":
                previous=s;downs.append(s)
        results.append(dict(round=e["round"],arm=e["arm"],hold_ms=e["hold_ms"],status=e["status"],
            seed=f"{e['seed']:04X}" if "seed" in e else None,signature=e.get("signature"),story=e.get("story_presses"),
            match=e.get("full_match"),identity=e.get('identity_verified'),tid=tid,
            basis=[s["method"] for s in downs],observed_vbs=[s['vb'] for s in downs],
            scanlines=[[s["before"],s["after"]] for s in downs],
            exact_width=None,reads=len(calls),median_ms=median(calls) if calls else None,
            max_ms=max(calls) if calls else None,slow_ms=[v for v in calls if v>=39]))
    return results,keys
def report():
    results,keys=review()
    for r in results:print(r)
    if len(results)==4:
        write_csv(OUT/'console.csv',results)
        if keys:write_csv(OUT/'console_keys.csv',keys)
        src=DATA/SOURCE
        (OUT/"console.sha256").write_text("".join(hashlib.sha256(p.read_bytes()).hexdigest()+"  "+p.name+"\n"
            for p in (src,src.with_suffix('.plans.ndjson'))),encoding="utf8")

if __name__=="__main__":report()