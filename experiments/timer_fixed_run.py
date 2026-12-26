"""Run only the pre-frozen 50/100/100/50 console comparison.
No adjustments, no TID-dependent branching and no fill-in trials.
"""
from experiments.timer_console import Transfer,execute,OUT,PLAN,log,StopTest
from experiments.timer_alignment import plan,ROUTES
from experiments.timer_relative import STAGES,relative
from switch_usb import DATA
from pathlib import Path
import hashlib, json, sys, time, struct

EXPECTED="4978b8430a17dfb4ebfdbbce45c923c9075f5a00af0a8e83fdd940a91a5e2e95"

def verify_plan():
    raw=(OUT/'alignment_plan.json').read_bytes()
    if hashlib.sha256(raw).hexdigest()!=EXPECTED or json.loads(raw)!=json.loads(json.dumps(plan())):
        raise ValueError("frozen ABBA plan changed")

def predict(fixed,seed,story,signature,timeline):
    # Consume only observations up to the last button. No hardware TID, timer
    # read, confirmation-dialog offsets or emulator result is supplied.
    early=[]
    for item in timeline:
        if item.get("label") in STAGES or item.get("edge") in STAGES:
            early.append({k:item.get(k) for k in ("label","edge","vb","held","keys","repeat",
                "consistent","rng_pre","rng","rfu")})
    pre=dict(round=fixed["round"],plan=EXPECTED,hold_ms=fixed["hold_ms"],forecast=None,
             kind="context_mismatch",indices=None)
    if seed!=0x2cee or story!=46 or list(signature or [])!=PLAN['signature']:return pre
    pressed=[r for r in early if r["label"] in STAGES]
    if [r["label"] for r in pressed]!=list(STAGES) or any(r["rfu"]!=1 for r in early):
        return dict(pre,kind="RFU_or_press_unknown")
    s=relative({"timeline":early,"seed":seed})
    if not s:return dict(pre,kind="unknown_keys")
    pre.update(indices=s["key_indices"],spans=[s["letter"],s["start"],s["f2"]],last_range=[s['last_min'],s['last_max']])
    for route,hold,known,target in ROUTES:
        if s["key_indices"]==route:
            same=fixed["hold_ms"]==hold
            return dict(pre,kind="baseline" if same else "prediction",forecast=known if same else target)
    return dict(pre,kind="different_route")

class Edges(Transfer):
    def marker(self,when,label):
        # One extra compact observation at each expected timer boundary, not
        # a timer value. Do not read the public ID in this request.
        self.pause(max(0,when+.410-time.perf_counter()))
        a=self.clock;g=self.game.rng
        start=time.perf_counter()
        raw=self.link.read((a,4),(g,4),(a,16),(a+0xe88,1),(a+0x464,1),(a+0xc6c,12),(g,4),(a,4))
        stop=time.perf_counter()
        head,front,vb,held,new,count,rfu,after,intr,before,pcm,back,tail=struct.unpack(
            "<III4xHH2xHBBB3xB3xB3xII",raw)
        self.timeline.append(dict(timer_marker=label,vb=vb,rng_pre=front,rng=back,rfu=rfu,
            consistent=head==vb==tail and front==back,keys=new,held=held,repeat=count,attempt=1,
            sound=None,vcount_before=before,vcount_after=after,intr=intr,pcm=pcm,
            after_ms=round(1000*((start+stop)/2-when),3),rtt=round((stop-start)*1000,3)))
    def once(self,when,label,mask,event=0):
        result=super().once(when,label,mask,event)
        if label=="结束 A":
            r=self.current_event
            pre=predict(self.fixed,r["seed"],r["story_presses"],r.get("signature"),self.timeline)
            pre["before_confirm_ms"]=round((time.perf_counter()-when)*1000,3)
            with self.destination.with_suffix(".predictions.ndjson").open("a",encoding="utf8") as f:
                log(f,pre)
            r['pre']=pre
            self.report("pre-confirm "+json.dumps(pre))
        if label in ("进取名","结束 A"):self.marker(when,label)
        return result

if __name__=="__main__":
    verify_plan()
    if struct.calcsize("<III4xHH2xHBBB3xB3xB3xII")!=46:raise ValueError("layout")
    if sys.argv[1:]==["--run"]:
        if list(DATA.glob("alignment-rfu-*.plans.ndjson")):raise StopTest("已有冻结四轮执行记录，禁止自动补轮")
        execute(aligned=True,trial_class=Edges)
    else:print(EXPECTED)