"""Derive relative press spacings from paired RFU Random() events, not host timestamps.
No console connection. Only an estimate conditional on two calls per stable main loop
and seven missing calls during the transition. A matching trajectory is not an atomic poll.
"""
import json
from collections import Counter
from experiments.timer_refine import records
from experiments.timer_console_report import DATA,SOURCE,OUT,write_csv,game_steps
from experiments.timer_usb_audit import load
from experiments.timer_marker import step_rng

STAGES=("进取名","首字","START","结束 A")

def age(label,p):
    delay=40 if label==STAGES[0] else 16
    key=8 if label=="START" else 1
    a=delay-p["repeat"]
    if p["held"]!=key or p["new"]!=(key if a==0 else 0) or not 0<=a<delay:return None
    return a

def distance(k0,k1,a0,a1,transition=7):
    if any(v is None for v in (k0,k1,a0,a1)):return None
    span=k1-k0+transition
    if span%2 or span<0:return None
    return span//2+a0-a1

def verify():
    n=0
    excluded=Counter()
    for file in ("rfu","mixed","wireless_calibration","wireless_test"):
        rows=records(file+"_events")
        groups={}
        for r in rows:
            if not r.get('rfu',1):continue
            k=(r['x'],r['f2'],r['width'],r.get('start_frame',130))
            groups.setdefault(k,[]).append(r)
        for (_,end,w,start),seq in groups.items():
            first=next(r for r in seq if r['f']==0)
            for r in seq:
                if not r['held']:continue
                if step_rng(r['rng_before'],2)!=r['rng_value'] or r["rng_count"]!=2:raise ValueError("RFU chain")
                label=STAGES[sum(r['f']>=t for t in (90,start,end))]
                index=game_steps(first['rng_value'],r['rng_value'],10000)
                d=distance(0,index,0,age(label,r),0 if label==STAGES[0] else 7)
                expected=(0,90,start,end)[STAGES.index(label)]
                if d is None:
                    excluded[(r["x"],2*r['f']-index)]+=1
                    continue
                if d!=expected:raise ValueError((file,w,r['f'],d,expected))
                n+=1
    return n,dict(excluded)

def relative(e):
    snaps={p["label"]:p for p in e["timeline"] if p.get("label") in STAGES}
    if set(snaps)!=set(STAGES):return None
    steps=[];ages=[];ages_vb=[];aligned=[]
    for i,label in enumerate(STAGES):
        p=snaps[label]
        if not p["consistent"] or p.get("rng") is None or p.get("rng_pre",p["rng"])!=p["rng"] or p.get("rfu",1)!=1:return None
        pos=game_steps(e["seed"],p["rng"])
        a=age(label,dict(p,new=p["keys"]))
        if pos is None or a is None:return None
        steps.append(pos);ages.append(a);ages_vb.append(p['vb']-a)
        aligned.append(pos-2*a)
    spans=[distance(steps[0],steps[j],ages[0],ages[j]) for j in range(1,4)]
    keyboard_only=distance(steps[1],steps[3],ages[1],ages[3],0)
    width_lo=ages[-1]+1
    width_hi=None
    for q in e['timeline']:
        if q.get('edge')!='结束 A' or not q['consistent'] or q.get('rng') is None or q.get("rng_pre")!=q["rng"]:continue
        elapsed=distance(steps[-1],game_steps(e["seed"],q["rng"]),ages[-1],0,0)
        if elapsed is None:continue
        if q["held"]==1 and age(STAGES[-1],dict(q,new=q["keys"]))==elapsed:width_lo=max(width_lo,elapsed+1)
        elif not q["held"]:width_hi=elapsed if width_hi is None else min(width_hi,elapsed)
    return dict(k=steps,ages=ages,key_indices=aligned,vb_minus_age=ages_vb,
                letter=spans[0],start=spans[1],f2=spans[2],letter_to_final=keyboard_only,last_min=width_lo,last_max=width_hi)

def report():
    print("mGBA held samples checked",verify())
    out=[]
    items=[(f,i,e) for f,i,e in load() if e.get("tid") is not None]
    items.extend((SOURCE,i,json.loads(s)) for i,s in enumerate((DATA/SOURCE).read_bytes().splitlines(),1))
    for f,i,e in items:
        r=relative(e)
        if not r:continue
        out.append(dict(file=f,row=i,hold_ms=e["hold_ms"],tid=e.get("tid"),**r))
    write_csv(OUT/"relative.csv",out)
    for r in out:print(r["tid"],r["key_indices"],r["letter"],r["start"],r["f2"],r["last_min"],r["last_max"])
if __name__=="__main__":report()