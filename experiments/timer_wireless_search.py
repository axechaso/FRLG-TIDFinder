"""Independent RFU sensitivity arm. No Switch connection or network.
For this arm only, enable the already initialized RFU path in a local copy
at x=2705. The original non-RFU lookup is never loaded.
"""
from experiments.timer_rfu_build import FIELDS5
from experiments.timer_probe import PROBE
from experiments.timer_search import solve
from experiments.timer_refine import records
from experiments.timer_inverse import *

LABEL="wireless"
HORIZON=Y0+3200
LIMIT=3
def core():return open_core(True,0,probe=PROBE.parent/"trace5",fields=FIELDS5)
def begin(em):
    s=bytearray(setup(em,X0))
    if s[0x1c22c]!=0:raise ValueError("unexpected wireless flag")
    s[0x1c22c]=1
    return bytes(s)
def lower(e):
    if e["rng_count"]!=2 or e["calls4b"]!=1 or e["reads"]:raise ValueError("bad RFU probe")
    v=irq_window(e)
    return None if v is None else v-1465+2159
def frame(em,root,x):
    em.restore(root)
    em.step(x-X0)
    return em.state()
def scan():
    path=OUT/"wireless_plan.json"
    if path.exists():raise ValueError("planned")
    starts=[];idle=[]
    with core() as em:
        root=begin(em)
        for x in XS:
            em.restore(frame(em,root,x))
            em.step(2,A);em.step(22)
            e=read_frame(em,0)
            if e['starts']!=1 or e['calls4b']!=1:raise ValueError("start")
            starts.append(dict(x=x,start_phase=diff(e["start"],e['vblank']-FRAME),vb=e['start_vb']))
            if x!=X0:continue
            em.step(65);em.step(2,A);em.step(38);em.step(2,START)
            em.step(Y0-X0+24-132)
            for y in range(Y0,HORIZON):
                e=read_frame(em,0)
                idle.append(dict(y=y,vb=e["key_vb"],low=lower(e)))
    write_csv(OUT/"wireless_starts.csv",starts)
    write_csv(OUT/"wireless_idle.csv",idle)
    bins=candidates(starts,idle,TARGETS)
    pool={k:sorted(v,key=lambda r:(r["f2"],r["x"]))[:LIMIT] for k,v in bins.items()}
    write_once(path,dict(targets=TARGETS,model="RFU, 2159 after KEYINPUT, +3 holds predicts +1 or -15",
        selection="first unconfirmed character match within three shortest F2 per target, then one calibration",pool=pool))
    print([(k,len(v),v[0]["x"],v[0]["f2"]) for k,v in pool.items()],flush=True)
def fit(prefix=LABEL):
    path=OUT/(prefix+"_frozen.json")
    if path.exists():raise ValueError("already frozen")
    p=json.loads((OUT/(prefix+"_plan.json")).read_text())
    seen={};cal={};events=[];decisions=[]
    with core() as em:
        root=begin(em)
        for t,opts in p["pool"].items():
            for c in opts:
                x,y=c["x"],c["y"]
                if (x,y) not in seen:
                    em.restore(frame(em,root,x))
                    em.step(2,A);em.step(88);em.step(2,A);em.step(y-x-92);em.step(2,A);em.step(22)
                    v=lower(read_frame(em,0))
                    seen[x,y]=dict(x=x,y=y,idle=c["min_phase"],character=v)
                if seen[x,y]["character"]!=c["min_phase"]:continue
                if (x,y) not in cal:
                    r,s=cell(em,frame(em,root,x),x,y)
                    cal[x,y]=r;events.extend(s)
                d=solve(c,cal[x,y])
                decisions.append(d)
                print(t,x,y,d["status"],d["baseline"],d.get("press_frames"),flush=True)
                break
    write_csv(OUT/(prefix+"_screen.csv"),seen.values())
    if cal:
        write_csv(OUT/(prefix+"_calibration.csv"),cal.values())
        write_csv(OUT/(prefix+"_calibration_events.csv"),events)
    write_once(path,decisions)
def test(prefix=LABEL):
    if (OUT/(prefix+"_test.csv")).exists():raise ValueError("already tested")
    rows=[];events=[]
    with core() as em:
        root=begin(em)
        for d in json.loads((OUT/(prefix+"_frozen.json")).read_text()):
            if d["status"]!="predicted":continue
            x,y=d["x"],d["y"]
            r,s=cell(em,frame(em,root,x),x,y,d["width"])
            r.update(target=d["target"],hold=d["hold"],baseline=d["baseline"],err=delta(r["tid"],d["target"]))
            rows.append(r);events.extend(s)
            print(r["target"],r["tid"],r["err"],flush=True)
    if rows:
        write_csv(OUT/(prefix+"_test.csv"),rows)
        write_csv(OUT/(prefix+"_test_events.csv"),events)
def rank(targets,limit=3,skip=0):
    if not targets or any(type(t)!=int or not 0<=t<=65535 for t in targets):
        raise ValueError("0..65535")
    if not (1<=limit<=12 and skip>=0):raise ValueError("limit or skip")
    idle=[r for r in records('wireless_idle') if r['low']!='']
    bins=candidates(records('wireless_starts'),idle,targets)
    return {k:sorted(v,key=lambda r:(r["f2"],r["x"]))[skip:skip+limit] for k,v in bins.items()}

def main():
    import argparse,re
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action",choices=("scan","fit","test","find"))
    parser.add_argument("tid",type=int,nargs="*")
    parser.add_argument("--label")
    parser.add_argument("--limit",type=int,default=3)
    parser.add_argument("--skip",type=int,default=0)
    a=parser.parse_args()
    if a.label is not None and not re.fullmatch("[a-zA-Z0-9_-]{1,40}",a.label):
        parser.error("invalid label")
    prefix="rfu_run_"+a.label if a.label else LABEL
    if a.action=="find":
        pool=rank(a.tid,a.limit,a.skip)
        if not a.label:
            print(json.dumps(pool,indent=1))
            return
        write_once(OUT/(prefix+"_plan.json"),dict(targets=a.tid,model="RFU 2159",pool=pool,
                   skip=a.skip,limit=a.limit,selection="first matching unconfirmed character, then one baseline"))
        fit(prefix)
    elif a.tid:parser.error("use find for new targets")
    elif a.action=="scan":
        if a.label:parser.error("scan is for the reference timing table only")
        scan()
    elif a.action=="test":test(prefix)
    else:fit(prefix)
if __name__=="__main__":main()