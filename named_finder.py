"""English FireRed: controlled, natural mGBA replay with no edited state or save."""
from __future__ import annotations

import argparse
import csv
from dataclasses import dataclass
from pathlib import Path

from emulator import Emulator, A, u32, trainer_id
from finder import HOME, MIN_F2, PHASE_TICKS, Profile, delta, id16, read_json, write_json
from experiments import switch_name as names
from experiments.switch_search import phase_shift, starts_for_gender

BUTTONS={"A":A,"PLUS":1<<3,"MINUS":1<<2,"DUP":1<<4,"DDOWN":1<<5,"DLEFT":1<<6,"DRIGHT":1<<7}
ZERO=972
BASE=2220


@dataclass(frozen=True)
class Result:
    target:int
    player:str
    gender:str
    f1:int
    f2:int
    predicted:int
    attempts:int


def profile_for(player,gender):
    names.check(player)
    base=Profile.load("us",cached=False)
    starts=starts_for_gender(gender,"natural",base.first,base.starts)
    offset=phase_shift(player)
    phases=[(p+offset)%8 for p in base.phases]
    # Re-anchor so that Profile.index removes exactly the original anchor cost.
    stops=[(v-base.delay(0,MIN_F2+j)+PHASE_TICKS*((MIN_F2+j)%8==phases[0]))&65535
           for j,v in enumerate(base.stops)]
    return Profile("us",base.first,starts,stops,phases=phases)


def timeline(player,gender,f1,f2):
    """Button-down events, zero-based frames, each held one frame."""
    names.check_gender(gender)
    if not BASE<=f1<=3769 or f1+f2>5849:raise ValueError("超出英文火红模拟器时间表。")
    yield from ((180+i*60,"A") for i in range(13))
    for i in range(216):
        yield ZERO+i*10,"DDOWN" if gender=="female" and i==197 else "A"
    for f,k in names.events(player,f2):
        yield ZERO+f1+f,k


def export(path,r):
    with Path(path).open("w",encoding="utf-8-sig",newline="") as fp:
        w=csv.writer(fp)
        w.writerow(["平台","TID","主角名","性别","F1","F2","SELECT次数","绝对帧(从0计)","按键","按住帧数"])
        n=len(names.controls(r.player)[2])
        for f,k in timeline(r.player,r.gender,r.f1,r.f2):
            w.writerow(["mGBA US 1.1",f"{r.target:05d}",r.player,names.GENDERS[r.gender],r.f1,r.f2,n,
                        f,{"MINUS":"SELECT","PLUS":"START","DDOWN":"DOWN","DUP":"UP",
                           "DLEFT":"LEFT","DRIGHT":"RIGHT"}.get(k,k),1])


def _check_record(state,player,gender):
    pointer=u32(state,0x1E00C)
    pos=pointer-0x02000000+0x21000
    if (not 0x02024000<=pointer<0x02025200 or pointer%4 or
            state[pos:pos+9]!=names.encode(player).ljust(8,b"\xff")+bytes([names.gender_byte(gender)])):
        raise RuntimeError("键盘输入后读到的实际主角名或性别不符。")


def cold_replay(rom,player,gender,f1,f2,stop=lambda:False):
    # Deliberately consume the exported timeline independently of the branch search.
    with Emulator("us",rom,render=True) as em:
        cursor=0
        for f,k in timeline(player,gender,f1,f2):
            if stop():return None
            em.step(f-cursor)
            em.step(1,BUTTONS[k])
            cursor=f+1
        em.step(24)
        state=em.state()
        _check_record(state,player,gender)
        return em.finish(trainer_id(state),stop,player=player,gender=gender)


def _sample(em,player,gender,f2,expected_origin):
    if em.begin_name()!=expected_origin:raise RuntimeError("进入取名的时钟与性别表不一致。")
    pos=35
    for frame,key in names.events(player,f2)[1:]:
        em.step(frame-pos)
        em.step(1,BUTTONS[key])
        pos=frame+1
    em.step(24)
    state=em.state()
    _check_record(state,player,gender)
    return trainer_id(state)


