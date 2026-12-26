"""Prepare (do not send) a single-variable on-device experiment.
The only evaluation in this file runs in mGBA. No device connection.
"""
from experiments.timer_refine import records
from experiments.timer_inverse import *
from experiments.switch_width import script

def prepare():
    controls=records("controls")
    checked={(r["x"],r["width"]):r for r in records("control_events")
        if r["rom"]=="switch" and r["extra"]==0 and r["f2"]==588 and r["reads"]}
    predictions=[]
    for r in controls:
        if r["rom"]!="switch" or r["extra"] or r["f2"]!=588:continue
        anchor=checked[r["x"],r["width"]]
        slot=r['read_phase']-irq_window(anchor)
        if not 0<=slot<16:raise ValueError("calibration")
        change=1 if slot<15 else -15
        predictions.append(dict(x=r["x"],y=r["y"],prior=r["tid"],width=r["width"][:3]+str(int(r["width"][3])+3),
            delta=change,target=(r["tid"]+change)%65536))
    # No sending. These are provisional timings, not observed in-game widths.
    base=script(50)
    assert base.endswith("+A,W50,-A")
    changed=base.removesuffix("+A,W50,-A")+"+A,W100,-A"
    write_once(OUT/"transfer_plan.json",dict(offline=True,seed=SEED,player="A",gender="male",adjust=3.5,
        signature=[338274,5,12,273450,299130,326610],story_presses=46,
        require="Identical actual down frames, identical first three holds. Exactly 3 extra game polls on final A. Unknown or torn excluded.",
        order=["base","probe","probe","base"],timings_only=dict(base=base,probe=changed),
        hardware_hypotheses=[dict(baseline=t,primary=t+1,wrap=t-15) for t in (11171,11046)],
        emulator=predictions))
def check():
    if (OUT/"transfer_emulator.csv").exists():raise ValueError("already tested")
    p=json.loads((OUT/"transfer_plan.json").read_text())["emulator"]
    rows=[];events=[]
    with open_core(True,0) as em:
        s=setup(em,2673)
        for v in p:
            em.restore(s);em.step(v["x"]-2673)
            r,t=cell(em,em.state(),v["x"],v["y"],v["width"])
            r.update(target=v['target'],prior=v['prior'],err=delta(r['tid'],v['target']))
            print(v,r['tid'],r['err'])
            rows.append(r);events.extend(t)
    write_csv(OUT/"transfer_emulator.csv",rows)
    write_csv(OUT/"transfer_emulator_events.csv",events)

if __name__=="__main__":{"plan":prepare,"test":check}[sys.argv[1]]()