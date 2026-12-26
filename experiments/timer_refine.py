"""Second cohort. Censor risky candidates before measurement, retain all rejected arms.
A typed as a character reproduces the OK sound without confirming the name.
"""
from experiments.timer_inverse import *
from experiments.timer_shadow import experiment

def records(label):
    with (OUT/(label+'.csv')).open(encoding='utf-8-sig') as f:
        return [{k:int(v) if v.lstrip('-').isdigit() and k not in ('name','width') else v
                 for k,v in row.items()} for row in csv.DictReader(f)]

def proposal():
    bins=json.loads((OUT/'inverse_plan.json').read_text())['bins']
    return [bins[str(t)][i] for t,i in ((12345,1),(10000,1),(65535,2),(0,2),(65535,3),(0,3))]

def plan():
    write_once(OUT/'second_plan.json',dict(choices=proposal(),
        rule="Use the first remaining F2 per target if unconfirmed character shift == 0. No replacement after calibration.",
        low=1826,anchor="2222",refuse="target reproduced, or outside the 16 possible outcomes",
        width="3..16 for last A. For +15 extra, extend the first letter A by one and the last A by 14."))
    experiment([r for r in proposal() if r['target']==65535],"second_shadow")

def choose():
    pool=records("shadow")+records("second_shadow")
    chosen={}
    for c in json.loads((OUT/"second_plan.json").read_text())["choices"]:
        s=next(r for r in pool if r['arm']=='char_A' and (r['x'],r['y'])==(c['x'],c['y']))
        if s['shift']==0:chosen.setdefault(c['target'],c)
    return list(chosen.values())

def fit():
    path=OUT/'second_frozen.json'
    if path.exists():raise ValueError("frozen")
    chosen=choose()
    rows,events=measure(sorted(set((p['x'],p['y'],"2222") for p in chosen)))
    write_csv(OUT/'second_calibration.csv',rows)
    write_csv(OUT/'second_calibration_events.csv',events)
    by={(r['x'],r['y']):r for r in rows}
    frozen=[]
    for c in chosen:
        r=pick(c,by[c['x'],c['y']])
        if r['status']=="out_of_range":
            r.update(status="predicted",width="232g",hold=16)
        frozen.append(r)
        print(r["target"],r["x"],r["baseline"],r["gap"],r["width"],r["status"])
    write_once(path,frozen)

def test():
    if (OUT/"second_test.csv").exists():raise ValueError("already tested")
    frozen=json.loads((OUT/'second_frozen.json').read_text())
    trials={(r["x"],r["y"],r["width"]):r for r in frozen if r["status"]=="predicted"}
    rows,events=measure(list(trials))
    for r in rows:
        p=trials[r["x"],r["y"],r["width"]]
        r.update(target=p["target"],hold=p["hold"],baseline=p["baseline"],err=delta(r['tid'],p["target"]))
        print(r['target'],r['x'],r['f2'],r['width'],r['tid'],r['err'])
    write_csv(OUT/"second_test.csv",rows)
    write_csv(OUT/"second_test_events.csv",events)

if __name__=="__main__":
    {"plan":plan,"fit":fit,"test":test}[sys.argv[1]]()