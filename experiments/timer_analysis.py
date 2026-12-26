"""Offline scoring with no ROM, emulator, USB or target lookup at prediction time."""
from collections import Counter
from itertools import product
from statistics import mean, median
from experiments.timer_refine import records
from experiments.timer_inverse import delta, OUT, write_csv, json, hashlib, FRAME, DIGITS
from experiments.timer_predict import frozen, P
from experiments.timer_extend import coverage

def metrics(rows):
    err=[r["err"] for r in rows]
    gains=[sum(abs(r['control_err'])-abs(r['err']) for r in rows if r["y"]==y)
           for y in sorted({r["y"] for r in rows})]
    flips=[sum(a*b for a,b in zip(gains,signs)) for signs in product((-1,1),repeat=len(gains))]
    return dict(n=len(err),exact=err.count(0),mod16=sum(e%16==0 for e in err),
        targets=len({r['forecast'] for r in rows}),hit_ids=len({r['forecast'] for r in rows if not r['err']}),
        mae=round(mean(map(abs,err)),4),raw_mae=round(mean(abs(r['control_err']) for r in rows),4),
        exit_blocks=len(gains),sign_flip_p=sum(abs(v)>=abs(sum(gains)) for v in flips)/len(flips))

def data(name):return json.loads((OUT/(name+".json")).read_text())

def evaluate():
    train=records("fit")
    rows=records("test")
    if frozen(train)!=data("frozen") or P!=data('protocol'):raise ValueError("changed predictions")
    by={(r["rom"],r["x"],r["y"],r["width"]):r for r in data("frozen")}
    for r in rows:
        p=by.pop((r["rom"],r["x"],r["y"],r["width"]))
        if p['forecast']!=r['forecast'] or r['err']!=delta(r['tid'],p['forecast']) or r['control_err']!=delta(r['tid'],p['uncorrected']):
            raise ValueError("bad score")
    if by:raise ValueError("missing holdouts")
    prior=set(data("prior_ids"))
    scores=[]
    for game in ("switch","us11"):
        xs=[r for r in rows if r['rom']==game]
        for name,selected in [('all',xs),('outside_prior',[r for r in xs if r['forecast'] not in prior]),
                ('width_only',[r for r in xs if r['x']==2665]),('new_pair',[r for r in xs if r['x']==2689])]:
            scores.append(dict(rom=game,group=name,**metrics(selected)))
    write_csv(OUT/"scores.csv",scores)
    print('eligible',metrics([r for r in rows if r['forecast'] not in prior]))
    keys={(r['rom'],r['x'],r['y'],r['width']):r for r in train+rows}
    pairs=[]
    for (game,x,y,w),r in keys.items():
        if w!="2322":continue
        base=keys[game,x,y,'2222']['tid']
        diffs=[delta(keys[game,x,y,k]['tid'],base) for k in ('2322','2232','2223')]
        pairs.append(dict(rom=game,x=x,y=y,letter=diffs[0],start=diffs[1],confirm=diffs[2]))
    write_csv(OUT/"pairs.csv",pairs)
    print('pairs',Counter((r["letter"],r["start"],r["confirm"]) for r in pairs))
    events=records("fit_events")+records("test_events")
    switches=[r for r in events if r['rom']=='switch' and r['f'] in (0,90,130,r['f2'])]
    delays=[r['new_write']-r['vb_store'] for r in switches]
    print('stale',len(delays),min(delays),median(delays),max(delays),'update',Counter(r['held_write']-r['new_write'] for r in switches))
    print('nominal candidate coverage only',coverage())

def ledger():
    rows=[]
    seen=set()
    for prefix in ('inverse','second','run_blind4','run_screened','run_tail','wireless'):
        if not (OUT/(prefix+"_test.csv")).is_file():continue
        frozen_rows=data(prefix+"_frozen")
        by={r['target']:r for r in records(prefix+"_test")}
        previous=records(prefix+"_calibration")
        plan=data(prefix+"_plan")
        requested=plan.get('targets',[r['target'] for r in frozen_rows])
        selected={r['target']:r for r in frozen_rows}
        for t in requested:
            r=selected.get(t,{})
            p=by.pop(t,None)
            status=r.get('status','no_screen_pass')
            row=dict(cohort=prefix,target=f"{t:05d}",x=r.get('x'),f2=r.get('f2'),baseline=r.get('baseline'),
                     widths=None,actual=None,err=None,status=status)
            if p or status=='predicted':
                if not p or status!='predicted':raise ValueError("unfrozen / missing")
                if any(r[k]!=p[k] for k in ('x','y','f2','width','baseline','target')):raise ValueError("test changed")
                if not any((q['x'],q['y'],q['width'],q['tid'])==(p['x'],p['y'],'2222',p['baseline']) for q in previous):
                    raise ValueError("no calibration")
                hs=[DIGITS.index(k) for k in r['width']]
                forecast=(r['lower_tid']+(r['gap']-5*(sum(hs)-8))%16)%65536
                if r['baseline']==t or forecast!=t or p['err']!=delta(p['tid'],forecast):raise ValueError("forecast")
                if (p['read']-p['start'])%65536!=p['tid'] or p['n']!=p['f2'] or p['name']!='bbff':raise ValueError("timing")
                path=(prefix=='wireless',r["x"],r['y'],r['width'])
                if path in seen:raise ValueError("duplicate")
                seen.add(path)
                row.update(widths=hs,actual=f"{p['tid']:05d}",err=p['err'],status='exact' if not p['err'] else 'miss')
            rows.append(row)
        if by:raise ValueError("unexpected result")
    write_csv(OUT/"ledger.csv",rows)
    print(Counter(r['status'] for r in rows))
    for name in ("continuous","wireless_continuous"):
        runs=records(name)
        if {p['target'] for p in runs}!={12345,65535,0,520,10000,24680}:raise ValueError("missing player")
        for p in runs:
            if not (p['tid']==p['ram_player_tid']==p['target']==(p['read']-p['start'])%65536
                    and p['elapsed_vb']==p['f2'] and p['name']=='bbff' and p['gender']==0):
                raise ValueError("player record")
    entries=sorted(OUT.glob("*_frozen.json"))+[OUT/"frozen.json",OUT/"transfer_plan.json"]
    manifest=OUT/"frozen.sha256"
    if manifest.exists():
        for line in manifest.read_text().splitlines():
            digest,name=line.split("  ",1)
            if hashlib.sha256((OUT/name).read_bytes()).hexdigest()!=digest:raise ValueError("changed "+name)
    else:
        manifest.write_text("".join(hashlib.sha256(p.read_bytes()).hexdigest()+"  "+p.name+"\n" for p in entries),encoding="utf8")
    return rows

if __name__=="__main__":evaluate();ledger()