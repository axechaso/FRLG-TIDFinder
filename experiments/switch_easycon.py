"""Replay the naming route through an EasyCon ScriptContext, or export it offline.

t0 is the scheduled A on the last instructions page. This module never selects
a user, closes a game or presses A after the naming sequence. CLI is offline.
"""
from __future__ import annotations
import argparse
import csv
from dataclasses import asdict,dataclass
from pathlib import Path
import time
from experiments.switch_sequence import allowed,FPS
from experiments import switch_name


@dataclass(frozen=True)
class Press:
    ms:int
    key:str
    hold_ms:int
    stage:str


def route(f1=2673,f2=587,story=None,*,player="A",gender="male"):
    female=switch_name.check_gender(gender)=="female"
    if story is None:story=47 if female else 46
    if not all(type(x) is int for x in (f1,f2,story)) or not (
            allowed(f1,f2) and 44<=story<=51):
        raise ValueError("请核对 F1、F2 与剧情按键次数。")
    start=round(f1*1000/FPS)
    if 800+(story-1)*400+500>=start:raise ValueError("剧情按键和进取名时间重叠。")
    if female and story<45:raise ValueError("女主角路线需要选择性别后再按 A。")
    plan=[Press(0,"A",42,"说明末页")]
    for i in range(story):
        down=female and i==43
        plan.append(Press(800+i*400,"DOWN" if down else "A",42,"性别选择" if down else f"剧情 {i+1}"))
    letter=0
    for frame,key in switch_name.events(player,f2):
        if frame==0:stage="进取名"
        elif frame==f2:stage="结束 A"
        elif key=="A":
            stage=f"第 {letter+1} 字 {player[letter]}"
            letter+=1
        else:stage={"MINUS":"SELECT","PLUS":"START"}.get(key,"移动")
        ms=round(frame*1000/FPS)
        if player=="A" and key=="PLUS":ms=int(frame*1000/FPS)
        button={"DDOWN":"DOWN","DUP":"UP","DLEFT":"LEFT","DRIGHT":"RIGHT"}.get(key,key)
        plan.append(Press(start+ms,button,switch_name.HOLD,stage))
    return plan


def play(ctx,verify,*,f1=2673,f2=587,story=None,player="A",gender="male",clock=time.perf_counter,sleep=time.sleep):
    """Use ctx.press() only once a supplied scene check succeeds. Time from one origin."""
    plan=route(f1,f2,story,player=player,gender=gender)
    if not ctx.is_running() or not verify("说明末页"):raise RuntimeError("尚未核对说明末页。")
    origin=clock()
    log=[]
    for p in plan:
        if p.stage in ("性别选择","进取名"):
            until=origin+p.ms/1000-.18
            while clock()<until:
                if not ctx.is_running():raise RuntimeError("脚本已停止。")
                sleep(max(0,min(.04,until-clock())))
            if not verify(p.stage):raise RuntimeError(f"当前画面未核对为{p.stage}。")
        while True:
            if not ctx.is_running():raise RuntimeError("脚本已停止。")
            delay=origin+p.ms/1000-clock()
            if delay<=0:break
            sleep(min(.04,delay))
        now=(clock()-origin)*1000
        if now-p.ms>10:raise RuntimeError(f"{p.stage} 超过计划时点 10 ms，停止。")
        if not ctx.is_running():raise RuntimeError("脚本已停止。")
        if hasattr(ctx,"button_map") and p.key not in ctx.button_map:raise RuntimeError("伊机控不支持这个按键。")
        ctx.press(p.key,p.hold_ms)
        log.append((p.stage,p.ms,round(now,3)))
    return log


def export(path,plan):
    with path.open("w",encoding="utf-8-sig",newline="") as f:
        w=csv.DictWriter(f,fieldnames=["ms","key","hold_ms","stage"])
        w.writeheader()
        w.writerows(asdict(p) for p in plan)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description="导出伊机控时序，离线运行，不连接手柄。")
    parser.add_argument("--f1",type=int,default=2673)
    parser.add_argument("--f2",type=int,default=587)
    parser.add_argument("--story",type=int)
    parser.add_argument("--player",type=switch_name.check,default="A")
    parser.add_argument("--gender",type=switch_name.gender_arg,default="male")
    parser.add_argument("--csv",type=Path,required=True)
    a=parser.parse_args()
    sequence=route(a.f1,a.f2,a.story,player=a.player,gender=a.gender)
    export(a.csv,sequence)
    print(len(sequence),"次按键，说明末页 A 至结束 A",sequence[-1].ms,"ms")
