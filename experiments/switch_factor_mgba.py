"""English mGBA 1.1 controls. In-memory branches only, no console or savedata."""
from __future__ import annotations
import argparse
import csv
from pathlib import Path
from struct import pack_into
from emulator import Emulator, u16, u32, A, START, trainer_id, timer_origin
from experiments.switch_factor_seed import enter_story,title_state,NATURAL
from finder import HOME, delta, read_json

PLAYER=0x19000+0x7300
SONG=0x086D26AC
F1=2673
F2=588
SELECT=1<<2


def music(s):
    if (u32(s,PLAYER)!=SONG or u32(s,PLAYER+52)!=0x68736D53 or u32(s,PLAYER+4)&0x80000000
            or u16(s,PLAYER+32)!=118 or u16(s,PLAYER+34)>=150):
        raise ValueError("当前模拟器快照不是受测版本和背景音乐。")
    return 150*u32(s,PLAYER+12)+u16(s,PLAYER+34)


def lag(s):
    # At counter=118 the previous tick was 0, without a track update.
    # Only one uint16 (in practice its low byte) differs from the baseline.
    if u16(s,PLAYER+34)!=118:raise ValueError("需要节拍余数为 118 的共用快照。")
    state=bytearray(s)
    pack_into("<H",state,PLAYER+34,0)
    if music(s)-music(state)!=118:raise ValueError("未能隔离背景音乐节拍。")
    return bytes(state)


def confirm(e,hold=2):
    e.step(hold,A)
    e.step(25-hold)
    return trainer_id(e.state())


def keys(e,select=0,*,letter=2,plus=2,plus_at=130):
    e.step(55)
    e.step(letter,A)
    e.step(plus_at-90-letter)
    e.step(plus,START)
    pos=plus_at+plus
    for t in (180,230,280)[:select]:
        e.step(t-pos)
        e.step(2,SELECT)
        pos=t+2
    e.step(551-pos)


def experiment(path,seed=NATURAL):
    # At -49 and +551 the unmodified song has tempoC=118.
    with Emulator("us",path) as em:
        observed=enter_story(em,title_state(em),seed)
        em.pulses(216)
        em.step(F1-49-2160)
        shared=em.state()
        rows=[]
        def group(label,*,shift=0,early=False,late=False,select=0,hold=2,entry=1,**kwargs):
            em.restore(lag(shared) if early else shared)
            em.step(49+shift)
            before=music(em.state())
            em.step(entry,A)
            em.step(35-entry)
            origin=timer_origin(em.state())
            keys(em,select,**kwargs)
            s=em.state()
            em.restore(lag(s) if late else s)
            em.step(576-551)
            for f2 in range(576,595):
                branch=em.state()
                end=music(branch)
                value=confirm(em,hold)
                rows.append(dict(arm=label,f1=F1+shift,f2=f2,select=int(select),hold=hold,
                                 start_bgm=before,end_bgm=end,origin=origin,tid=value))
                em.restore(branch)
                em.step()
        group("基准")
        group("进取名前音乐慢一帧",early=True)
        group("取名中音乐慢一帧",late=True)
        group("SELECT一次",select=1)
        group("SELECT两次",select=2)
        group("SELECT三次",select=3)
        group("进取名A按两帧",entry=2)
        group("进取名A按三帧",entry=3)
        group("首字A按三帧",letter=3)
        group("START按三帧",plus=3)
        group("START晚一帧",plus_at=131)
        group("结束A按三帧",hold=3)
        group("结束A长按",hold=13)
        group("进取名晚一帧",shift=1)
        group("复原基准")
        base={r["f2"]:dict(r) for r in rows if r["arm"]=="基准"}
        for r in rows:
            b=base[r["f2"]]
            if r["arm"]=="复原基准" and dict(r,arm="基准")!=b:
                raise RuntimeError("复原快照未能重现基准。")
            r.update(ref=b["tid"],diff=delta(r["tid"],b["tid"]),
                     d_start=r["start_bgm"]-b["start_bgm"],d_end=r["end_bgm"]-b["end_bgm"],
                     d_origin=delta(r["origin"],b["origin"]),seed=f"{observed:04X}")
        return rows


def main():
    p=argparse.ArgumentParser(description="mGBA 美版火红 1.1 单变量对照，仅使用本机 ROM。")
    p.add_argument("--rom",type=Path)
    p.add_argument("--seed",type=lambda s:int(s,16),choices=(NATURAL,0x2CEE),default=NATURAL)
    p.add_argument("--csv",type=Path,required=True)
    a=p.parse_args()
    rom=a.rom or read_json(HOME/"games.json",{}).get("us")
    if not rom:p.error("请用 --rom 选择美版火红 1.1。")
    rows=experiment(rom,a.seed)
    with a.csv.open("w",encoding="utf-8-sig",newline="") as out:
        w=csv.writer(out)
        w.writerow(["单项","F1","F2","SELECT次数","结束A帧数","进入前节拍","结束前节拍","起始时钟",
                    "实测TID","同F2基准","TID差","进入前节拍差","结束前节拍差","起始时钟差","标题实测seed"])
        for r in rows:
            w.writerow([*list(r.values())[:8],f"{r['tid']:05d}",f"{r['ref']:05d}",r["diff"],r["d_start"],r["d_end"],r["d_origin"],r["seed"]])
    for key in dict.fromkeys(r["arm"] for r in rows):
        subset=[r for r in rows if r["arm"]==key]
        r=next(r for r in subset if r["f2"]==F2)
        print(key,"不同",sum(r["diff"]!=0 for r in subset),"/",len(subset),"在 588",r["tid"],r["diff"])


if __name__=="__main__":main()
