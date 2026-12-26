"""Paired 42/50 ms USB control experiment for A / male only. Offline by default.

This changes the length of the four keyboard presses, with identical ON times.
Data are isolated from normal 42 ms trials. No automating the final name dialog.
"""
from __future__ import annotations
import argparse
import json
import time
import struct

from experiments import switch_cold as cold, switch_phase, switch_home
from experiments import switch_search as model, switch_sequence as sequence
from experiments.switch_target import log
from switch_usb import get_usb,output_path,StopTest

F1,F2=2673,588
ORDER=(42,50,50,42)
PRESS=(0,1500,2166,9800)


def script(hold):
    if type(hold)!=int or hold not in (42,50):raise ValueError("对照只允许 42 或 50 ms。")
    return sequence.program(PRESS[1:],hold).replace("clickSeq ","clickSeq W100,")


def plan(hold):
    return dict(mode="width_control",player="A",gender="male",seed_goal=model.SEED,
                index=model.INDEX,adjust=model.ADJUST,base=model.BASE,
                f1=F1,f2=F2,watch=True,beat=338274,hold_ms=hold,
                program=script(hold),on_ms=list(PRESS))


def bounds(press,mask,samples):
    """A missing intervening frame is an interval, never an exact release."""
    if press is None:return None
    lower=0
    upper=None
    for row in samples:
        if not row.get("consistent"):continue
        age=row["vb"]-press
        if age<0:continue
        if row["held"]==mask:
            if upper is not None:return None
            lower=max(lower,age+1)
        elif row["held"]==0:
            upper=age if upper is None else min(age,upper)
        else:return None
    if lower==0 or upper is not None and lower>upper:return None
    return dict(min_frames=lower,max_frames=upper,exact=lower==upper)


def signature(points):
    # Probe markers are only used here, leaving other modes and schedules untouched.
    return switch_phase.before_name([dict(p,scheduled=p["vb"]) if p.get("phase_probe") else p for p in points
                                     if not p.get("phase_probe") or p.get("consistent")])


def recheck(trial):
    for _ in range(2):
        trial.pause(.31)
        f,_=trial.sample_at()
        if f.ptr!=cold.soft.PROMPT or f.held or f.s.word!=model.SEED:
            raise StopTest("补测时取名提示、按键或标题值改变。")
        trial.timeline[-1]["phase_probe"]=True
    # Ignore a missing packet, never an observed disagreement. The final two
    # usable ticks must still agree on beat, PCM and channel 15. No extra polling.
    return signature(trial.timeline)


class WidthTrial(cold.Cold):
    def keyboard(self,finish,watch):
        if not watch or finish!=PRESS[-1]:raise StopTest("非对照路线，已停止。")
        return script(self.hold),100,True,self.hold

    def once(self,when,label,mask,event=0):
        first=super().once(when,label,mask,event)
        if label not in ("进取名","结束 A"):return first
        samples=[self.timeline[-1]]
        # At most two extra snapshots at each boundary; no busy loop or frame polling.
        for delay in (.050,.070):
            if time.perf_counter()>=when+delay:continue
            self.pause(max(0,when+delay-time.perf_counter()))
            begin=time.perf_counter()
            raw=self.link.read((self.clock,16),(self.clock,4))
            end=time.perf_counter()
            vb,held,new,count,tail=struct.unpack("<I4xHH2xHI",raw)
            snap=dict(edge=label,vb=vb,keys=new,held=held,repeat=count,consistent=vb==tail,
                      at_ms=round(delay*1000),after_ms=round(((begin+end)/2-when)*1000,2),
                      rtt=round((end-begin)*1000,2),attempt=1,sound=None)
            self.timeline.append(snap)
            samples.append(snap)
        self.edges[label]=dict(press=first,inferred=samples[0].get("inferred"),
                               width=bounds(first,mask,samples))
        return first


def initial_plans(rounds):
    if type(rounds)!=int or not 1<=rounds<=4:raise ValueError("限 1–4 次重开。")
    return [dict(plan(h),round=i+1) for i,h in enumerate(ORDER[:rounds])]


