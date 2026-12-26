"""Check timing with a character A instead of OK. No Timer1 exits on either arm."""
from experiments.timer_inverse import *

def planned():
    p=json.loads((OUT/"inverse_plan.json").read_text())['bins']
    return [p[str(t)][j] for j in (0,1) for t in TARGETS if j==0 or t not in (520,24680)]

def experiment(cases=None,label="shadow"):
    path=OUT/(label+".csv")
    if path.exists():raise ValueError("already measured")
    if cases is None:cases=planned()
    rows=[]
    with open_core(True,0) as em:
        for x,state in schedule(em):
            for y in sorted({r["y"] for r in cases if r["x"]==x}):
                for arm in ("ok_idle","char_idle","char_A"):
                    em.restore(state)
                    em.step(2,A);em.step(88);em.step(2,A);em.step(38)
                    em.step(2,START if arm=="ok_idle" else 0)
                    em.step(y-x-132)
                    em.step(2,A if arm=="char_A" else 0)
                    em.step(22)
                    e=read_frame(em,0)
                    if e["reads"] or e["stops"] or e['key_value'] or e["key_reads"]!=1:raise ValueError("unexpected confirmation")
                    scan=next(t["min_phase"] for t in cases if t['x']==x and t['y']==y)
                    low=irq_window(e)
                    rows.append(dict(x=x,y=y,arm=arm,scan=scan,estimate=low,shift=low-scan if low else None,
                        pre_mix=diff(e['sound_begin'],e['irq_first']),mix_length=diff(e['sound_end'],e['sound_begin']),
                        key_delay=diff(e['key_cycle'],e['sound_end']),dma3=e['dma3'],irq_mask=e['irq_mask']))
                print(x,y,[(v["arm"],v["shift"],v["pre_mix"]) for v in rows[-3:]],flush=True)
    write_csv(path,rows)
if __name__=="__main__":experiment()