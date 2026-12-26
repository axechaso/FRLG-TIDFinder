"""Offline trace for testing possible freshness markers around ReadKeys."""
from experiments.timer_marker_build import FIELDS4
from experiments.timer_probe import *
from experiments.timer_predict import diff, write_csv
from collections import Counter

def step_rng(n,steps):
    for _ in range(steps):n=(1103515245*n+24691)&0xffffffff
    return n

def run():
    path=OUT/"markers.csv"
    if path.exists():raise ValueError("already measured")
    rows=[]
    with open_core(True,0,probe=PROBE.parent/"trace4",fields=FIELDS4) as em:
        root=setup(em,2673)
        for x,width,target in [(2673,2,11469),(2674,2,11302),(2673,3,11479),(2674,3,11312)]:
            em.restore(root);em.step(x-2673)
            for f in range(613):
                key=next((k for n,k in ((0,A),(90,A),(130,START),(588,A)) if n<=f<n+width),0)
                d=read_frame(em,key)
                base=d['vblank']-FRAME
                r=dict(x=x,width=width,f=f,vb=d['key_vb'],button=d['key_value'])
                for k in ('vb_store','sound_end','rng_first','key_cycle','new_write','repeat_write','held_write','rng_last','arrow','cursor','read'):
                    r[k]=diff(d[k],base) if d[k] else None
                for k in ("rng_count","rng_before","rng_value","lr_first","lr_last"):r[k]=d[k]
                r['chain']=int(step_rng(d["rng_before"],d["rng_count"])==d["rng_value"])
                rows.append(r)
            result=trainer_id(em.state())
            print(x,width,result,Counter((r['rng_count'],r['lr_first'],r['lr_last'],r['chain']) for r in rows[-523:-24]),flush=True)
            if result!=target:raise ValueError("probe altered result")
    write_csv(path,rows)
if __name__=="__main__":run()