def missing(previous):
    # Re-schedule only the slots that never reached a TID. Outcomes play no part.
    from pathlib import Path
    previous=Path(previous)
    original=[json.loads(s) for s in previous.with_suffix(".plans.ndjson").read_bytes().splitlines()]
    results=[json.loads(s) for s in previous.read_bytes().splitlines()]
    if len(results)!=len(original) or not original:
        raise ValueError("请等这一批对照结束后再补测。")
    todo=[]
    for record,result in zip(original,results):
        slot=record["round"]
        core={k:v for k,v in record.items() if k not in ("probe_count","phase_policy")}
        if (type(slot)!=int or not 1<=slot<=len(ORDER) or initial_plans(4)[slot-1]!=core or
                record.get("probe_count",0) not in (0,2) or record.get("phase_policy","last_two")!="last_two" or
                any(result.get(k)!=v for k,v in record.items())):
            raise ValueError("对照条件与预定的四组不符。")
        if result["status"] in ("偏行","节拍不同","流程偏帧") and not result.get("tid"):todo.append(record)
    slots=[r["round"] for r in original]
    if slots!=sorted(set(slots)):raise ValueError("对照序号重复或乱序。")
    return todo


def execute(*,connector=get_usb,report=print,rounds=4,previous=None):
    frozen=missing(previous) if previous else initial_plans(rounds)
    if not frozen:raise ValueError("没有需要补测的跳过轮次。")
    if previous:frozen=[dict(r,probe_count=2,phase_policy="last_two") for r in frozen]
    dest=output_path("width-control",".jsonl")
    with dest.with_suffix(".plans.ndjson").open("x",encoding="utf8") as out:
        for record in frozen:log(out,record)
    report(str(dest))
    with connector() as link,dest.open("x",encoding="utf8") as out:
        t=WidthTrial(link,report=report)
        t.recovery_seed=t.skipped_prompt_word=model.SEED
        for fixed in frozen:
            if dest.with_suffix(".stop").exists():break
            t.timeline=[]
            t.edges={}
            t.hold=fixed["hold_ms"]
            event=dict(fixed,probe_count=2 if previous else 0)
            before=link.read_calls
            def prompt(k,points):
                initial=switch_phase.before_name(points)
                event.update(initial_signature=initial,story_presses=k)
                sig=recheck(t) if previous else initial
                event.update(signature=sig)
                if previous:report(f"补测前置音乐计数 {initial} → {sig}")
                if initial and initial[0]!=fixed["beat"]:
                    t.skipped_prompt_word=model.SEED
                    raise cold.SkipPhase
                if not sig or sig[0]!=fixed["beat"]:
                    t.skipped_prompt_word=model.SEED
                    raise cold.SkipPhase
            t.on_prompt=prompt
            try:
                report(f"第 {fixed['round']} 轮，按键 {t.hold} ms")
                switch_home.relaunch(t)
                t.identify_cold()
                actual=t.title_press(model.BOOT,model.ADJUST)
                event.update(seed=actual)
                if actual!=model.SEED:event.update(status="偏行")
                else:
                    event.update(t.to_name(model.BOOT,actual,f1=F1,f2=F2,watch=True,player="A",gender="male"))
                    if (event.get("identity_verified") is not True or
                            (event["player"],event["gender"])!=("A","male")):
                        raise StopTest("对照身份核对未通过。")
                    event.update(status="对照读数")
            except cold.SkipPhase:event.update(status="节拍不同")
            except cold.RouteTiming:event.update(status="流程偏帧")
            except (Exception,KeyboardInterrupt) as exc:
                event.update(status="停止",reason=str(exc))
                raise
            finally:
                t.finish_script()
                event.update(edges=t.edges,timeline=t.timeline,reads=link.read_calls-before)
                log(out,event)
                report(f"{t.hold} ms  {event['status']}  {event.get('tid','—')}  {t.edges}")
            if fixed!=frozen[-1]:t.pause(1.5)
    return dest


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--run",action="store_true",help="实际重开已绑定的英文火红，放弃未保存进度。")
    p.add_argument("--rounds",type=int,default=4,choices=range(1,5))
    p.add_argument("--fill",help="仅补上指定 width-control 日志中偏行、节拍不同或剧情偏帧且没有 TID 的轮次。")
    args=p.parse_args()
    if args.run:execute(rounds=args.rounds,previous=args.fill)
    else:
        todo=([dict(r,probe_count=2,phase_policy="last_two") for r in missing(args.fill)]
              if args.fill else initial_plans(args.rounds))
        print(json.dumps(todo,indent=2))


if __name__=="__main__":main()
