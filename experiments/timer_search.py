"""Target-first research CLI for English Switch ROM, mGBA trace3, A/male, 2CEE.
Only an unconfirmed timing surface is loaded. --fit runs ONE 2222 baseline
per candidate. --test runs frozen predictions from a prior fit.
"""
import argparse
import re
from experiments.timer_refine import records
from experiments.timer_extend import surface
from experiments.timer_inverse import *

def search(targets):
    if not targets or any(type(t)!=int or not 0<=t<=65535 for t in targets):raise ValueError("0..65535")
    idle=surface() if (OUT/"idle_tail.csv").is_file() else [p for p in records("idle") if p["low"]!=""]
    bins=candidates(records("starts"),idle,targets)
    for opts in bins.values():opts.sort(key=lambda r:(r["f2"],r["x"]))
    return bins

def solve(c,a):
    p=pick(c,a)
    if p['status']=="out_of_range":p.update(status="predicted",width="232g",hold=16)
    if p['status']=="predicted":
        p['press_frames']=[DIGITS.index(ch) for ch in p['width']]
        p['predicted_tid']=(c['lower_tid']+(p['gap']-5*(sum(p['press_frames'])-8))%16)%65536
        if p['predicted_tid']!=p['target']:raise ValueError("inversion failed")
    else:
        p.update(hold=None,width=None)
    return p

def screen(bins,limit,prefix):
    seen={}
    opts=[]
    with open_core(True,0) as em:
        start=setup(em,X0)
        for target,choices in bins.items():
            for c in choices[:limit]:
                x,y=c["x"],c["y"]
                if (x,y) not in seen:
                    em.restore(start);em.step(x-X0)
                    em.step(2,A);em.step(88);em.step(2,A)
                    # Omit START, so this is a character, never OK.
                    em.step(y-x-92);em.step(2,A);em.step(22)
                    e=read_frame(em,0)
                    if e["reads"] or e["stops"] or e['key_value'] or e["key_reads"]!=1:raise ValueError("not character")
                    low=irq_window(e)
                    seen[x,y]=dict(x=x,y=y,idle=c["min_phase"],character=low,
                              shift=low-c["min_phase"] if low is not None else None)
                if seen[x,y]['shift']==0:
                    opts.append(c)
                    break
    if seen:write_csv(OUT/(prefix+"_screen.csv"),seen.values())
    return opts

def fit(targets,prefix,limit=0,skip=0):
    bins={t:opts[skip:] for t,opts in search(targets).items()}
    opts=[v[0] for v in bins.values() if v]
    if limit:
        write_once(OUT/(prefix+"_screen_plan.json"),dict(targets=targets,skip=skip,pool=[v[:limit] for v in bins.values()],
                   rule="first candidate whose character input window equals idle, no TID read"))
        opts=screen(bins,limit,prefix)
    write_once(OUT/(prefix+"_plan.json"),dict(targets=targets,selected=opts,screen_limit=limit,skip=skip,
               selection="minimum eligible F2, then x, single baseline per pair, no substitution"))
    if not opts:return
    rows,events=measure(sorted({(c['x'],c['y'],"2222") for c in opts}))
    write_csv(OUT/(prefix+"_calibration.csv"),rows)
    write_csv(OUT/(prefix+"_calibration_events.csv"),events)
    by={(r['x'],r['y']):r for r in rows}
    decisions=[solve(c,by[c['x'],c['y']]) for c in opts]
    write_once(OUT/(prefix+"_frozen.json"),decisions)
    for p in decisions:print(f"{p['target']:05d}",p['status'],p['x'],p['f2'],p.get('press_frames'),"anchor",p['baseline'])

def test(prefix):
    source=OUT/(prefix+"_frozen.json")
    if (OUT/(prefix+"_test.csv")).exists():raise ValueError("already tested")
    plans=json.loads(source.read_text())
    trials={(r["x"],r["y"],r["width"]):r for r in plans if r["status"]=="predicted"}
    if not trials:return
    rows,events=measure(list(trials))
    for r in rows:
        p=trials[r["x"],r["y"],r["width"]]
        r.update(target=p["target"],hold=p["hold"],baseline=p["baseline"],err=delta(r['tid'],p["target"]))
        print(f"{r['target']:05d}",r['x'],r['f2'],r['width'],r['tid'],r['err'])
    write_csv(OUT/(prefix+"_test.csv"),rows)
    write_csv(OUT/(prefix+"_test_events.csv"),events)

def main():
    a=argparse.ArgumentParser(description=__doc__)
    a.add_argument('tid',type=int,nargs='*')
    a.add_argument('--screen',type=int,default=0,choices=range(0,9),help='precheck up to N paths via character input before calibration')
    a.add_argument('--skip',type=int,default=0,help='omit N previously screened pairs')
    actions=a.add_mutually_exclusive_group()
    actions.add_argument('--fit',metavar='LABEL')
    actions.add_argument('--test',metavar='LABEL')
    args=a.parse_args()
    if args.skip<0 or (args.screen or args.skip) and not args.fit:a.error("screen / nonnegative skip require --fit")
    if args.fit is not None or args.test is not None:
        label=args.fit if args.fit is not None else args.test
        if not re.fullmatch('[a-zA-Z0-9_-]{1,48}',label):a.error('invalid label')
        if args.test is not None:
            if args.tid:a.error("test uses only frozen targets")
            test("run_"+label)
        else:fit(args.tid,"run_"+label,args.screen,args.skip)
    else:
        for t,b in search(args.tid).items():
            print(f"TID {t:05d}",len(b),"uncalibrated frame pairs",b[:1])

if __name__=="__main__":main()