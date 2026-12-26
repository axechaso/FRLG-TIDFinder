"""Pre-keyboard timing observations on Switch English FireRed. No audio buffers."""
from collections import Counter
import json
from pathlib import Path

from switch_usb import DATA, as_id
from experiments.switch_sequence import valid_traffic

PROFILE=Path(__file__).resolve().parents[1]/"profiles"/"cold-phase.json"
INTRO_MUSIC=(0x086E8730,0x086E8900,0x086E89BC)


def target_signatures(prior,seed,index,f1,f2,watch,target):
    return {tuple(p[5:-1]) for p in prior if p[:5]==(seed,index,f1,f2,watch) and p[-1]==target}


def before_name(timeline):
    # Only scenes that precede the scheduled name action. This also makes it
    # impossible for the result screen to supply a missing timing sample.
    route=[]
    intro={}
    for p in timeline:
        if p.get("scheduled") is None:continue
        if p.get("task")=="08133C5D" and p.get("command"):break
        s=p.get("sound")
        if not s:continue
        if s.get("song") in INTRO_MUSIC:
            intro.setdefault(s["song"],s["beat_origin"])
        if s.get("song")==0x086CFEB4 and s["step"]==118:
            route.append((s["beat_origin"],s["pcm_origin"],s["c15_origin"]))
    if len(route)<2 or route[-1]!=route[-2]:return None
    if len(intro)!=len(INTRO_MUSIC):return None
    return (*route[-1],*(intro[t] for t in INTRO_MUSIC))


def history(folder=DATA,profile=PROFILE):
    hits={}
    if profile and profile.is_file():
        for p,n,*point in json.loads(profile.read_text(encoding="utf-8")):
            if len(point)==13:hits[p,n]=tuple(point)
    if not folder:return hits
    for f in sorted(folder.glob("coldtid-*.jsonl")):
        for i,line in enumerate(f.read_bytes().splitlines(),1):
            try:
                e=json.loads(line)
                if (e.get("mode")!="cold_switch" or not e.get("tid") or e.get("error")
                        or e["target_seed"]!=e["seed"] or not e.get("timeline")
                        or not valid_traffic(e)
                        or e.get("planned_base")!=2721+e["index"]-106):continue
                signature=before_name(e["timeline"])
                if signature is not None:
                    hits[f.name,i]=(e["seed"],e["index"],e["planned_f1"],e["planned_f2"],bool(e.get("watch")),
                                    e["story_presses"],*signature,as_id(e["tid"]))
            except (ValueError,KeyError,TypeError,AttributeError):
                continue
    return hits


def predict(prior,e,story,timeline):
    sig=before_name(timeline)
    if sig is None:return {"signature":None,"phase_counts":{},"phase_estimate":None}
    key=(e["target_seed"],e["index"],e["planned_f1"],e["planned_f2"],e["watch"],story,*sig)
    same=[p for p in prior if (p[:2],p[4:-1])==(key[:2],key[4:])]
    counts=Counter(f"{p[-1]:05d}" for p in same if p[:-1]==key)
    rank=counts.most_common(2)
    leader=rank[0][0] if rank and (len(rank)==1 or rank[0][1]>rank[1][1]) else None
    from experiments.switch_cold import clock_cells,clock_cross,unique_mode
    x,d=e["planned_f1"],e["planned_f2"]
    cells=clock_cells(((*p[:4],p[-1],None) for p in same),key[0],key[1],None)
    crosses=list(clock_cross(cells,x,x+d))
    cross=unique_mode(Counter(v["estimate"] for v in crosses))
    if not counts and cross is not None:leader=f"{cross:05d}"
    return dict(signature=list(sig),phase_estimate=leader,phase_counts=dict(counts),
                phase_method="history" if counts else "cross" if crosses else "unknown",phase_crosses=crosses[:16])


def save(path=PROFILE,folder=DATA):
    entries=[[p,n,*point] for (p,n),point in history(folder,None).items()]
    path.write_text(json.dumps(entries,indent=1)+"\n",encoding="utf8")
    return len(entries)

