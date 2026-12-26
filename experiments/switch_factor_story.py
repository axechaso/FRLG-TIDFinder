"""Emulator story inputs. Both branches must be at the same naming prompt."""
import argparse
import csv
from pathlib import Path
from emulator import Emulator, A, u32, timer_origin
from experiments.switch_factor_mgba import keys, music, confirm, F1
from experiments.switch_factor_seed import title_state,enter_story
from finder import HOME, read_json,delta

PROMPT=0x081301D9


def experiment(path):
    data=[]
    with Emulator("us",path) as em:
        enter_story(em,title_state(em),0x2CEE)
        em.step(2,A)
        em.step(46)
        shared=em.state()
        for extra in (None,10,45,90,None):
            em.restore(shared)
            for n in range(94):
                em.step(2,A)
                em.step(10)
                em.step(2,A if extra==n else 0)
                em.step(10)
            em.step(F1-48-94*24)
            state=em.state()
            if u32(state,0x1e090)!=PROMPT or state[0x506]!=0:
                raise ValueError(f"多按时点 {extra} 未能对齐主角取名提示。")
            beat=music(state)
            em.step(2,A)
            em.step(33)
            origin=timer_origin(em.state())
            keys(em)
            em.step(576-551)
            for f2 in range(576,595):
                s=em.state()
                end=music(s)
                tid=confirm(em)
                data.append((94+int(extra is not None),"" if extra is None else 60+24*extra,F1,f2,beat,end,origin,tid))
                em.restore(s)
                em.step()
            print(extra,beat,origin,data[-7][-1],flush=True)
    if data[:19]!=data[-19:]:raise ValueError("基准复原失败。")
    return [(*r[:-1],f"{r[-1]:05d}",delta(r[-1],data[r[3]-576][-1])) for r in data]


if __name__=="__main__":
    p=argparse.ArgumentParser(description="美版火红 1.1 额外剧情 A 对照。")
    p.add_argument("--rom",type=Path)
    p.add_argument("--csv",type=Path,required=True)
    a=p.parse_args()
    rom=a.rom or read_json(HOME/"games.json",{}).get("us")
    if not rom:p.error("请用 --rom 选择美版火红 1.1。")
    rows=experiment(rom)
    with a.csv.open("w",encoding="utf-8-sig",newline="") as out:
        writer=csv.writer(out)
        writer.writerow(["剧情A次数","额外按键相对帧","F1","F2","进入前节拍","结束前节拍","起始时钟","实测TID","与基准差"])
        writer.writerows(rows)
