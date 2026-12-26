"""Reproduce the US female entry clocks and the keyboard phase experiment locally.

Only the NX comparison uses the controlled title timer. named_finder.cold_replay
always runs from a clean boot using buttons alone.
"""
import argparse
import csv
from pathlib import Path

from emulator import Emulator, A, CORE_BUILD, timer_origin, u32
from experiments.switch_bridge import check_route, exit_tid, setup, SEED, BUTTONS
from experiments.switch_factor_seed import NATURAL, title_state, enter_story
from experiments.switch_search import name_table, phase_shift
from experiments import switch_name as names
from finder import HOME, read_json, write_json, delta
from named_finder import _check_record

WORDS=("A","B","AB","ABC","BLUE","ASh","Ash","Leaf","Axen","FIRE123","Blue123",
       "FireA","7","0123456","99Z","Zz9","aAA","AaA","AaAa","abcZ1","123Zz","AAaaA90")


def build(rom,dest,nx):
    if dest.exists():raise ValueError("目标文件已存在，请选一个新的文件名。")
    first,last,seed=(2440,4200,SEED) if nx else (2220,3769,NATURAL)
    starts=[]
    with Emulator("us",rom) as em:
        if nx:
            enter_story(em,title_state(em),seed)
            em.pulses(197)
            if u32(em.state(),0x1E090)!=0x0813001D:raise RuntimeError("性别菜单未就绪。")
            em.step(1,BUTTONS["DDOWN"])
            em.step(9)
            em.pulses(18)
            em.step(first-2160)
        else:
            if em.boot("female")!=first:raise RuntimeError("启动路线不符。")
        for x in range(first,last+1):
            s=em.state()
            hold=2 if nx else 1
            em.step(hold,A)
            em.step(35-hold)
            v=timer_origin(em.state())
            if x in (first,first+1,first+233,last):
                em.restore(s)
                origin=check_route(em,"A")[0] if nx else em.begin_name()
                if origin!=v:raise RuntimeError("启动时钟核对失败。")
                if nx:em.step(180-131)
                else:em.type_name();em.step(180-131)
                exit_tid(em)
                _check_record(em.state(),"A","female")
            starts.append(v)
            em.restore(s)
            em.step()
    write_json(dest,dict(game="us",gender="female",version=1,seed=seed,first=first,
                         core=CORE_BUILD,starts=starts))


def measure(rom):
    base=name_table("A")
    with Emulator("us",rom) as em:
        setup(em)
        init=em.state()
        for phase in sorted(set(base.phase),reverse=True):
            i=base.phase.index(phase)
            em.restore(init)
            em.step(i)
            before=em.state()
            for word in WORDS:
                em.restore(before)
                origin,_=check_route(em,word)
                if origin!=base.start[i]:raise RuntimeError("计时表不同步。")
                _,plus,taps=names.controls(word)
                f2=((plus+107)//8)*8
                em.step(f2-plus-1)
                for j in range(8):
                    ready=em.state()
                    actual=exit_tid(em)
                    _check_record(em.state(),word,"male")
                    original=base.at(base.first+i,f2+j)
                    predicted=(original+1700*((j==(phase+phase_shift(word))%8)-(j==phase)))&65535
                    yield [word,base.first+i,f2+j,len(taps),phase,(phase+phase_shift(word))%8,
                           f"{actual:05d}",delta(actual,original),delta(actual,predicted)]
                    em.restore(ready)
                    em.step()


def main():
    p=argparse.ArgumentParser(description="重建英文火红女主计时表，或验证不同名字的 SELECT 相位。")
    p.add_argument("mode",choices=("nx","natural","phase"))
    p.add_argument("output",type=Path)
    p.add_argument("--rom",type=Path)
    args=p.parse_args()
    rom=args.rom or read_json(HOME/"games.json",{}).get("us")
    if not rom:p.error("请指定英文火红 1.1 本地游戏文件。")
    if args.mode!="phase":return build(rom,args.output,args.mode=="nx")
    rows=list(measure(rom))
    with args.output.open("w",encoding="utf-8-sig",newline="") as f:
        w=csv.writer(f)
        w.writerow(["主角名","F1","F2","SELECT次数","基准相位","预测相位","实测TID","原误差","相位调整后误差"])
        w.writerows(rows)
    print(len(rows),"组，最大误差",max(abs(r[-1]) for r in rows))


if __name__=="__main__":main()
