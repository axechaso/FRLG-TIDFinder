"""Extend only the non-confirming idle trace. No targets, button search or TID reads."""
from experiments.timer_refine import records
from experiments.timer_inverse import *

def extend():
    path=OUT/"idle_tail.csv"
    if path.exists():raise ValueError("already extended")
    trace=[]
    with open_core(True,0) as em:
        s=setup(em,X0)
        em.restore(s)
        em.step(2,A);em.step(88);em.step(2,A);em.step(38);em.step(2,START)
        em.step(Y1-X0+24-132)
        for y in range(Y1,Y1+1600):
            e=read_frame(em,0)
            if e['reads'] or e['svc_calls'] or e['key_value'] or e['key_reads']!=1:raise ValueError("idle")
            trace.append(dict(y=y,low=irq_window(e),vb=e['key_vb'],
                gap=diff(e['key_cycle'],e['sound_end']),irq=diff(e['irq_first'],e['vblank']-FRAME),
                mix=diff(e['sound_end'],e['irq_first']),dma3=e['dma3']))
    write_csv(path,trace)

def surface():
    idle=records("idle")+records("idle_tail")
    return [r for r in idle if r["low"]!=""]

def coverage():
    starts=records("starts")
    counts=[0]*65536
    for m in surface():
        for a in starts:
            n=m["y"]-a["x"]
            if m["vb"]-a["vb"]!=n:raise ValueError("bad duration")
            low=(n*FRAME+m['low']-a['start_phase'])%65536
            for i in range(16):counts[(low+i)%65536]+=1
    return sum(x>0 for x in counts),min(counts),max(counts)

if __name__=="__main__":
    extend()
    print("theoretical only",coverage())