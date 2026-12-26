"""Separate the title timer from title button timing. English mGBA 1.1, local snapshots only."""
from __future__ import annotations
import argparse
import csv
from pathlib import Path
from struct import pack_into,unpack_from
from emulator import Emulator, A, u16, u32
from finder import HOME,read_json,delta

NATURAL=0x24D2
SEEDS=(NATURAL,0x2CEE,0x2CED,0x2CEF,0x7604,0xE475,0x2CEE,NATURAL)


def phase(s,want):
    # Serialized last update and next overflow describe the same timer.
    # Preserve the full period. Never set gTrainerId or gRngValue.
    last,nxt=unpack_from("<ii",s,0x218)
    if not (-65536<last<=0 and nxt-last==65536 and u16(s,0x504)==0 and u16(s,0x506)==128
            and u16(s,0x214)==0 and u16(s,0x41000)==0):
        raise ValueError("此快照不在预期的标题计时阶段。")
    elapsed=(-last+want-NATURAL)&65535
    fork=bytearray(s)
    pack_into("<ii",fork,0x218,-elapsed,65536-elapsed)
    return bytes(fork)


def title_state(em):
    em.step(180)
    for _ in range(5):
        em.step(1,A)
        em.step(59)
    s=em.state()
    if phase(s,NATURAL)!=s:raise RuntimeError("原始计时状态有变化。")
    return s


def enter_story(em,title,seed):
    em.restore(phase(title,seed))
    em.step(1,A)
    menu=em.state()
    observed=u16(menu,0x41000)
    if observed!=seed or u16(menu,0x506)!=0:
        raise ValueError("标题读数未命中预定 seed，中止。")
    em.step(59)
    for _ in range(7):
        em.step(1,A)
        em.step(59)
    em.step(12)
    return observed


def experiment(path):
    from experiments.switch_factor_mgba import keys, music, confirm, F1
    data=[]
    with Emulator("us",path) as em:
        title=title_state(em)
        for n,seed in enumerate(SEEDS,1):
            observed=enter_story(em,title,seed)
            em.pulses(216)
            em.step(60+F1-2220)
            before=em.state()
            start=music(before)
            origin=em.begin_name()
            keys(em)
            s=em.state()
            em.restore(s)
            em.step(576-551)
            for f2 in range(576,595):
                snapshot=em.state()
                end=music(snapshot)
                tid=confirm(em)
                data.append((n,f"{observed:04X}",F1,f2,start,end,origin,f"{tid:05d}"))
                em.restore(snapshot)
                em.step()
            print(n,f"{observed:04X}",start,origin,data[-7][-1],flush=True)
    ref={(r[1],r[3]):r[4:] for r in data}
    if any(r[4:]!=ref[r[1],r[3]] for r in data):
        raise RuntimeError("同 seed 复验未复现。")
    return [(*r,delta(int(r[-1]),int(ref["2CEE",r[3]][-1]))) for r in data]


def main():
    p=argparse.ArgumentParser(description="固定标题输入时点，单测初始 seed。仅使用本机美版火红 1.1。")
    p.add_argument("--rom",type=Path)
    p.add_argument("--csv",type=Path,required=True)
    a=p.parse_args()
    rom=a.rom or read_json(HOME/"games.json",{}).get("us")
    if not rom:p.error("请用 --rom 选择美版火红 1.1。")
    rows=experiment(rom)
    with a.csv.open("w",encoding="utf-8-sig",newline="") as fp:
        out=csv.writer(fp)
        out.writerow(["序号","标题实测seed","F1","F2","进入前节拍","结束前节拍","起始时钟","实测TID","相对2CEE差值"])
        out.writerows(rows)


if __name__=="__main__":main()
