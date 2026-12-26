"""Summarise English FireRed USB experiments without connecting to a device.

No TID or confirmation-frame field is used in the acceptance tests. The first
completed reading per route is frozen, then compared to later readings only.
An input frame inferred from a held key is never marked as directly observed.
"""
from __future__ import annotations

import argparse
import csv
from collections import Counter, defaultdict
from pathlib import Path
import json

from experiments import switch_search as model, switch_phase, switch_verify as audit
from finder import delta
from switch_usb import DATA,as_id


def snapshots(seq,x,d):
    """Use pre-command snapshots only. Post-result sound always stays out."""
    selected=[]
    for nominal in (model.BASE+x-1,model.BASE+x+d-1):
        candidates=[v for v in seq if v.get("scheduled")==nominal and v.get("command")]
        if not candidates or not candidates[-1].get("sound"):
            selected.append(None)
            continue
        v=candidates[-1]
        s=v["sound"]
        if not v.get("consistent") or s.get("frame")!=v.get("vb"):
            selected.append(None)
            continue
        # Raw DMA is relative to the USB observation, not the scheduled key.
        # Keep a separate normalized view for snapshots a frame apart.
        selected.append((s["beat_origin"],s["pcm_origin"],s["c15_origin"],
                         (s["dma"]+v["vb"])%s["period"],s["song"]))
    return tuple(selected)


def extract(folder=DATA):
    folder=Path(folder)
    out=[]
    points=model.records(folder,None)
    for (file,i),r in sorted(points.items(),key=lambda pair:(pair[0][0].split("-",1)[1],pair[0][1])):
        if not file.startswith(("coldtid-","target-","gender-pilot-")):continue
        e=json.loads((folder/file).read_bytes().splitlines()[i-1])
        seq=e.get("timeline",[])
        sig=switch_phase.before_name(seq)
        entry,exit_=snapshots(seq,r.f1,r.f2)
        # For early logs only three items were stored at collection time.
        # Recompute using only the part available before entering the keyboard.
        if sig and e.get("signature") and tuple(e["signature"])!=sig[:len(e["signature"])]:
            raise ValueError(f"前置信号不一致 {file} {i}")
        labels=[(p["label"],p["vb"],p.get("observed"),p.get("inferred"),
                 p.get("held"),p.get("keys"),p.get("repeat"),p.get("event_confirmed"))
                for p in seq if p.get("label")]
        out.append(dict(file=file,round=i,player=r.player,gender=r.gender,f1=r.f1,f2=r.f2,
                        seed=e["seed"],adjust=r.adjust,watch=r.watch,tid=f"{r.observed:05d}",
                        story=e.get("story_presses"),identity=e.get("identity_verified"),
                        beat=sig[0] if sig else None,signature=sig,entry=entry,exit=exit_,
                        buttons=labels,spans=e.get("observed_spans"),direct=e.get("actual_frames"),
                        keyboard_reads=e.get("keyboard_reads"),mode=e.get("mode"),
                        down=e.get("gender_down_at")))
    return out


def path(r):
    return tuple(r[k] for k in ("player","gender","seed","f1","f2","adjust","watch","down"))


def accepted(a,b,fields):
    return path(a)==path(b) and all(a.get(k) is not None and a[k]==b.get(k) for k in fields)


POLICIES={
    "BGM":("beat",),
    "BGM+剧情":("beat","story"),
    "六项声音":("signature",),
    "六项声音+剧情":("signature","story"),
    "BGM+入场":("beat","entry"),
    "BGM+入场+结束前":("beat","entry","exit"),
    "六项声音+入场+结束前":("signature","entry","exit"),
}


