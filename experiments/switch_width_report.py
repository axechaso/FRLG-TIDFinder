"""Check width-control plans, observations and release bounds without opening USB."""
from __future__ import annotations
import argparse
from pathlib import Path
import json
from experiments import switch_width as widths, switch_phase
from experiments.switch_diagnostics import write_csv
from switch_usb import DATA,as_id
from finder import delta


def captured(row,label):
    relevant=[t for t in row.get("timeline",[]) if t.get("label")==label or t.get("edge")==label]
    if not relevant or relevant[0].get("label")!=label:return None
    first=relevant[0]
    start=first.get("observed")
    width=widths.bounds(start,1,relevant)
    return dict(press=start,inferred=first.get("inferred"),width=width)


def label_interval(edge):
    w=(edge or {}).get("width")
    if not w:return "未知"
    if w["exact"]:return str(w["min_frames"])
    if w["max_frames"] is None:return f"≥{w['min_frames']}"
    return f"{w['min_frames']}–{w['max_frames']}"


def audit(row,prior,number):
    if not 1<=number<=len(widths.ORDER):raise ValueError("超出本批对照长度。")
    expected=dict(widths.plan(widths.ORDER[number-1]),round=number)
    if "probe_count" in prior:expected["probe_count"]=2
    if "phase_policy" in prior:expected["phase_policy"]="last_two"
    if expected!=prior or any(row.get(k)!=v for k,v in expected.items()):
        raise ValueError("计划和执行条件不一致。")
    seq=row.get("timeline",[])
    result=row["status"]=="对照读数"
    if result:
        sig=widths.signature(seq)
        match=[s for s in seq if s.get("command")==expected["program"]]
        probes=[s for s in seq if s.get("phase_probe")]
        if len(probes)!=prior.get("probe_count",0):
            raise ValueError("补测观测数量与计划不一致。")
        if (not sig or sig[0]!=expected["beat"] or list(sig)!=row.get("signature")
                or row.get("seed")!=expected["seed_goal"] or row.get("identity_verified") is not True
                or row.get("planned_base")!=expected["base"] or row.get("planned_f1")!=expected["f1"]
                or row.get("planned_f2")!=expected["f2"] or len(match)!=1
                or match[0].get("scheduled")!=expected["base"]+expected["f1"]-1):
            raise ValueError("本轮身份、场景、按键或前置计数未通过核对。")
        for label in ("进取名","结束 A"):
            sample=captured(row,label)
            if sample is None or sample!=row["edges"].get(label):
                raise ValueError("无法从原快照复核按键时长。")
    return result


def reason(row):
    """Distinguish missing data from a real disagreement without changing the verdict."""
    if row.get("status")!="节拍不同":return ""
    raw=row.get("initial_signature")
    if raw and raw[0]!=row["beat"]:return "原始节拍不同"
    seq=row.get("timeline",[])
    probes=[p for p in seq if p.get("phase_probe")]
    if probes and any(not p.get("sound") or not p.get("consistent") for p in probes):
        return "追加声音快照缺失"
    if row.get("signature"):return "追加节拍不同" if probes else "原始节拍不同"
    values=[p["sound"] for p in seq if p.get("sound") and p["sound"].get("step")==118
            and (p.get("scheduled") is not None or p.get("phase_probe"))]
    if len(values)>=2:
        keys=("beat_origin","pcm_origin","c15_origin")
        if any(values[-2][k]!=values[-1][k] for k in keys):
            return "相邻计数不一致"
    return "声音快照不完整"


def read(path):
    path=Path(path)
    data=[json.loads(s) for s in path.read_bytes().splitlines()]
    plans=[json.loads(s) for s in path.with_suffix(".plans.ndjson").read_bytes().splitlines()]
    if len(data)>len(plans):raise ValueError("缺少独立计划。")
    for index,row in enumerate(data):
        valid=audit(row,plans[index],plans[index]["round"])
        sig=row.get("signature") or ()
        bounds=row.get("edges") or {}
        marks=row.get("observations") or [None]*6
        tid=as_id(row["tid"]) if valid else None
        seq=row.get("timeline",[])
        yield {"批次":path.stem,"轮次":row["round"],"计划毫秒":row["hold_ms"],"状态":row["status"],"跳过详情":reason(row),
               "seed":f"{row['seed']:04X}" if row.get("seed") is not None else "",
               "实机TID":f"{tid:05d}" if valid else "","相对11171":delta(tid,11171) if valid else "",
               "进取名按住帧数":label_interval(bounds.get("进取名")),
               "结束A按住帧数":label_interval(bounds.get("结束 A")),
               "进取名帧":marks[2],"结束A帧":marks[5],"首字帧":marks[3],"START帧":marks[4],
               "按键来源":{t["label"]:("未知" if t.get("observed") is None else "推算" if t.get("inferred") else "快照")
                       for t in seq if t.get("label")},
               "剧情次数":row.get("story_presses"),"取名读取":row.get("keyboard_reads"),
               "补测快照":row.get("probe_count",0),"原始计数":row.get("initial_signature"),"声音计数":sig,"取名相对帧":row.get("observed_spans"),
               "追加样本":[[t["vb"],(t.get("sound") or {}).get("beat_origin")] for t in seq if t.get("phase_probe")],
               "原始样本":[[t.get("label") or t.get("edge"),t["vb"],t["keys"],t["held"],t["repeat"],
                            int(t["consistent"]),t.get("event_confirmed")]
                           for t in seq if t.get("label") or t.get("edge")]}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("path",type=Path,nargs="?")
    p.add_argument("--csv",type=Path)
    args=p.parse_args()
    path=args.path or max(DATA.glob("width-control-*.jsonl"),default=None)
    if not path:raise ValueError("尚无独立的按住时长对照。")
    rows=list(read(path))
    for r in rows:print(r["轮次"],r["计划毫秒"],r["状态"],r["实机TID"],r["进取名按住帧数"],r["结束A按住帧数"])
    if args.csv:write_csv(args.csv,rows)


if __name__=="__main__":main()
