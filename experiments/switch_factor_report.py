"""Check predeclared Switch ABBA pairs without filtering on their TID."""
from __future__ import annotations
import argparse
import csv
import json
from pathlib import Path
from dataclasses import asdict
from experiments import switch_factors as f
from experiments.switch_metrics import describe
from switch_usb import DATA

UNITS={"reads":"次","select":"次","exit":"帧","entry":"帧","hold":"ms","lead":"ms"}
FIELDS=("新游戏帧","说明末页帧","剧情A次数","说明前段基准","说明后段基准","剧情开始基准",
        "节拍基准","DMA基准","驱动基准","进取名前进度参照")


def value(factor,cond):
    return f"{cond[factor]} {UNITS[factor]}"


def check_plan(e,plan,header,slot):
    factor=e["factor"]
    declared=f.design(factor)
    if not 1<=slot<=4 or e.get("slot")!=slot:return False
    arm,a=declared[slot-1]
    expected=dict(arm=arm,settings=asdict(a),command=a.keyboard()[0])
    if not header or not plan or not 1<=e["round"]<=header.get("attempts",0):return False
    fixed=dict(mode="switch_factor",version=1,factor=factor,index=f.INDEX,
               target_seed=f.SEED,adjust=f.ADJUST,locked=True,auto=True,watch=True)
    if not all(e.get(k)==header.get(k)==v for k,v in fixed.items()):return False
    if header.get("design")!=[dict(arm=l,settings=asdict(x),command=x.keyboard()[0]) for l,x in declared]:return False
    wanted=dict(**fixed,**expected,ms=header.get("ms"),slot=slot,round=e["round"],planned_f1=a.entry,planned_f2=a.exit)
    return plan==wanted and all(e.get(k)==v for k,v in wanted.items())


def classify(e,paired):
    if not paired:return "计划不符"
    if e.get("error"):return "中止"
    if e.get("seed")!=f.SEED:return "偏行" if e.get("seed") is not None else "未核对"
    if (not e.get("seed_hit") or not e.get("tid") or not e.get("script_ok") or
            e.get("keyboard_reads")!=e["settings"]["reads"] or
            e.get("planned_base")!=2721 or e.get("planned_f0")!=2240 or
            not any(s.get("command")==e.get("command") and s.get("scheduled")==2720+e["planned_f1"]
                    for s in e.get("timeline",[]))):
        return "未核对"
    return "完成"


def analyze(path):
    pre=path.with_suffix(".plans.ndjson")
    log=[json.loads(s) for s in path.read_bytes().splitlines() if s.strip()]
    lines=[json.loads(s) for s in pre.read_bytes().splitlines() if s.strip()] if pre.exists() else []
    header=lines[0] if lines else {}
    slot=1
    out=[]
    for n,e in enumerate(log,1):
        plan=lines[n] if n<len(lines) else None
        paired=e.get("round")==n and check_plan(e,plan,header,slot)
        status=classify(e,paired)
        d=describe(path.name,n,e,None)
        marks=e.get("observations") or []
        if status=="完成":slot+=1
        x={"文件":path.name,"轮次":n,"单项":f.LABELS[e["factor"]],"位置":e["slot"],
           "组别":e["arm"],"设置":value(e["factor"],e["settings"]),"状态":status,
           "新游戏帧":marks[0] if marks else None,"说明末页帧":marks[1] if len(marks)>1 else None}
        for k in ["实机seed","行校正","计划F1","计划F2",*FIELDS[2:],"全轮读取","取名读取",
                  "抽查F1","抽查首字","抽查START","抽查F2","含持续帧推算","实收或推算",
                  "确认进度参照","实测TID","中止原因"]:
            x[k]=d[k]
        out.append(x)
    return out


def pair_result(left,right):
    if left["组别"]=="B":left,right=right,left
    if (left["组别"]!="A" or right["组别"]!="B" or left["文件"]!=right["文件"]
            or left["单项"]!=right["单项"] or (left["位置"],right["位置"]) not in ((1,2),(4,3))
            or left["状态"]!="完成" or right["状态"]!="完成"):
        raise ValueError("两轮不是同一批预先指定的对照。")
    absent=[k for k in FIELDS if left.get(k) is None or right.get(k) is None]
    changed=[k for k in FIELDS if k not in absent and left[k]!=right[k]]
    matched=not absent and not changed
    diff=(int(right["实测TID"])-int(left["实测TID"])+32768)%65536-32768
    return {"文件":left["文件"],"单项":left["单项"],"顺序":"AB" if left["位置"]==1 else "BA",
            "A轮次":left["轮次"],"B轮次":right["轮次"],"A设置":left["设置"],"B设置":right["设置"],
            "前置观测一致":int(matched),"同时变化":"、".join(changed),"未捕获":"、".join(absent),
            "A实测TID":left["实测TID"],"B实测TID":right["实测TID"],
            "原始差B减A":diff,"前置一致时差值":diff if matched else None}


def pairs(rows):
    good={r["位置"]:r for r in rows if r["状态"]=="完成"}
    return [pair_result(good[i],good[j]) for i,j in [(1,2),(3,4)] if i in good and j in good]


def write(path,rows):
    if not rows:raise ValueError("没有可导出的记录。")
    with path.open("w",encoding="utf-8-sig",newline="") as out:
        d=csv.DictWriter(out,fieldnames=list(rows[0]))
        d.writeheader()
        d.writerows(rows)


def export(folder,out):
    data,comparison=[],[]
    for path in sorted(folder.glob("factor-*.jsonl")):
        result=analyze(path)
        data.extend(result)
        comparison.extend(pairs(result))
    out.mkdir(exist_ok=True,parents=True)
    write(out/"TID-实机单项对照.csv",data)
    if comparison:write(out/"TID-实机配对.csv",comparison)
    return data,comparison


if __name__=="__main__":
    p=argparse.ArgumentParser(description="核对预先写入的实验计划，导出所有轮次与指定配对。")
    p.add_argument("--folder",type=Path,default=DATA)
    p.add_argument("--out",type=Path,required=True)
    args=p.parse_args()
    results,comp=export(args.folder,args.out)
    print("完整重开",len(results),"轮，含偏行和中止。")
    for r in comp:print(r)
