"""Offline controls for the 2673/588 vs 2673/900 Switch hypothesis.
Measure both endpoints for the 2CEE timing branch. No Switch connection.
"""
from experiments.switch_bridge import (Emulator,A,BUTTONS,SEED,title_state,enter_story,exit_tid,check_route,timer_origin,HOME,read_json,delta)
from experiments.switch_name import controls,minimum
from emulator import u32
from named_finder import _check_record
from experiments.switch_diagnostics import write_csv
from pathlib import Path
import argparse


def trace(path):
    with Emulator("us",path) as em:
        enter_story(em,title_state(em),SEED)
        em.pulses(197)
        if u32(em.state(),0x1E090)!=0x0813001D:raise RuntimeError("性别菜单不符。")
        first=em.state()
        for gender in ("male","female"):
            em.restore(first)
            em.step(1,A if gender=="male" else BUTTONS["DDOWN"])
            em.step(9)
            em.pulses(18)
            em.step(2673-2160)
            start=em.state()
            for word in ("A","Red","Leaf","Leap","May","Axen"):
                em.restore(start)
                entry,phase=check_route(em,word)
                plus=controls(word)[1]
                keyed=em.state()
                for d in (588,900):
                    if d<minimum(word):continue
                    em.restore(keyed)
                    em.step(d-plus-1)
                    before=em.state()
                    if timer_origin(before)!=entry:raise ValueError("起点改变。")
                    tid=exit_tid(em)
                    _check_record(em.state(),word,gender)
                    yield dict(name=word,gender=gender,f1=2673,f2=d,start=entry,phase=phase,
                               tid=tid,read=(entry+tid)&65535)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("dest",type=Path)
    p.add_argument("--rom",type=Path)
    args=p.parse_args()
    rows=list(trace(args.rom or read_json(HOME/"games.json",{})["us"]))
    write_csv(args.dest,rows)
    values={(r["name"],r["gender"],r["f2"]):r["tid"] for r in rows}
    for row in rows:
        if row["name"] in ("Red","A","Leaf"):
            print(row["name"],row["gender"],row["f2"],row["tid"],row["start"],row["read"])
    estimate=(values["A","male",588]+values["Leaf","female",900]-values["A","male",900])%65536
    print("paired",estimate,"residual",delta(values["Red","female",588],estimate))


if __name__=="__main__":main()
