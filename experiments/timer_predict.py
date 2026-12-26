"""Cross-ROM Timer1 experiment. 'fit' only reads training cells. 'test'
requires the separately saved prediction file. No USB or battery-backed save.
"""
from experiments.timer_probe import *
from experiments.switch_diagnostics import write_csv
from itertools import product
import csv,sys
from collections import Counter

P={"player":"A","gender":"male","seed":SEED,"entry":[2665,2689],"exit":list(range(3272,3280)),
   "control":"2222","one_change":{"2322":-5,"2232":3,"2223":-5},
   "comparisons":["fixed_d: x+y shift together","fixed_y: x shifted +24","one wider press"],
   "rules":["Only 2665/* + 2689/3272 for fitting each ROM","for y>3272 use x=2665 read phase and x=2689 start phase, measured on the anchor only",
            "width test compares with 2222, no measured holdout TID or phase as input",
            "score exact separately from mod 16, and active hardware separately from ROM replay"],
   "cost_ms":None,"svc_extra_cycles":[0,16,128,2048,16384],"probe":"trace3"}
def plan():
    OUT.mkdir(exist_ok=True)
    with (OUT/"protocol.json").open("x",encoding="utf8") as f:json.dump(P,f,indent=2)

def diff(a,b):return ((a-b+2**31)%2**32)-2**31

def cell(em,start,x,y,width="2222",cost=0,*,start_frame=130):
    em.restore(start)
    em.dll.frlg_mode(em.nx,cost if em.nx else -1)
    holds=[int(ch, 17) for ch in width]
    if len(holds)!=4 or not all(1<=h<=16 for h in holds):raise ValueError("press length")
    times=(0,90,start_frame,y-x)
    pos=0
    trace=[]
    # Retain 4 down/release windows and the two timer edges. No memory or audio buffers saved.
    wanted=set(range(22,27)) | set(range(times[3]+21,times[3]+28))
    for t,h in zip(times,holds):wanted.update(range(t,t+max(5,h+1)))
    for f in sorted(wanted):
        if f>pos:em.step(f-pos)
        button=next((key for t,n,key in zip(times,holds,(A,A,START,A)) if t<=f<t+n),0)
        d=read_frame(em,button)
        pos=f+1
        s=em.state()
        base=d['vblank']-FRAME
        snap=dict(f=f,host_input=button,frame_vb=u32(s,em.vb),lcd_vblank=base,
                  keytick=u16(s,0x41A20),keycheck=u16(s,0x41802),song=music(em,s)[0],
                  music_clock=music(em,s)[1],music_tempo=music(em,s)[2],music_counter=music(em,s)[3],
                  held=u16(s,em.vb+8),new=u16(s,em.vb+10),repeat=u16(s,em.vb+14))
        for k in ("key_cycle","vb_store","held_write","new_write","repeat_write",
                  "start","read","stop","sound_begin","sound_end","name_write","svc_cycle",
                  "dma3_start","dma3_last","irq_first","irq_last"):
            snap[k+"_phase"]=diff(d[k],base) if d[k] else None
        trace.append(dict(**snap,**d))
    begins=[d for d in trace if d["starts"]]
    reads=[d for d in trace if d["reads"]]
    services=[d for d in trace if d["svc_calls"]]
    if len(begins)!=1 or len(reads)!=1 or len(services)!=int(em.nx):raise ValueError((x,y,width,cost,"edges"))
    a,b=begins[0],reads[0]
    if a["starts"]!=1 or b["reads"]!=1 or b["stops"]!=1:raise ValueError("extra events")
    n,rem=divmod(diff(b["lcd_vblank"],a["lcd_vblank"]),FRAME)
    tid=trainer_id(s)
    if rem or (b["read"]-a["start"])%65536!=tid or (n*FRAME+b["read_phase"]-a["start_phase"])%65536!=tid:
        raise ValueError("clock disagreement")
    if cost>=0 and actor(em,s)!=("bbff",0):raise ValueError(("actor",actor(em,s)))
    if em.nx and cost>=0 and (services[0]["svc_return"]!=1 or services[0]["svc_word"]!=65):
        raise ValueError("service fixture")
    for t,h,key in zip(times,holds,(1,1,8,1)):
        observed=[d["key_value"] for d in trace if t<=d["f"]<=t+h]
        if observed!=[key]*h+[0]:raise ValueError(("poll",t,h,observed))
    final=next(d for d in trace if d["f"]==times[3])
    meta=dict(rom="switch" if em.nx else "us11",x=x,y=y,f2=y-x,width=width,extra=cost)
    row=dict(**meta,start=a["start"],read=b["read"],stop=b["stop"],n=n,
             start_phase=a["start_phase"],read_phase=b["read_phase"],on=a["f"],off=b["f"]-times[3],
             start_line=a["start_line"],read_line=b["read_line"],name=actor(em,s)[0],
             svc_cost=services[0]["svc_cost"] if services else None,
             svc_f=services[0]["f"]-times[3] if services else None,
             keytick=final["keytick"],keycheck=final["keycheck"],tid=tid)
    return row,[dict(**meta,**d) for d in trace]

