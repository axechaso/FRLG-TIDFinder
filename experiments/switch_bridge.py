"""Build the local-US1.1 timing reference with the Switch button durations.

No game data or snapshots are written. Console measurements remain separate.
"""
from __future__ import annotations
import argparse
from pathlib import Path
from emulator import Emulator,A,START,timer_origin,u16,trainer_id,CORE_BUILD
from experiments.switch_factor_mgba import music
from experiments.switch_factor_seed import title_state,enter_story
from experiments import switch_name
from experiments.switch_sequence import MAX_F2
from finder import read_json,write_json,HOME,delta

SEED=0x2CEE
FIRST=2440
LAST=4200
EARLY=195
LATE=4900
BUTTONS={"A":A,"PLUS":START,"MINUS":1<<2,"DUP":1<<4,"DDOWN":1<<5,"DLEFT":1<<6,"DRIGHT":1<<7}


def check_route(em,text):
    """From a naming prompt, type a name and verify the active name buffer."""
    origin=None
    pos=0
    for frame,key in switch_name.events(text,switch_name.minimum(text))[:-1]:
        em.step(frame-pos)
        duration=1 if key=="PLUS" else 2
        em.step(duration,BUTTONS[key])
        pos=frame+duration
        if key=="PLUS":origin=timer_origin(em.state())
    state=em.state()
    expected=switch_name.encode(text)
    found=state.find(expected,0x21000,0x61000)
    if found<0:
        raise RuntimeError("模拟器输入的名字与计划不符。")
    counter=u16(state,0x41A20)
    if not 0<=counter<8 or u16(state,0x41802)!=counter+1:
        raise RuntimeError("按键计数未对齐。")
    return (origin,(counter+4)%8)


def build_name(path,output,text,*,first=FIRST,last=LAST,early=None,late=None,
               stop=None,report=lambda _:None):
    """Generate a two-axis timing table for one exact player name."""
    text=switch_name.check(text)
    early=max(180,switch_name.minimum(text)) if early is None else early
    late=MAX_F2+(last-first) if late is None else late
    if not (2440<=first<=2673<=last<=4200 and early+(last-first)<=late<=MAX_F2+(last-first)
            and early>=switch_name.minimum(text)):
        raise ValueError("取名计时表范围无效。")
    starts=[];phases=[];stops=[]
    with Emulator("us",path) as em:
        title=title_state(em)
        observed=enter_story(em,title,SEED)
        if observed!=SEED:
            raise RuntimeError("模拟器目标 seed 校正不符。")
        em.pulses(216)
        em.step(first-2160)
        anchor=em.state()
        current=anchor
        for x in range(first,last+1):
            if stop and stop.is_set():raise RuntimeError("已取消名字计时表生成。")
            origin,phase=check_route(em,text)
            starts.append(origin)
            phases.append(phase)
            em.restore(current)
            em.step(1)
            current=em.state()
            if x%200==0:report(f"F1 {x}/{last}")
        em.restore(anchor)
        check_route(em,text)
        # ``late`` includes the extra ending-clock rows needed to cover the
        # full F1 × F2 rectangle. The name script itself never exceeds the
        # public F2 limit, so validate it against that limit while preserving
        # the same final pre-confirmation key frame.
        final=switch_name.events(text,min(late,MAX_F2))[-2][0]
        if final>early:raise RuntimeError("名字操作超出表头等待时间。")
        em.step(early-(final+1))
        current=em.state()
        for f in range(early,late+1):
            if stop and stop.is_set():raise RuntimeError("已取消名字计时表生成。")
            em.step(2,A)
            em.step(23)
            stops.append((trainer_id(em.state())+starts[0])&65535)
            if f%1000==0:report(f"结束计时表 {f}/{late}")
            em.restore(current)
            em.step(1)
            current=em.state()
    doc=dict(version=1,game="us",sha1="dd5945db9b930750cb39d00c84da8571feebf417",
             core=CORE_BUILD,seed=SEED,name=text,first=first,early=early,max_f2=late-(last-first),
             starts=starts,phases=phases,stops=stops)
    correction,validation=calibrate_phase_correction(path,doc,text,stop=stop,report=report)
    doc["phase_correction"]=correction
    doc["phase_sample"]=[early,early+7]
    doc["phase_validation"]=validation
    write_json(output,doc)
    return doc


