"""Audited English FireRed cold launches. Separate a readout from a requested hit."""
from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path
import csv
import json

from experiments import switch_search as model, switch_target as target, switch_name
from finder import ROOT, read_json, write_json, delta
from switch_usb import DATA, as_id

PROFILE=ROOT/"profiles"/"nx-tests.json"


def key(point):
    return point.player,point.gender,point.f1,point.f2,point.adjust,point.watch


def valid_trial(row):
    return (row.get("prior") is True and row.get("identity_verified") is True
            and row.get("status") in ("命中","未命中") and row.get("seed")==model.SEED
            and row.get("tid") is not None and row.get("eligible") is True)


def snapshot(folder=DATA):
    """Keep only diagnostic numbers and button settings, never console identifiers."""
    for row in target.report_rows(folder):
        if row.get("identity_verified") is not True and row["status"] in ("命中","未命中"):
            row["status"]="资料未核对"
        row.pop("error",None)
        yield row


def save(folder=DATA,dest=PROFILE):
    rows=list(snapshot(folder))
    write_json(dest,rows)
    return len(rows)


def trials(folder=DATA,profile=PROFILE):
    # Local verdicts override bundled ones, including a missing plan or profile mismatch.
    result={}
    for row in read_json(profile,[]) if profile else ():
        if isinstance(row,dict) and "file" in row and "round" in row:
            result[row["file"],row["round"]]=row
    if folder:
        for row in snapshot(folder):
            result[row["file"],row["round"]]=row
    return [result[k] for k in sorted(result)]


@dataclass(frozen=True)
class Evidence:
    observations:int
    same:int
    planned:int
    exact:int

    @property
    def confirmed(self):
        return self.same>=2 and self.exact>0

    @property
    def label(self):
        if self.confirmed:return "实机复现"
        if self.exact:return "目标命中"
        if self.same:return "实机读到"
        if self.observations:return "实机未中"
        return "尚未实测"


class Ledger:
    def __init__(self,points,rows):
        self.counts=defaultdict(Counter)
        self.plans=defaultdict(Counter)
        self.exact=defaultdict(Counter)
        self.audited=[]
        for point in points.values():
            self.counts[key(point)][point.observed]+=1
        ids=set()
        for row in rows:
            if not valid_trial(row):continue
            ident=row["file"],row["round"]
            p=points.get(ident)
            if p is None or ident in ids:continue
            try:
                goal=as_id(row["target"])
                if (p.observed!=as_id(row["tid"]) or as_id(row["estimate"])!=goal
                        or (p.observed==goal)!=(row["status"]=="命中")
                        or key(p)!=(row["player"],row["gender"],row["f1"],row["f2"],row["adjust"],row["watch"])):
                    continue
            except (KeyError,TypeError,ValueError):continue
            ids.add(ident)
            self.audited.append(row)
            self.plans[key(p)][goal]+=1
            if goal==p.observed:self.exact[key(p)][goal]+=1

    @classmethod
    def load(cls):
        return cls(model.records(),trials())

    def status(self,c):
        group=key(c)
        counts=self.counts.get(group,{})
        t=c.estimate
        return Evidence(sum(counts.values()),counts.get(t,0),
                        self.plans.get(group,{}).get(t,0),self.exact.get(group,{}).get(t,0))

    def verified(self):
        for (player,gender,x,d,adjust,watch),counts in self.exact.items():
            for tid in counts:
                c=model.Candidate(x,d,tid,"console",adjust=adjust,watch=watch,player=player,gender=gender)
                yield c,self.status(c)


def export(path,rows):
    with Path(path).open("w",encoding="utf-8-sig",newline="") as f:
        out=csv.writer(f)
        out.writerow(["文件","轮次","目标TID","主角名","性别","预测来源","F1","F2","初始seed","标题校正","取名前节拍",
                      "取名USB读取","确认框TID","环形偏差","身份核对","计划核对","状态","剧情操作次数","总读取次数","取名抽查","筛选节拍","校准有效","片头计数",
                      "按键帧来源","新游戏/说明末页/入场/首字/START/结束帧","观察F1/首字/START/F2","按键快照"])
        for r in rows:
            diff=delta(as_id(r["tid"]),r["target"]) if valid_trial(r) else ""
            seed=r.get("seed")
            method=("直接核对" if r.get("direct") else "含持续计数推算" if r.get("inferred") else
                    "仅部分核对" if r.get("samples") else "无按键采样")
            out.writerow([r["file"],r["round"],f'{r["target"]:05d}',r["player"],switch_name.GENDERS[r["gender"]],
                          model.LABELS[r["source"]],r["f1"],r["f2"],f"{seed:04X}" if seed is not None else "",
                          r.get("adjust"),r.get("beat"),r.get("keyboard_reads"),r.get("tid"),diff,
                          int(r.get("identity_verified") is True),int(r["prior"]),r["status"],r.get("story"),r.get("reads"),r.get("watch"),
                          r.get("strict"),int(valid_trial(r))," ".join(map(str,r.get("intro") or ())),
                          method," ".join("—" if n is None else str(n) for n in r.get("samples",())),
                          " ".join("—" if n is None else str(n) for n in r.get("observed_spans",())),
                          json.dumps(r["key_events"],ensure_ascii=False) if r.get("key_events") else ""])
