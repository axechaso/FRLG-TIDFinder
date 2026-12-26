"""Bounded, one-variable Switch comparisons. Default CLI only prints the design."""
from __future__ import annotations

import argparse
from dataclasses import dataclass, asdict, replace
import json
from pathlib import Path

from experiments import switch_cold as cold, switch_home, switch_phase
from experiments.switch_sequence import FPS
from switch_usb import DATA, StopTest, get_usb, output_path

SEED=0x2CEE
INDEX=106
F1=2673
F2=588
ADJUST=3.5
LABELS={"reads":"取名段 USB 读取","select":"SELECT 一次","hold":"结束 A 按住时间",
        "exit":"结束 A 时点","entry":"进取名时点","lead":"取名脚本提前下发"}


@dataclass(frozen=True)
class Condition:
    reads:int=0
    select:int=0
    hold:int=42
    exit:int=588
    entry:int=2673
    lead:int=100

    def keyboard(self):
        # One console-side command in both arms. Lead time and USB observation
        # are deliberately independent. SELECT consumes part of the idle gap.
        plus=int(130*1000/FPS)
        finish=round(self.exit*1000/FPS)
        cmd=cold.program((round(90*1000/FPS),plus,finish))
        if self.select:
            gap=finish-(plus+42)
            select=round(180*1000/FPS)
            between=select-(plus+42)
            remainder=finish-(select+42)
            cmd=cmd.replace(f",W{gap},+A",f",W{between},+MINUS,W42,-MINUS,W{remainder},+A")
        if self.hold!=42:cmd=cmd.removesuffix("W42,-A")+f"W{self.hold},-A"
        if self.lead:cmd=cmd.replace("clickSeq ",f"clickSeq W{self.lead},")
        return cmd,self.lead,bool(self.reads),self.hold


def design(factor):
    # The two pre-naming observations are identical in all arms.
    changes={"reads":4,"select":1,"hold":210,"exit":587,"entry":2674,"lead":0}
    if factor not in changes:raise ValueError("未知的实验变量。")
    a=Condition()
    b=replace(a,**{factor:changes[factor]})
    return [("A",a),("B",b),("B",b),("A",a)]


class Trial(cold.Cold):
    def keyboard(self,finish,watch):
        if not watch or finish!=round(self.arm.exit*1000/FPS):
            raise StopTest("取名时点与对照计划不同。")
        return self.arm.keyboard()


def encode(data):
    return json.dumps(data,ensure_ascii=False,separators=(",",":"))


def add(stream,event):
    stream.write(encode(event)+"\n")
    stream.flush()


def read_previous_skip():
    last=max(DATA.glob("coldtid-*.jsonl"),key=lambda p:p.stat().st_mtime,default=None)
    if last:
        rows=last.read_bytes().splitlines()
        if rows:
            e=json.loads(rows[-1])
            if e.get("skipped_phase") and e.get("seed")==e.get("target_seed")==SEED:
                return SEED
    return None


def continuation(factor,design,attempts):
    from experiments import switch_factor_report as report
    dest=max(DATA.glob("factor-*.jsonl"),key=lambda p:p.stat().st_mtime,default=None)
    if not dest:raise ValueError("没有可续测的批次。")
    path=dest.with_suffix(".plans.ndjson")
    plans=[json.loads(s) for s in path.read_bytes().splitlines() if s.strip()]
    rows=report.analyze(dest)
    if (not rows or not plans or plans[0].get("design")!=design or plans[0].get("factor")!=factor
            or plans[0].get("attempts")!=attempts or len(plans)!=len(rows)+1 or len(rows)>=attempts
            or rows[-1]["状态"]!="中止" or any(r["状态"] not in ("完成","偏行","中止") for r in rows)):
        raise ValueError("仅可在同一项、同样上限且剩余次数足够时续测上次中止的批次。")
    return dest,len(rows),sum(r["状态"]=="完成" for r in rows)