def series(em,pivot,x,ys,widths):
    for w in widths:
        for y in ys:yield cell(em,pivot,x,y,w)

def sample(train):
    rows=[];snapshots=[]
    for nx in (False,True):
        with open_core(nx,0) as em:
            x0,x1=P["entry"]
            base=setup(em,x0)
            for x in (x0,x1):
                em.restore(base)
                em.step(x-x0)
                pivot=em.state()
                ys=P["exit"]
                if train:
                    work=series(em,pivot,x,ys if x==x0 else ys[:1],["2222"])
                else:
                    work=series(em,pivot,x,ys if x==x0 else ys[1:],list(P["one_change"]) if x==x0 else ["2222",*P["one_change"]])
                for r,s in work:
                    rows.append(r);snapshots.extend(s)
                print("fit" if train else "test",nx,x,len(rows),flush=True)
    return rows,snapshots

def frozen(train):
    prior=[]
    for rom in ("us11","switch"):
        group={(t['x'],t['y']):t for t in train if t['rom']==rom}
        x0,x1=P['entry']
        for x in (x0,x1):
            for y in P['exit'][int(x==x1):]:
                a=group[x,P['exit'][0]]
                b=group[x0,y]
                n=y-x+b['off']-a['on']
                baseline=(n*FRAME+b["read_phase"]-a["start_phase"])%65536
                for w,adjust in dict({"2222":0},**P["one_change"]).items():
                    if x==x0 and w=="2222":continue
                    prior.append(dict(rom=rom,x=x,y=y,width=w,n=n,uncorrected=baseline,
                         forecast=(baseline+adjust)%65536))
    return prior
def run(fit):
    if P!=json.loads((OUT/'protocol.json').read_text()):raise ValueError("protocol changed")
    label="fit" if fit else "test"
    file=OUT/"frozen.json"
    if fit and file.exists():raise ValueError("predictions already frozen")
    if not fit:
        pred=json.loads(file.read_text())
        lookup={(r['rom'],r['x'],r['y'],r['width']):r for r in pred}
    rows,s=sample(fit)
    write_csv(OUT/f"{label}_events.csv",s)
    if fit:
        write_csv(OUT/"fit.csv",rows)
        with file.open('x') as stream:json.dump(frozen(rows),stream,indent=1)
        return
    for r in rows:
        v=lookup.pop((r['rom'],r['x'],r['y'],r['width']))
        r.update(forecast=v["forecast"],estimated_n=v["n"],err=delta(r["tid"],v["forecast"]),
                 control_err=delta(r["tid"],v["uncorrected"]))
    if lookup:raise ValueError("incomplete test")
    write_csv(OUT/"test.csv",rows)
    for nx in ('us11','switch'):
        print(nx,Counter(r['err'] for r in rows if r['rom']==nx))

if __name__=="__main__":
    if sys.argv[1] not in ("fit","test"):raise SystemExit("choose fit or test")
    run(sys.argv[1]=="fit")
