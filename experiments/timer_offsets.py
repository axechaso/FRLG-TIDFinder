"""Calibrate the post-confirmation clock against direct Timer1 reads in the RFU arm."""
from experiments.timer_rfu import *
from experiments.timer_probe import read_frame

def offsets():
    out=OUT/"offsets.csv"
    if out.exists():raise ValueError("already measured")
    rows=[]
    with open_core(True,0,probe=PROBE.parent/"trace5",fields=FIELDS5) as em:
        branch=bytearray(setup(em,2673))
        if branch[0x1c22c]!=0:raise ValueError("unexpected RFU")
        branch[0x1c22c]=1
        for x,width in [(2673,3),(2674,6)]:
            em.restore(bytes(branch));em.step(x-2673)
            em.step(3,A);em.step(87);em.step(3,A);em.step(37);em.step(3,START);em.step(588-133)
            a=read_frame(em,A)
            em.step(width-1,A);em.step(24-width)
            b=read_frame(em,0)
            if b["reads"]!=1 or b['read_vb']-a['key_vb']!=24:raise ValueError("exit frame")
            tid=trainer_id(em.state())
            for n in range(25,65):
                d=read_frame(em,0)
                vb=d['key_vb']
                v=game_steps(tid,d['rng_value'],200)
                prev=game_steps(tid,d['rng_before'],200)
                rows.append(dict(x=x,width=width,tid=tid,n=n,vb=vb,pressed=a['key_vb'],read=b['read_vb'],
                    rng_calls=d['rng_count'],before=prev,after=v,
                    early_offset=2*(vb-a['key_vb'])-prev if prev is not None else None,
                    late_offset=2*(vb-a['key_vb'])-v if v is not None else None))
    write_csv(out,rows)
    print({(r["early_offset"],r["late_offset"],r["rng_calls"]) for r in rows if r["n"]>=42})
if __name__=="__main__":offsets()