def calibrate_phase_correction(path,doc,text,*,report=lambda _:None,stop=None):
    """Measure the per-name 8-by-8 phase correction without rebuilding clocks."""
    text=switch_name.check(text)
    first,early=doc.get("first"),doc.get("early")
    starts,phases,stops=doc.get("starts"),doc.get("phases"),doc.get("stops")
    if (type(first)is not int or type(early)is not int
            or not isinstance(starts,list) or not isinstance(phases,list)
            or not isinstance(stops,list) or len(starts)!=len(phases)
            or early+7>early+len(stops)-1
            or first+7>first+len(starts)-1):
        raise ValueError("旧计时表缺少相位校准范围。")
    route_end=switch_name.events(text,early)[-2][0]
    samples={};holdout={}
    last=first+len(starts)-1
    first_for_phase_residue={}
    last_for_phase_residue={}
    for i,phase in enumerate(phases):
        key=phase,(first+i)%8
        first_for_phase_residue.setdefault(key,first+i)
        last_for_phase_residue[key]=first+i
    calibration_x=set(first_for_phase_residue.values())
    validation_x=set(last_for_phase_residue.values())
    max_f2=doc.get("max_f2",early+len(stops)-1)
    with Emulator("us",path) as em:
        title=title_state(em)
        if enter_story(em,title,SEED)!=SEED:
            raise RuntimeError("模拟器目标 seed 校正不符。")
        em.pulses(216)
        em.step(first-2160)
        current=em.state()
        for x in range(first,last+1):
            if stop and stop.is_set():raise RuntimeError("已取消名字相位校准。")
            if x in calibration_x or x in validation_x:
                em.restore(current)
                check_route(em,text)
                named=em.state()
                windows=[]
                if x in calibration_x:windows.append((samples,early))
                if x in validation_x:
                    high_end=min(max_f2,early+len(stops)-1-(x-first))
                    windows.append((holdout,high_end-7))
                for dest,begin in windows:
                    em.restore(named)
                    em.step(begin-(route_end+1))
                    current_name=em.state()
                    for f2 in range(begin,begin+8):
                        em.step(2,A)
                        em.step(23)
                        dest[x,f2]=trainer_id(em.state())
                        em.restore(current_name)
                        em.step(1)
                        current_name=em.state()
                if x in validation_x:report(f"名字相位校准 F1 {len([v for v in validation_x if v<=x])}/{len(validation_x)}")
            em.restore(current)
            em.step(1)
            current=em.state()
    correction={str(phase):[[0]*8 for _ in range(8)] for phase in set(phases)}
    for (x,f2),actual in samples.items():
        i=x-first;j=i+f2-early
        base=(stops[j]-starts[i]+1700*(f2%8==phases[i])
              -1700*((i+f2)%8==phases[0]))&65535
        units=round(delta(actual,base)/1700)
        if not -2<=units<=2:
            raise RuntimeError("名字相位校正超出预期范围。")
        correction[str(phases[i])][x%8][f2%8]=units
    errors=[]
    for (x,f2),actual in holdout.items():
        i=x-first;j=i+f2-early
        predicted=(stops[j]-starts[i]+1700*(f2%8==phases[i])
                   -1700*((i+f2)%8==phases[0])
                   +1700*correction[str(phases[i])][x%8][f2%8])&65535
        errors.append(abs(delta(actual,predicted)))
    maximum=max(errors,default=65535)
    if maximum>64:
        raise RuntimeError(f"名字相位校正的独立长 F2 核对未通过，最大偏差 {maximum}。")
    validation=dict(points=len(errors),max_error=maximum,mean_error=round(sum(errors)/len(errors),3),
                    phase_points={str(phase):sum(1 for x,f2 in holdout if phases[x-first]==phase)
                                  for phase in set(phases)},
                    f1_min=min(x for x,f2 in holdout),f1_max=max(x for x,f2 in holdout),
                    f2_min=min(f2 for x,f2 in holdout),f2_max=max(f2 for x,f2 in holdout))
    report(f"名字相位校正留出核对：{len(errors)} 组，最大偏差 {maximum}。")
    return correction,validation


