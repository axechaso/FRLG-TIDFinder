"""Offline inverse experiment. No game ID reads in the idle/start scan.
A/male, English Switch ROM under mGBA only. First three widths fixed at 2.
"""
from experiments.timer_predict import setup, open_core, read_frame, diff, FRAME, SEED, OUT, cell, write_csv, delta, A, START
from pathlib import Path
import csv, hashlib, json, sys

TARGETS=(12345,65535,0,520,24680,10000)
X0=2705
XS=range(X0,X0+32*8,8)
Y0=XS[-1]+320
Y1=Y0+1600
DIGITS="0123456789abcdefg"
def write_once(path,data):
    with path.open("x",encoding="utf8") as stream:json.dump(data,stream,indent=1)
    print(path.name,hashlib.sha256(path.read_bytes()).hexdigest(),flush=True)

def schedule(em):
    root=setup(em,X0)
    for x in XS:
        em.restore(root)
        em.step(x-X0)
        yield x,em.state()

def irq_window(e):
    # Exclude a second DMA regime observed at gaps 370+.
    gap=diff(e['key_cycle'],e['sound_end'])
    irq=diff(e['irq_first'],e['vblank']-FRAME)
    offset=irq-9+gap-352
    if e['irq_count']!=2 or e['irq_mask']!=5 or e['dma3']!=2048 or not (0<=offset<16 and gap>=352 and irq>=9):
        return None
    return diff(e['sound_end'],e['irq_first'])+9+352+1465

def phases():
    starts=[];idle=[]
    with open_core(True,0) as em:
        for x,state in schedule(em):
            em.restore(state)
            em.step(2,A);em.step(22)
            e=read_frame(em,0)
            if e['starts']!=1 or e["reads"]:raise ValueError("unexpected start")
            starts.append(dict(x=x,start_phase=diff(e["start"],e['vblank']-FRAME),vb=e['start_vb']))
            if x!=X0:continue
            em.step(65);em.step(2,A);em.step(38);em.step(2,START)
            em.step(Y0-X0+24-132)
            for y in range(Y0,Y1):
                e=read_frame(em,0)
                if e['reads'] or e['svc_calls'] or e['key_value'] or e['key_reads']!=1:raise ValueError("idle")
                idle.append(dict(y=y,low=irq_window(e),vb=e['key_vb'],
                                 gap=diff(e['key_cycle'],e['sound_end']),irq=diff(e['irq_first'],e['vblank']-FRAME),
                                 mix=diff(e['sound_end'],e['irq_first']),dma3=e['dma3']))
    return starts,idle

def candidates(starts,idle,targets):
    bins={tid:[] for tid in targets}
    for m in idle:
        if m['low'] is None:continue
        for a in starts:
            n=m["y"]-a["x"]
            if m['vb']-a['vb']!=n:raise ValueError("elapsed frame count")
            lower=(n*FRAME+m['low']-a['start_phase'])%65536
            for target in bins:
                index=(target-lower)%65536
                if index<16:
                    bins[target].append(dict(target=target,x=a['x'],y=m["y"],f2=n,start_phase=a["start_phase"],
                                             min_phase=m['low'],lower_tid=lower,slot=index))
    return bins

def scan():
    if (OUT/"inverse_plan.json").exists():raise ValueError("already planned")
    starts,idle=phases()
    bins=candidates(starts,idle,TARGETS)
    write_csv(OUT/"starts.csv",starts)
    write_csv(OUT/"idle.csv",idle)
    print({t:len(v) for t,v in bins.items()})
    for target in bins:
        # Rank by minimum F2, independent of any confirm outcome.
        bins[target].sort(key=lambda r:(r['f2'],r['x']))
        print(target,bins[target][:1])
    write_once(OUT/"inverse_plan.json",dict(rom="switch",name="A",gender="male",seed=SEED,
        selection="shortest F2 then x, one anchor per target even if its result is unusable",
        anchor_width="2222",adjustment="-5 per frame, fit only 2673/3261, use 3..16 frames for blind tests",bins=bins))

def measure(plans):
    results=[];events=[]
    with open_core(True,0) as em:
        for x,state in schedule(em):
            for (a,y,w) in plans:
                if a!=x:continue
                r,t=cell(em,state,x,y,w)
                results.append(r);events.extend(t)
    if len(results)!=len(plans):raise ValueError("missing results")
    return results,events

def pick(c,anchor):
    gap=(anchor["tid"]-c["lower_tid"])%65536
    change=(3*(c["target"]-anchor["tid"]))%16  # -5*3 == 1 mod 16
    status="predicted"
    if anchor['start_phase']!=c['start_phase'] or gap>=16:status="off_window"
    elif change==0:status="already_in_anchor"
    elif change==15:status="out_of_range"
    return dict(**c,baseline=anchor["tid"],gap=gap,width="222"+DIGITS[2+change] if change<15 else None,
                hold=2+change,status=status)

def calibrate():
    path=OUT/"inverse_frozen.json"
    if path.exists():raise ValueError("already frozen")
    bins=json.loads((OUT/"inverse_plan.json").read_text())['bins']
    chosen=[bins[str(t)][0] for t in TARGETS]
    plans=sorted(set((c["x"],c["y"],"2222") for c in chosen))
    rows,events=measure(plans)
    write_csv(OUT/'inverse_calibration.csv',rows)
    write_csv(OUT/'inverse_calibration_events.csv',events)
    by={(r['x'],r['y']):r for r in rows}
    result=[pick(c,by[c['x'],c['y']]) for c in chosen]
    for r in result:print(r["target"],r["baseline"],r["gap"],r["hold"],r["status"])
    write_once(path,result)

def validate():
    if (OUT/"inverse_test.csv").exists():raise ValueError("already measured")
    frozen=json.loads((OUT/"inverse_frozen.json").read_text())
    trials={(r["x"],r["y"],r["width"]):r for r in frozen if r["status"]=="predicted"}
    rows,events=measure(list(trials))
    for r in rows:
        p=trials[r['x'],r['y'],r["width"]]
        r.update(target=p["target"],hold=p["hold"],baseline=p["baseline"],err=delta(r['tid'],p["target"]))
        print(r['target'],r['x'],r['f2'],r['hold'],r['tid'],r['err'])
    write_csv(OUT/"inverse_test.csv",rows)
    write_csv(OUT/"inverse_test_events.csv",events)

if __name__=="__main__":
    {"scan":scan,"fit":calibrate,"test":validate}[sys.argv[1]]()
