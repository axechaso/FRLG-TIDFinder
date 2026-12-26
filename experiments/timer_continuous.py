"""Uninterrupted rendered run after title seed alignment. Check the RAM player record."""
from experiments.timer_inverse import *
from experiments.timer_probe import actor, trainer_id, u16,u32,take

def run_one(p,extra=0,wireless=False):
    x,n=p["x"],p["f2"]
    holds=[DIGITS.index(k) for k in p["width"]]
    if wireless:
        from experiments.timer_wireless_search import FIELDS5,PROBE,begin
        options=dict(probe=PROBE.parent/"trace5",fields=FIELDS5)
    else:options={}
    with open_core(True,extra,render=True,**options) as em:
        if wireless:
            em.restore(begin(em))
            em.step(x-X0)
            take(em)
        else:setup(em,x)
        # No restores or probes until the name has been accepted.
        for button,count,span in zip((A,A,START,A),holds,(90,40,n-130,25)):
            em.step(count,button)
            em.step(span-count)
        edge=take(em)
        state=em.state()
        if actor(em,state)!=("bbff",0) or (edge['starts'],edge['reads'],edge['stops'],edge['svc_return'])!=(1,1,1,1):
            raise ValueError("entry / timer / A fixture")
        tid=trainer_id(state)
        em.pulses(88);em.step(195);em.pulses(85);em.step(260)
        s=em.state()
        addr=u32(s,em.sb)
        if not 0x02024000<=addr<0x02025200 or addr%4:raise ValueError("pointer")
        pos=addr-0x02000000+0x21000
        if s[pos:pos+10]!=b'\xbb'+b'\xff'*7+b'\0\0':raise ValueError(("player",s[pos:pos+10].hex()))
        public=u16(s,pos+10)
        return dict(target=p['target'],x=x,f2=n,width=p["width"],svc_extra=extra,svc_cost=edge['svc_cost'],
                    start=edge['start'],read=edge['read'],elapsed_vb=edge['read_vb']-edge['start_vb'],
                    name=actor(em,s)[0],gender=0,tid=tid,ram_player_tid=public,err=delta(public,p['target']))

def main(wireless=False):
    path=OUT/("wireless_continuous.csv" if wireless else "continuous.csv")
    if path.exists():raise ValueError("already tested")
    groups=("wireless",) if wireless else ("inverse","second")
    params=[p for name in groups for p in json.loads((OUT/(name+"_frozen.json")).read_text())
            if p["status"]=="predicted"]
    results=[]
    for p in params:
        r=run_one(p,wireless=wireless)
        print(r,flush=True)
        results.append(r)
    write_csv(path,results)
if __name__=="__main__":main(sys.argv[1:]==["--wireless"])