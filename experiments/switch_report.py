"""Build a portable hardware table and a trial-by-trial CSV from USB logs."""
from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path

from experiments.switch_instrument import count_phase
from experiments.switch_soft import CASES
from switch_finder import HardwareBook, TITLE, decode, diff
from switch_usb import DATA


def sources(root):
    return sorted((p for p in Path(root).glob("*.jsonl") if p.name.split("-")[0] in
                   ("learn","soft","find","empty","fresh","compare4","frame0","load")),key=lambda p:p.name.partition("-")[2])


def events(paths):
    for path in paths:
        conditional={}
        aux=path.with_suffix(".seedplan.ndjson")
        if aux.exists():
            for line in aux.read_text(encoding="utf8").splitlines():
                plan=json.loads(line)
                conditional[plan["round"]]=plan
        with path.open(encoding="utf-8") as stream:
            for n,line in enumerate(stream,1):
                try:
                    e=json.loads(line)
                    if not isinstance(e,dict):raise ValueError("格式错误")
                    if e.get("skipped_seed"):
                        yield path.name,n,None,None,e
                        continue
                    if "error" in e:
                        yield path.name,n,None,None,e
                        continue
                    mode=e["mode"]
                    r,value=decode(e,expected_mode=mode)
                    tested=conditional.get(n)
                    if (tested and "seed_estimate" not in e and e.get("case")==tested["case"] and
                            e.get("seed_menu") and (r.base,r.f1,r.f2,list(r.taps),r.letter,r.plus)==(
                            tested["base"],tested["f1"],tested["f2"],tested["select"],90,130)):
                        e["seed_estimate"]=tested["seed_tid"].get(f"{e['seed_menu'][1]:04X}")
                except (ValueError,KeyError,TypeError,IndexError,OverflowError) as exc:
                    yield path.name,n,None,None,dict(error=f"数据不完整 {exc}")
                    continue
                yield path.name,n,r,value,e


def write_profile(data,path):
    rows=[]
    seeds=[]
    empty={"rows":[],"seeds":[]}
    for name,n,r,value,e in data:
        regular=name.startswith("load-") and e.get("case")=="load" and e.get("quiet") is False
        if r and e["mode"]=="empty_soft" and (name.startswith("empty-") or regular) and not e.get("confirm_hold_ms"):
            empty["rows"].append([name,n,r.base,r.f1,r.f2,list(r.taps),r.letter,r.plus,value,r.title_offset,r.menu_at])
            empty["seeds"].append(e["seed_menu"][1] if e.get("seed_menu") else e.get("initial_seed"))
            continue
        if (not r or e["mode"]!="soft_reset" or e.get("menu","ordinary")!="ordinary"
                or e.get("confirm_hold_ms",0)!=0 or not (regular or name.startswith(("learn-","soft-","find-")))):
            continue
        rows.append([name,n,r.base,r.f1,r.f2,list(r.taps),r.letter,r.plus,value,r.title_offset,r.menu_at])
        seeds.append(e["seed_menu"][1] if e.get("seed_menu") else e.get("initial_seed"))
    if not rows and not empty["rows"]:raise ValueError("没有可用的软复位记录。")
    temp=path.with_suffix(".part")
    temp.write_text(json.dumps(dict(title=TITLE,route=1,rows=rows,seeds=seeds,empty=empty),indent=1)+"\n",encoding="utf8")
    book=HardwareBook.load(profile=temp,root=None)
    if book.size!=len(rows) or HardwareBook.load(profile=temp,root=None,menu="empty").size!=len(empty["rows"]):
        raise ValueError("实测表重复。")
    temp.replace(path)
    return book


def as_tid(v):
    return "" if v is None else f"{int(v):05d}"