def solve(rom,target,player,gender,*,limit=128,report=lambda msg:None,stop=lambda:False,resume=True):
    """Return only an exact TID confirmed again after a fresh, unmodified boot."""
    id16(target)
    if type(limit)!=int or not 1<=limit<=2000:raise ValueError("验证数量应为 1–2000 组。")
    player=names.check(player)
    profile=profile_for(player,gender)
    low=names.minimum(player)
    # The hex key keeps differently capitalized names separate on Windows.
    cache=HOME/"Named"/f"us-v1-{player.encode('ascii').hex()}-{gender}-{target:05d}.json"
    previous=read_json(cache,{}) if resume else {}
    if not isinstance(previous,dict):previous={}
    pair=previous.get("pair")
    if (isinstance(pair,list) and len(pair)==2 and all(type(v)==int for v in pair)
            and profile.contains(*pair) and pair[1]>=low):
        report(f"从头复验上次命中的 F1 {pair[0]}，F2 {pair[1]}。")
        actual=cold_replay(rom,player,gender,*pair,stop)
        if stop():return None
        if actual==target:
            return Result(target,player,gender,*pair,profile.at(*pair).predicted,0)
    rows=profile.search(target,16,f2_range=(low,profile.max_f2))
    # Group similar F1s to reuse the same starting state. Short waits first.
    rows.sort(key=lambda r:(abs(delta(r.value,target))//3,(r.f2-low)//240,r.f1+r.f2))
    tried=previous.get("tried",[])
    tried={tuple(r) for r in tried if isinstance(r,list) and len(r)==2 and all(type(v)==int for v in r)} if isinstance(tried,list) else set()
    if tried:
        pending=[r for r in rows if r.pair not in tried]
        if pending:rows=pending
        else:tried.clear()
    match=None
    n=0
    with Emulator("us",rom) as em:
        first=em.boot(gender)
        if first!=profile.first:raise RuntimeError("与英文火红启动脚本不符。")
        initial=em.state()
        for j in range(0,min(len(rows),limit),12):
            em.restore(initial)
            prev=first
            for row in sorted(rows[j:min(j+12,limit)],key=lambda r:r.f1):
                if stop():return None
                em.step(row.f1-prev)
                prev=row.f1
                ready=em.state()
                tid=_sample(em,player,gender,row.f2,profile.starts[prev-first])
                n+=1
                report(f"第 {n} 组    F1 {row.f1}    F2 {row.f2}    读到 {tid:05d}    差 {delta(tid,target):+d}")
                if tid==target:
                    match=row
                    break
                tried.add(row.pair)
                em.restore(ready)
            if match:break
            if resume:write_json(cache,dict(tried=sorted(tried)))
    if not match or stop():return None
    report(f"匹配 {target:05d}，正在从断电启动完整重放，并核对新档主角名、性别和 TID。")
    actual=cold_replay(rom,player,gender,*match.pair,stop)
    if stop():return None
    if actual!=target:raise RuntimeError("独立冷启动复验失败，未返回这组参数。")
    if resume:write_json(cache,dict(pair=match.pair))
    return Result(target,player,gender,*match.pair,match.predicted,n)


def main():
    p=argparse.ArgumentParser(description="英文火红 1.1 mGBA 全流程精确验证，不连接 Switch。")
    p.add_argument("tid",type=int)
    p.add_argument("--player",required=True,type=names.check)
    p.add_argument("--gender",required=True,type=names.gender_arg)
    p.add_argument("--rom",type=Path)
    p.add_argument("--limit",type=int,default=128)
    p.add_argument("--csv",type=Path)
    p.add_argument("--fresh",action="store_true",help="跳过本机过去的搜索记录，从头搜索。")
    args=p.parse_args()
    rom=args.rom or read_json(HOME/"games.json",{}).get("us")
    if not rom:p.error("请提供美版 1.1 ROM。")
    result=solve(rom,args.tid,args.player,args.gender,limit=args.limit,report=print,resume=not args.fresh)
    if result is None:p.exit(1,"本轮没有复验通过的参数。\n")
    print(f"冷启动复验    {result.player}    {names.GENDERS[result.gender]}    F1 {result.f1}    "
          f"F2 {result.f2}    TID {result.target:05d}")
    if args.csv:export(args.csv,result)


if __name__=="__main__":main()
