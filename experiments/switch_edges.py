"""Offline US 1.1 A/male/2CEE test. Capture both Timer1 transitions separately.

The serialized stopped timer has its own timestamp. Estimate the interval
between the game's read and disable on one calibration point only. Neither
the ID nor the disabled counter is an input to a held-out prediction.
"""
from __future__ import annotations

import argparse
import csv
import struct
from pathlib import Path

from emulator import A, START, Emulator, timer_origin, trainer_id, u16, u32
from experiments import switch_bridge as bridge
from finder import HOME, delta, read_json

FRAME=280896
MOD=65536
VB=0x1E000-0x1EEC  # English 1.1 gMain.vblankCounter2, this core only
FIRST=2673


def disabled_time(s):
    if u16(s,0x506)!=0:
        raise ValueError("Timer1 仍在运行。")
    return (u32(s,12)+struct.unpack_from("<i",s,0x218)[0]) & 0xffffffff


def calculate(n,entry,disabled,read_delay):
    if n<=0:raise ValueError("启停计数无效。")
    return (FRAME*n+disabled-read_delay-entry)%MOD


def capture(em,button,hold,enabled):
    """A transition must be bracketed by consecutive snapshots; times are VBlank-relative."""
    if button!=A:raise ValueError("本次采样仅适用于 A 键。")
    mask=1  # GBA gMain uses bit zero; libretro A is a different bit.
    base=em.state()
    if bool(u16(base,0x506)&128)==enabled:
        raise ValueError("Timer1 起始状态错误。")
    press=release=repeat=None
    seen=[]
    for step in range(1,42):
        em.step(1,button if step<=hold else 0)
        s=em.state()
        if (u32(s,VB)-u32(base,VB))&0xffffffff!=step:
            raise ValueError("VBlank 和核心的运行步数不一致。")
        held,new,again,count=struct.unpack_from("<4H",s,VB+8)
        if new&mask and press is None:press=step
        if press and not held&mask and release is None:release=step
        if again&mask and not new&mask and repeat is None:repeat=step
        if step<=3 or step in (hold,hold+1,hold+2):seen.append(f"{step}/{new}/{held}/{count}")
        if bool(u16(s,0x506)&128)==enabled:
            if not press:raise ValueError(f"未读到游戏内按键。{seen} {u32(base,VB)} {mask} {hold}")
            return s,step,press,release,repeat," ".join(seen)
    raise ValueError("未在 41 帧内观察到计时器状态变化。")


def collect(path,xs=(2673,2681,2682,2683),ends=(3259,3260,3261,3262,3263,3573,3574),holds=(2,3,13,26),inputs=((2,2,2),)):
    with Emulator("us",path) as em:
        bridge.setup(em,bridge.SEED)
        em.step(FIRST-bridge.FIRST)
        baseline=em.state()
        if u16(baseline,0x41000)!=bridge.SEED:raise ValueError("起始 seed 不符。")
        origin=u32(baseline,12)
        delay=None
        for x,(open_hold,letter_hold,start_hold) in ((x,s) for x in xs for s in inputs):
            em.restore(baseline)
            em.step(x-FIRST)
            start,on,p0,r0,_,_=capture(em,A,open_hold,True)
            entry=(timer_origin(start)-origin-(x-FIRST+on-1)*FRAME)%MOD
            em.step(90-on)
            em.step(letter_hold,A)
            em.step(40-letter_hold)
            em.step(start_hold,START)
            if timer_origin(em.state())!=timer_origin(start):
                raise ValueError("选字期间 Timer1 起点改变。")
            pos=x+130+start_hold
            for y in sorted(ends):
                em.step(y-pos)
                pos=y
                before=em.state()
                for hold in holds:
                    em.restore(before)
                    end,off,press,release,repeat,trace=capture(em,A,hold,False)
                    n=(u32(end,VB)-u32(start,VB))&0xffffffff
                    if n!=y-x+off-on:raise ValueError("真实启停帧差与两侧快照不符。")
                    disabled=(disabled_time(end)-origin-(y-FIRST+off-1)*FRAME)%MOD
                    fit=delay is None
                    if fit:
                        delay=(u16(end,0x504)-trainer_id(end))%MOD
                        if delay>1024:raise ValueError("停表延迟超出校准范围。")
                    pred=calculate(n,entry,disabled,delay)
                    tid=trainer_id(end)
                    yield dict(f1=x,f2=y-x,absolute_finish=y,open_hold=open_hold,letter_hold=letter_hold,
                               start_hold=start_hold,hold=hold,fit=int(fit),enable_step=on,
                               disable_step=off,n=n,entry_phase=entry,disable_phase=disabled,
                               read_phase=(disabled-delay)%MOD,delay=delay,estimate=pred,tid=tid,
                               error=delta(tid,pred),counter_delay=(u16(end,0x504)-tid)%MOD,
                               entry_press=p0,entry_release=r0,exit_press=press,exit_release=release,
                               first_repeat=repeat,trace=trace)
                em.restore(before)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("output",type=Path)
    p.add_argument("--rom",type=Path)
    p.add_argument("--widths",action="store_true",help="遍历进入、首字、START、结束 A 各 2 和 3 帧。")
    args=p.parse_args()
    path=args.rom or read_json(HOME/"games.json",{}).get("us")
    if not path:raise ValueError("请用 --rom 选择英文火红 1.1 文件。")
    if args.widths:
        from itertools import product
        rows=list(collect(path,holds=(2,3),inputs=tuple(product((2,3),repeat=3))))
    else:
        rows=list(collect(path))
    with args.output.open("w",encoding="utf-8-sig",newline="") as f:
        w=csv.DictWriter(f,fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    test=[r for r in rows if not r["fit"]]
    print("holdout",len(test),"matches",sum(r["error"]==0 for r in test),"delay",rows[0]["delay"],
          "max_error",max(abs(r["error"]) for r in test))


if __name__=="__main__":main()
