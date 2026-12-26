"""Post-hoc follow-up to round two. Only vary START and final A by one game poll."""
from experiments.timer_rfu import *

def run():
    path=OUT/"mixed.csv"
    if path.exists():raise ValueError("already measured")
    rows=[];events=[]
    with open_core(True,0,probe=PROBE.parent/"trace5",fields=FIELDS5) as em:
        root=bytearray(setup(em,2673))
        if root[0x1c22c]!=0:raise ValueError("wireless state")
        root[0x1c22c]=1
        for start in (130,131):
            for n in (588,589):
                for width in ("3333","3336"):
                    r,t=cell(em,bytes(root),2673,2673+n,width,start_frame=start)
                    f=next(v for v in t if v["f"]==n)
                    print(start,n,width,r["tid"],r["read_phase"],r["keytick"],flush=True)
                    rows.append(dict(**r,start_frame=start,delta_from_ref=delta(r["tid"],11395)))
                    events.extend(dict(**d,start_frame=start) for d in t)
    write_csv(path,rows)
    write_csv(OUT/"mixed_events.csv",events)
if __name__=="__main__":run()