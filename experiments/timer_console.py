"""Guarded original-user 50/100 ms transfer check. No device access without --run."""
from experiments.switch_width import cold, switch_home, switch_phase, model, script, log, F1, F2
from switch_usb import get_usb,output_path,StopTest
from pathlib import Path
import time,struct,json,sys

OUT=Path(__file__).parent/"timer_data"
PLAN=json.loads((OUT/"transfer_plan.json").read_text())
def frozen():
    base=script(50)
    if not base.endswith("+A,W50,-A"):raise ValueError("unrecognized route")
    commands=dict(base=base,probe=base[:-len("+A,W50,-A")]+"+A,W100,-A")
    if commands!=PLAN['timings_only'] or PLAN['order']!=["base","probe","probe","base"]:raise ValueError("changed plan")
    if (F1,F2,model.SEED,model.ADJUST,model.INDEX)!=(2673,588,0x2cee,3.5,106):raise ValueError("setup")
    return [dict(round=i,mode='transfer',arm=k,program=commands[k],hold_ms=50 if k=='base' else 100,
             f1=F1,f2=F2,seed_goal=model.SEED,adjust=model.ADJUST,first_three_ms=50,
             rule="keep wrong beat as diagnostics only",hypotheses=PLAN['hardware_hypotheses'])
             for i,k in enumerate(PLAN['order'],1)]

class Transfer(cold.Cold):
    def instrument(self):
        original=self.link.read
        def read(*args):
            enrich=getattr(self,"observe",False) and args[0]==(self.clock,16) and len(args)==9
            if enrich:
                args=((self.game.rng,4),*args,(self.clock+0xe88,1),(cold.TRAINER+0x802,2),(cold.TRAINER+0xa20,2))
            begin=time.perf_counter()
            try:raw=original(*args)
            finally:self.calls.append(round((time.perf_counter()-begin)*1000,3))
            if enrich:
                self.extra=dict(rng_pre=int.from_bytes(raw[:4],"little"),rfu=raw[-5],
                                arrow=int.from_bytes(raw[-4:-2],"little"),cursor=int.from_bytes(raw[-2:],"little"))
                raw=raw[4:-5]
            return raw
        self.link.read=read
    def keyboard(self,finish,watch):
        if finish!=9800 or not watch:raise StopTest("unexpected timing")
        return self.fixed['program'],100,True,self.fixed['hold_ms']
    def short(self,when,label,delay):
        if time.perf_counter()>when+delay+.004:return
        self.pause(max(0,when+delay-time.perf_counter()))
        begin=time.perf_counter()
        g=self.game.rng;a=self.clock
        raw=self.link.read((a,4),(g,4),(a,16),(g,4),(a+0xe88,1),(cold.TRAINER+0x802,2),(cold.TRAINER+0xa20,2),(a,4))
        end=time.perf_counter()
        head,pre,vb,held,new,count,post,rfu,arrow,cursor,tail=struct.unpack('<III4xHH2xHIBHHI',raw)
        self.timeline.append(dict(edge=label,vb=vb,keys=new,held=held,repeat=count,consistent=head==vb==tail,
            rng_pre=pre,rng=post,rfu=rfu,arrow=arrow,cursor=cursor,at_ms=round(delay*1000),
            after_ms=round(((begin+end)/2-when)*1000,2),rtt=round((end-begin)*1000,2),attempt=1,sound=None))
    def once(self,when,label,mask,event=0):
        self.extra={}
        self.observe=label in ('进取名','首字','START','结束 A')
        try:first=super().once(when,label,mask,event)
        finally:self.observe=False
        self.timeline[-1].update(self.extra)
        if label=='结束 A':
            t=self.fixed['hold_ms']/1000
            for delay in (t-.011,t+.009):self.short(when,label,delay)
        if label=='START':self.short(when,label,1.2)
        return first

def execute(*,aligned=False,trial_class=Transfer):
    plans=frozen()
    if aligned:
        from experiments.timer_alignment import plan
        plans=json.loads((OUT/"alignment_plan.json").read_text())
        if plans!=json.loads(json.dumps(plan())):raise ValueError("changed alignment plan")
    dest=output_path('alignment-rfu' if aligned else 'transfer-rfu','.jsonl')
    with dest.with_suffix(".plans.ndjson").open("x",encoding="utf8") as out:
        for plan in plans:log(out,plan)
    print(dest,flush=True)
    with get_usb() as link,dest.open("x",encoding="utf8") as out:
        t=trial_class(link,report=lambda s:print(s,flush=True))
        t.destination=dest
        t.recovery_seed=t.skipped_prompt_word=model.SEED
        t.instrument()
        for p in plans:
            if dest.with_suffix(".stop").exists():break
            t.timeline=[];t.calls=[];t.fixed=p
            r=dict(p);before=link.read_calls
            t.current_event=r
            def prompt(k,points):
                sig=switch_phase.before_name(points)
                r.update(signature=sig,story_presses=k,full_match=bool(sig and list(sig)==PLAN['signature'] and k==46))
                print("signature",sig,"story",k,flush=True)
            t.on_prompt=prompt
            try:
                print("round",p['round'],"final",p["hold_ms"],flush=True)
                switch_home.relaunch(t)
                t.identify_cold()
                seed=t.title_press(model.BOOT,model.ADJUST)
                r.update(seed=seed)
                if seed!=model.SEED:r.update(status="偏行")
                else:
                    r.update(t.to_name(model.BOOT,seed,f1=F1,f2=F2,watch=True,player="A",gender="male"))
                    if not r.get("identity_verified") or (r["player"],r["gender"])!=("A","male"):
                        raise StopTest("主角身份发生变化")
                    r['legacy_frames']=r.pop("actual_frames",None)
                    r.update(status="对照读数")
            except cold.RouteTiming:r.update(status="流程偏帧")
            except (Exception,KeyboardInterrupt) as e:
                r.update(status="停止",reason=str(e))
                raise
            finally:
                t.finish_script()
                r.update(timeline=t.timeline,reads=link.read_calls-before,read_ms=t.calls)
                log(out,r)
                print(p["round"],r["status"],r.get("tid"),flush=True)
            if p!=plans[-1]:t.pause(1.5)
    return dest

if __name__=="__main__":
    if sys.argv[1:]==["--run"]:execute()
    elif sys.argv[1:]==["--run","--aligned"]:execute(aligned=True)
    elif sys.argv[1:]==["--aligned"]:print((OUT/"alignment_plan.json").read_text())
    else:print(json.dumps(frozen(),indent=1))