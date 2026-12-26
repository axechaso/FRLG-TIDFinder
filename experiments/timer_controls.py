"""Mechanism controls kept outside the fitted and withheld sets."""
from experiments.timer_predict import *

def measure():
    rows=[];events=[]
    for nx in (False,True):
        with open_core(nx,0) as em:
            root=setup(em,2673)
            for x in (2673,2674):
                em.restore(root)
                em.step(x-2673)
                state=em.state()
                route=[(588,"2222",0),(588,"3333",0)]
                if x==2674:route.append((587,"2222",0))
                if nx and x==2673:
                    route.extend((588,"2222",d) for d in [-1,*P['svc_extra_cycles'][1:]])
                for d,keys,extra in route:
                    r,trace=cell(em,state,x,x+d,keys,extra)
                    rows.append(r);events.extend(trace)
                    print(r["rom"],x,d,keys,extra,r["svc_cost"],r["name"],r["start_phase"],r["read_phase"],r["tid"],flush=True)
    write_csv(OUT/"controls.csv",rows)
    write_csv(OUT/"control_events.csv",events)

if __name__=="__main__":measure()
