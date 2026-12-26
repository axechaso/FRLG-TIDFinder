"""Replay the English mGBA export from a fresh boot using only its recorded input."""
import argparse
import csv
from pathlib import Path

from emulator import Emulator,trainer_id
from finder import HOME,read_json
from experiments.switch_name import check,gender_arg
from switch_usb import as_id

BUTTONS={"A":256,"SELECT":4,"START":8,"UP":16,"DOWN":32,"LEFT":64,"RIGHT":128}


def read_export(source):
    with Path(source).open(encoding="utf-8-sig",newline="") as stream:
        rows=list(csv.reader(stream))
    if not 230<=len(rows)<=400 or any(len(r)!=10 for r in rows):
        raise ValueError("请提供英文火红模拟器导出的逐帧按键 CSV。")
    rows=rows[1:]
    header=rows[0][:7]
    title,target,name,gender,f1,f2,taps=header
    if title!="mGBA US 1.1" or any(row[:7]!=header for row in rows):
        raise ValueError("导出的游戏或目标信息不一致。")
    keys=[(int(r[7]),r[8]) for r in rows]
    if (any(r[9]!="1" for r in rows) or any(not 0<=f<=6821 or k not in BUTTONS for f,k in keys)
            or any(a[0]>=b[0] for a,b in zip(keys,keys[1:]))
            or keys[13]!=(972,"A") or keys[229]!=(972+int(f1),"A")
            or keys[-1]!=(972+int(f1)+int(f2),"A")
            or sum(k=="SELECT" for f,k in keys)!=int(taps)):
        raise ValueError("脚本帧数、按键或 SELECT 次数不一致。")
    return as_id(target),check(name),gender_arg(gender),keys


def run(rom,source):
    target,player,gender,keys=read_export(source)
    with Emulator("us",rom,render=True) as em:
        now=0
        for f,k in keys:
            em.step(f-now)
            em.step(1,BUTTONS[k])
            now=f+1
        em.step(24)
        value=em.finish(trainer_id(em.state()),player=player,gender=gender)
        if value!=target:raise RuntimeError(f"预期 {target:05d}，读到 {value:05d}。")
        return value


if __name__=="__main__":
    p=argparse.ArgumentParser(description="从 mGBA 导出文件独立验证英文火红按键。")
    p.add_argument("csv",type=Path,nargs="+")
    p.add_argument("--rom",type=Path)
    args=p.parse_args()
    rom=args.rom or read_json(HOME/"games.json",{}).get("us")
    if not rom:p.error("请选择英文火红 1.1。")
    for src in args.csv:print(f"{src.name}    TID {run(rom,src):05d}    通过")
