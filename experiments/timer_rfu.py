"""Isolate RFU main-loop work on a disposable in-memory copy. No hardware."""
from experiments.timer_rfu_build import FIELDS5
from experiments.timer_probe import *
from experiments.timer_predict import cell,write_csv
from experiments.timer_marker import step_rng
from experiments.timer_refine import records
from experiments.switch_cold import game_steps

def step_table():
    rows=[]
    source=records("usb_scanlines")
    for k in range(0,len(source),4):
        for a,b in zip(source[k:k+3],source[k+1:k+4]):
            rows.append(dict(host='Switch',tid=a['tid'],start=a['stage'],end=b['stage'],
                vb=b['vb']-a['vb'],steps=game_steps(a['rng'],b['rng'])))
    write_csv(OUT/"usb_rng.csv",rows)

def run():
    path=OUT/"rfu.csv"
    if path.exists():raise ValueError("already measured")
    step_table()
    rows=[];events=[]
    offset=0x19000+0x322c
    with open_core(True,0,probe=PROBE.parent/"trace5",fields=FIELDS5) as em:
        root=setup(em,2673)
        print("original RFU",root[offset],flush=True)
        if root[offset]:raise ValueError("unexpected RFU")
        for x in (2673,2674):
            for enabled in (0,1):
                branch=bytearray(root)
                branch[offset]=enabled
                em.restore(bytes(branch))
                em.step(x-2673)
                state=em.state()
                for w in ("2222","2225","3333","3336"):
                    r,t=cell(em,state,x,x+588,w)
                    pressed=[v for v in t if v["f"] in (0,90,130,588)]
                    if any(v["rng_count"]!=1+enabled for v in pressed):raise ValueError([(v['rng_count'],v["calls51"],v["calls4b"]) for v in pressed])
                    counts=[game_steps(a['rng_value'],b['rng_value']) for a,b in zip(pressed,pressed[1:])]
                    if counts[1:]!=[40*(1+enabled),458*(1+enabled)]:raise ValueError(counts)
                    if em.state()[offset]!=enabled:raise ValueError("RFU changed")
                    line=lambda v:[(160+v[k+'_phase']//1232)%228 for k in ('sound_begin','sound_end')]
                    same_vb=[v for v in t if v["f"] in (0,90,130,588)] if x==2674 else [v for v in t if v["f"] in (1,91,131,589)]
                    lines=[line(v) for v in same_vb]
                    print(x,enabled,w,r['tid'],r['start_phase'],r['read_phase'],counts,lines,flush=True)
                    rows.append(dict(**r,rfu=enabled,steps=counts,scanlines=lines,
                                     rfu_calls=sum(v['calls4b'] for v in t),samples=len(t)))
                    events.extend(dict(**d,rfu=enabled) for d in t)
    write_csv(OUT/'rfu_events.csv',events)
    write_csv(path,rows)

if __name__=="__main__":run()