def run(factor,*,attempts=7,report=print,notify=None,stop=None,path=None,connector=get_usb,resume=False):
    cases=design(factor)
    if type(attempts)!=int or not 4<=attempts<=12:
        raise ValueError("重开上限应为 4 到 12。")
    table=path or cold.locate_table()
    if not table:raise ValueError("请选择本地 fr_eng_nx.bin。")
    row=cold.choose_row(cold.find_seed(table,SEED),INDEX)
    fixed=dict(mode="switch_factor",version=1,factor=factor,index=INDEX,ms=row.ms,
               target_seed=SEED,adjust=ADJUST,locked=True,auto=True,watch=True)
    plan=[dict(arm=letter,settings=asdict(a),command=a.keyboard()[0]) for letter,a in cases]
    dest,used,done=continuation(factor,plan,attempts) if resume else (output_path("factor",".jsonl"),0,0)
    report(str(dest))
    mode="a" if resume else "x"
    with dest.with_suffix(".plans.ndjson").open(mode,encoding="utf-8") as pre, \
            dest.open(mode,encoding="utf-8") as log:
        if not resume:add(pre,dict(**fixed,design=plan,attempts=attempts))
        with connector() as link:
            t=Trial(link,report=report,stop=stop)
            t.skipped_prompt_word=read_previous_skip()
            for n in range(used+1,attempts+1):
                letter,a=cases[done]
                t.arm=a
                t.timeline=[]
                before=link.read_calls
                e=dict(**fixed,**plan[done],round=n,slot=done+1,planned_f1=a.entry,planned_f2=a.exit)
                add(pre,e)
                report(f"第 {n} 次重开  ·  {LABELS[factor]}  {letter}  ·  有效进度 {done}/4")
                try:
                    switch_home.relaunch(t)
                    t.identify_cold()
                    seed=t.title_press(row,ADJUST)
                    e.update(seed=seed,seed_hit=seed==SEED)
                    if seed!=SEED:
                        report("偏行，本组参数保持不变。")
                    else:
                        data=t.to_name(row,seed,f1=a.entry,f2=a.exit,watch=True)
                        e.update(data)
                        e["signature"]=switch_phase.before_name(t.timeline)
                        e["script_ok"]=any(p.get("command")==e["command"] for p in t.timeline)
                        if data["keyboard_reads"]!=a.reads or not e["script_ok"]:
                            raise StopTest("读取次数或按键脚本与计划不符，本次不计入对照。")
                        done+=1
                except (Exception,KeyboardInterrupt) as exc:
                    e["error"]=str(exc) or "已取消"
                    raise
                finally:
                    t.finish_script()
                    e.update(timeline=t.timeline,reads=link.read_calls-before)
                    add(log,e)
                    if notify:notify(e)
                if done==4:break
                if n<attempts:t.pause(1.5)
    report(f"{LABELS[factor]}  ·  完成 {done}/4  ·  实际重开 {n} 次")
    return done==4


def main():
    p=argparse.ArgumentParser(description="英文火红、普通存档。单项对照默认不连接主机。")
    p.add_argument("factor",choices=LABELS)
    p.add_argument("--run",action="store_true",help="关闭并重开游戏，放弃未保存进度。只用已绑定的第二个用户。")
    p.add_argument("--attempts",type=int,default=7)
    p.add_argument("--resume",action="store_true",help="在原上限内继续上一个中止的批次")
    p.add_argument("--table",type=Path)
    a=p.parse_args()
    for key,arm in design(a.factor):
        print(key,asdict(arm),arm.keyboard()[0])
    if not a.run:return 0
    try:return 0 if run(a.factor,attempts=a.attempts,path=a.table,resume=a.resume) else 1
    except (StopTest,OSError,ValueError) as exc:p.exit(2,str(exc)+"\n")


if __name__=="__main__":raise SystemExit(main())