def write_report(data,dest):
    columns=("文件","轮次","状态","菜单","启动","实验","标题偏移","主菜单初始seed","进取名前seed",
             "进取名前随机数状态","计划起点","实际起点","计划F1","实际F1","计划F2","实际F2","首字","START",
             "SELECT帧","取名相位","结束按法","按住最短帧","按住最长帧","是否对齐","目标","事前估值",
             "实机TID","同帧预测误差","已采过同一时点","等待方法","进入取名","结束取名",
             "计划F0","新游戏实收帧","方向键发送帧",
             "进取名前音频帧","进取名前BGM计数","进取名前节拍余数","进取名前DMA计数",
             "结束前音频帧","结束前BGM计数","结束前节拍余数","结束前DMA计数",
             "读取模式","键盘等待读取次数","键盘等待毫秒","取名前至确认读取次数","同seed事前估值","同seed误差","中止原因")
    with dest.open("w",encoding="utf-8-sig",newline="") as f:
        w=csv.writer(f)
        w.writerow(columns)
        for name,n,r,value,e in data:
            if e.get("skipped_seed"):
                skip=[name,n,"跳过 seed","无旧档" if e["menu"]=="empty" else "有旧档","软复位","筛选","",f"{e['initial_seed']:04X}"]
                w.writerow(skip+[""]*(len(columns)-len(skip)))
                continue
            if r is None:
                w.writerow([name,n,"中止"]+[""]*(len(columns)-4)+[e.get("error","")])
                continue
            keys=e.get("holds") or []
            last=keys[-1] if keys and keys[-1][0]=="结束 A" else None
            lo=last[3]+1 if last and last[3]>=0 else ""
            hi=last[4] if last and last[4] is not None else ""
            if hi!="" and lo!="" and hi<lo:lo=hi
            phase=count_phase(e.get("counters",[]),e.get("late",[]))
            menu_seed=e.get("seed_menu")
            before=e.get("seed_before")
            a,b=e.get("requested_f1",2673),e.get("requested_f2",587)
            taps=e.get("requested_select",CASES.get(e.get("case"),()))
            same=(r.base==e.get("requested_base",r.base) and (r.f1,r.f2,r.letter,r.plus,r.taps)==(
                 a,b,e.get("requested_letter",90),e.get("requested_start",130),tuple(taps)))
            estimated=e.get("estimate")
            error=diff(value,int(estimated)) if same and estimated is not None else ""
            button="长按210ms" if e.get("confirm_hold_ms") else "普通"
            line=[name,n,"完整","无旧档" if e.get("menu")=="empty" else
                  ("第四用户旧档" if name.startswith("compare4-") else "有旧档"),
                  "重开游戏" if e["mode"]=="fresh_launch" else "软复位",
                  e.get("case",""),e.get("title_offset",""),
                  f"{menu_seed[1]:04X}" if menu_seed else "",f"{before[1]:04X}" if before else "",
                  f"{before[2]:08X}" if before and before[2] is not None else "",e.get("requested_base",""),r.base,a,r.f1,b,r.f2,
                  r.letter,r.plus,r.steps,phase,button,lo,hi,"是" if same else "否",
                  as_tid(e.get("target")),as_tid(estimated),as_tid(value),error,
                  e.get("point_previously_seen",""),e.get("short_wait","event"),e["entry"],e["confirm"],
                  e.get("planned_f0",600) if e.get("menu")!="empty" else "",
                  next((t[3] for t in e["trace"] if t[0]=="新游戏"),""),
                  r.menu_at if e.get("menu")!="empty" else "",
                  *((e.get(k) or {}).get(field,"") for k in ("audio_entry","audio_finish")
                    for field in ("frame","clock","counter","dma")),
                  ("低频" if e.get("quiet") else "常规") if e.get("case")=="load" else "",
                  e.get("idle_reads",""),e.get("idle_ms",""),e.get("name_reads",""),as_tid(e.get("seed_estimate")),
                  diff(value,int(e["seed_estimate"])) if same and e.get("seed_estimate") is not None else "",""]
            w.writerow(line)


def sequence_report(root,dest):
    with dest.open("w",encoding="utf-8-sig",newline="") as out:
        w=csv.writer(out)
        w.writerow(["文件","轮次","模式","菜单","起点","初始seed","首字毫秒","START毫秒","结束毫秒","按住毫秒",
                    "段内读取","实收F1","实收首字","实收START","实收F2","实测TID","同seed参考","中止原因"])
        for p in sorted(Path(root).glob("sequence-*.jsonl")):
            sidecar=p.with_suffix(".seedplan.ndjson")
            extra={}
            if sidecar.exists():
                for line in sidecar.read_text(encoding="utf8").splitlines():
                    item=json.loads(line)
                    extra[item["round"]]=item["seed_tid"]
            for n,line in enumerate(p.read_text(encoding="utf8").splitlines(),1):
                item=json.loads(line)
                if "error" in item:
                    w.writerow([p.name,n,"中止"]+[""]*14+[item["error"]])
                    continue
                seed=f"{item['initial_seed']:04X}"
                actual=item.get("actual") if not item["quiet"] else None
                prior=item.get("seed_estimate") or extra.get(n,{}).get(seed)
                w.writerow([p.name,n,"静默" if item["quiet"] else "观测",item["menu"],item["base"],seed,
                            *item["at_ms"],item["hold_ms"],item["reads"],*(actual or [""]*4),
                            as_tid(item["tid"]),as_tid(prior),""])


def main():
    p=argparse.ArgumentParser(description="汇总实机记录，不连接主机。")
    p.add_argument("--root",type=Path,default=DATA)
    p.add_argument("--csv",type=Path,required=True)
    p.add_argument("--profile",type=Path)
    p.add_argument("--sequences",type=Path)
    args=p.parse_args()
    records=list(events(sources(args.root)))
    write_report(records,args.csv)
    if args.sequences:sequence_report(args.root,args.sequences)
    print("总轮次",len(records),"有效读数",sum(r is not None for _,_,r,_,_ in records))
    if args.profile:
        book=write_profile(records,args.profile)
        print("普通存档软复位",book.size,"个不同 TID",book.unique,"计时表点数",len(book.timing.cells))
        book=HardwareBook.load(profile=args.profile,root=None,menu="empty")
        print("无旧档软复位",book.size,"个不同 TID",book.unique,"计时表点数",len(book.timing.cells))


if __name__=="__main__":main()