def extend_name_table(path,doc,text,*,report=lambda _:None,stop=None):
    """Extend the ending axis to cover every advertised F1/F2 pair."""
    text=switch_name.check(text)
    first,early=doc["first"],doc["early"]
    starts,stops=doc["starts"],doc["stops"]
    last=first+len(starts)-1
    max_f2=doc.get("max_f2",early+len(stops)-1)
    needed=max_f2+(last-first)
    end=early+len(stops)-1
    if end>=needed:
        doc["max_f2"]=max_f2
        return doc
    if early<switch_name.minimum(text) or needed>MAX_F2+(last-first):
        raise ValueError("无法扩展到所要求的名字计时范围。")
    route_end=switch_name.events(text,early)[-2][0]
    with Emulator("us",path) as em:
        title=title_state(em)
        if enter_story(em,title,SEED)!=SEED:
            raise RuntimeError("模拟器目标 seed 校正不符。")
        em.pulses(216)
        em.step(first-2160)
        check_route(em,text)
        begin=end+1
        em.step(begin-(route_end+1))
        current=em.state()
        for f2 in range(begin,needed+1):
            if stop and stop.is_set():raise RuntimeError("已取消名字计时表扩展。")
            em.step(2,A)
            em.step(23)
            stops.append((trainer_id(em.state())+starts[0])&65535)
            em.restore(current)
            em.step(1)
            current=em.state()
            if f2%1000==0:report(f"结束计时表 {f2}/{needed}")
    doc["max_f2"]=max_f2
    report(f"已补足 F1 {first}–{last} × F2 {early}–{max_f2} 的完整范围。")
    return doc


def setup(em,seed=SEED):
    enter_story(em,title_state(em),seed)
    em.pulses(216)
    em.step(FIRST-2160)


def entry(em,duration=2):
    em.step(duration,A)
    em.step(90-duration)
    em.step(2,A)
    em.step(38)
    em.step(1,START)
    snap=em.state()
    origin=timer_origin(snap)
    counter=u16(snap,0x41A20)
    if not 0<=counter<8 or u16(snap,0x41802)!=counter+1:
        raise RuntimeError("键盘计数未对齐。")
    phase=(counter+4)%8
    em.step(1,START)
    return origin,phase


def exit_tid(em):
    em.step(2,A)
    em.step(23)
    return trainer_id(em.state())


def build(path,output,seed=SEED):
    refs={}
    starts=[]
    stops=[]
    phases=[]
    with Emulator("us",path) as em:
        setup(em,seed)
        anchor=em.state()
        for x in range(FIRST,LAST+1):
            before=em.state()
            start,phase=entry(em)
            starts.append(start)
            phases.append(phase)
            if x in (FIRST,2673,2681):
                em.step(574-132)
                for f in range(574,600):
                    s=em.state()
                    refs[f"{x},{f}"]=exit_tid(em)
                    em.restore(s)
                    em.step()
                print(x,music(before),start,phase,refs[f"{x},588"],flush=True)
            em.restore(before)
            em.step()
            if x%200==0:print("entry",x,flush=True)
        em.restore(anchor)
        entry(em)
        em.step(EARLY-132)
        for f in range(EARLY,LATE+1):
            s=em.state()
            if timer_origin(s)!=starts[0]:raise RuntimeError("计时器起点改变。")
            stops.append((exit_tid(em)+starts[0])&65535)
            em.restore(s)
            em.step()
            if f%500==0:print("exit",f,flush=True)
    write_json(output,dict(version=1,core=CORE_BUILD,game="us",seed=seed,first=FIRST,early=EARLY,starts=starts,phases=phases,stops=stops,refs=refs))


if __name__=="__main__":
    p=argparse.ArgumentParser(description="从本机美版火红 1.1 采集双时钟参考值。")
    p.add_argument("output",type=Path)
    p.add_argument("--rom",type=Path)
    a=p.parse_args()
    build(a.rom or read_json(HOME/"games.json",{}).get("us"),a.output)