def compare(pairs):
    pairs=list(pairs)
    result=[]
    for name,fields in POLICIES.items():
        selected=[(a,b) for a,b in pairs if accepted(a,b,fields)]
        same=sum(a["tid"]==b["tid"] for a,b in selected)
        missing=sum(any(a.get(k) is None or b.get(k) is None for k in fields) for a,b in pairs)
        result.append(dict(test=name,eligible=len(pairs),accepted=len(selected),same=same,
                           different=len(selected)-same,missing=missing,
                           excluded_hits=sum(a["tid"]==b["tid"] for a,b in pairs)-same))
    return result


def chronological(rows):
    anchors={}
    for r in rows:
        k=path(r)
        if k in anchors:yield anchors[k],r
        else:anchors[k]=r


def grid(rows):
    """Relative *proxies* only. Native N is unavailable from USB.

    Use F2 to remove nominal whole frames and display an arbitrary origin
    for the connected component of each graph. Contradictions have no vote.
    """
    groups=defaultdict(lambda:defaultdict(Counter))
    for r in rows:
        if (r["player"],r["gender"],r["seed"],r["beat"],r["adjust"])!=("A","male",model.SEED,338274,3.5):
            continue
        x=r["f1"]
        groups[r["watch"],x%8][x,x+r["f2"]][as_id(r["tid"])]+=1
    for (watch,phase),cells in sorted(groups.items()):
        edges=defaultdict(list)
        for (x,y),counts in sorted(cells.items()):
            if len(counts)!=1:continue
            k=(next(iter(counts))-18752*(y-x))%65536
            edges["entry",x].append((("exit",y),k))
            edges["exit",y].append((("entry",x),-k))
        values={}
        for start in sorted(edges):
            if start in values:continue
            values[start]=(0,start[1])
            queue=[start]
            for u in queue:
                for v,k in edges[u]:
                    if v not in values:
                        values[v]=((values[u][0]+k)%65536,start[1])
                        queue.append(v)
        for (x,y),counts in sorted(cells.items()):
            a=values.get(("entry",x))
            b=values.get(("exit",y))
            usable=len(counts)==1 and a is not None and b is not None and a[1]==b[1]
            error=delta(next(iter(counts)),18752*(y-x)+b[0]-a[0]) if usable else None
            yield dict(watch=watch,phase=phase,f1=x,f2=y-x,absolute_finish=y,
                       observed=dict(counts),reference=a[1] if usable else None,
                       entry_proxy=a[0] if usable else None,exit_proxy=b[0] if usable else None,
                       fit_error=error,ambiguous=len(counts)>1)


def write_csv(file,rows):
    rows=list(rows)
    if not rows:raise ValueError(f"没有记录 {file.name}")
    with file.open("w",encoding="utf-8-sig",newline="") as f:
        writer=csv.DictWriter(f,fieldnames=list(rows[0]))
        writer.writeheader()
        for row in rows:
            writer.writerow({k:json.dumps(v,ensure_ascii=False,separators=(",",":")) if
                             isinstance(v,(tuple,list,dict)) else v for k,v in row.items()})


def summarize(folder,dest):
    rows=extract(folder)
    dest=Path(dest)
    dest.mkdir(parents=True,exist_ok=True)
    write_csv(dest/"Switch-逐轮时序.csv",rows)
    write_csv(dest/"Switch-A-相对起止表.csv",grid(rows))
    primary=[r for r in rows if (r["player"],r["gender"],r["adjust"],r["beat"])==("A","male",3.5,338274)]
    held=[r for r in rows if "target-20261224-112013"<=r["file"]<"target-20261224-160424"]
    results=[]
    for batch,source in (("A男-历史对照",primary),("六组-首次取名后复测",held)):
        for line in compare(chronological(source)):
            results.append(dict(batch=batch,**line))
    write_csv(dest/"Switch-声音筛选对照.csv",results)
    return results


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--folder",type=Path,default=DATA)
    p.add_argument("--dest",type=Path,default=Path("dist"))
    args=p.parse_args()
    for line in summarize(args.folder,args.dest):
        print(line["batch"],line["test"],line["same"],"/",line["accepted"],"of",line["eligible"])


if __name__=="__main__":main()
