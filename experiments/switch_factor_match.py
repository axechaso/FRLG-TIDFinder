"""Supplementary controls against a frozen list of earlier baseline runs."""
from __future__ import annotations
import argparse
from dataclasses import asdict
import json
from pathlib import Path
from experiments import switch_factors as f, switch_factor_report as report
from switch_usb import DATA, get_usb, StopTest, output_path


def key(d):
    fields=tuple(d.get(k) for k in report.FIELDS)
    return fields if None not in fields else None


def baselines(folder=DATA):
    # No TID in the keys, ranking or eligibility criteria. Every valid
    # baseline is retained, including multiple observations at a single key.
    groups={}
    for path in sorted(folder.glob("factor-*.jsonl")):
        for d in report.analyze(path):
            if d["状态"]!="完成" or d["组别"]!="A":continue
            k=key(d)
            if k is not None:groups.setdefault(k,[]).append([path.name,d["轮次"]])
    return groups


def summarize(e):
    d=report.describe("",e["round"],e,None)
    marks=e.get("observations") or []
    if len(marks)>=2:d.update(新游戏帧=marks[0],说明末页帧=marks[1])
    return key(d)


def run(factor,attempts=5,*,path=None,stop=None,reporter=print,connector=get_usb):
    if factor not in ("select","hold","reads","lead") or type(attempts)!=int or not 1<=attempts<=8:
        raise ValueError("对照项或补测上限不符。")
    controls=baselines()
    if not controls:raise ValueError("本机没有完整的 A 组观测。")
    table=path or f.cold.locate_table()
    if not table:raise ValueError("未找到 Ten Lines 表。")
    row=f.cold.choose_row(f.cold.find_seed(table,f.SEED),f.INDEX)
    arm=f.design(factor)[1][1]
    fixed=dict(mode="switch_matched",factor=factor,index=f.INDEX,target_seed=f.SEED,ms=row.ms,
               locked=True,adjust=f.ADJUST,planned_f1=arm.entry,planned_f2=arm.exit,arm="B",watch=True,
               settings=asdict(arm),command=arm.keyboard()[0])
    dest=output_path("matched",".jsonl")
    reporter(str(dest))
    with dest.with_suffix(".plans.ndjson").open("x",encoding="utf8") as plans, dest.open("x",encoding="utf8") as log:
        f.add(plans,dict(**fixed,variables=report.FIELDS,attempts=attempts,
                         controls=[[k,refs] for k,refs in controls.items()]))
        reporter(f"锁定 {len(controls)} 组取名前状态，仅补测 {f.LABELS[factor]} 的 B 组。")
        with connector() as link:
            t=f.Trial(link,report=reporter,stop=stop)
            t.arm=arm
            for n in range(1,attempts+1):
                t.timeline=[]
                e=dict(**fixed,round=n)
                before=link.read_calls
                f.add(plans,e)
                reporter(f"第 {n}/{attempts} 轮")
                try:
                    f.switch_home.relaunch(t)
                    t.identify_cold()
                    seed=t.title_press(row,f.ADJUST)
                    e.update(seed=seed,seed_hit=seed==f.SEED)
                    if seed==f.SEED:
                        e.update(t.to_name(row,seed,f1=arm.entry,f2=arm.exit,watch=True))
                        e["script_ok"]=any(p.get("command")==e["command"] and p.get("scheduled")==5393
                                           for p in t.timeline)
                        if not e["script_ok"] or e["keyboard_reads"]!=arm.reads:
                            raise StopTest("发送或读取与计划不同。")
                        e["timeline"]=t.timeline
                        k=summarize(e)
                        e.update(preconditions=k,references=controls.get(k,[]))
                        reporter(f"匹配 {len(e['references'])} 条基准观测。")
                except (Exception,KeyboardInterrupt) as exc:
                    e.update(error=str(exc) or "已取消")
                    raise
                finally:
                    t.finish_script()
                    e.update(timeline=t.timeline,reads=link.read_calls-before)
                    f.add(log,e)
                if e.get("references"):return True
                if n<attempts:t.pause(1.5)
    return False


if __name__=="__main__":
    p=argparse.ArgumentParser(description="补测一项 B 组，按开始前冻结的条件匹配既有基准。默认不连主机。")
    p.add_argument("factor",choices=("select","hold","reads","lead"))
    p.add_argument("--attempts",type=int,default=5)
    p.add_argument("--run",action="store_true",help="将自动关闭并重开游戏，丢弃未保存进度。")
    p.add_argument("--table",type=Path)
    a=p.parse_args()
    print("可匹配基准",baselines())
    if a.run:
        try:raise SystemExit(0 if run(a.factor,a.attempts,path=a.table) else 1)
        except (OSError,StopTest,ValueError) as exc:p.exit(2,str(exc)+"\n")
