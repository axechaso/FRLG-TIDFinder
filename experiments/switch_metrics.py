"""Review blind trials using the pre-input plan and independent result log."""
import argparse
from collections import Counter
import csv
import json
from pathlib import Path
from switch_usb import DATA
from experiments.switch_cold import game_steps, observed_spans
from experiments.switch_phase import before_name


def rows(folder=DATA):
    for p in sorted(folder.glob("coldtid-*.jsonl")):
        plans=p.with_suffix(".plans.ndjson")
        forecasts={}
        if plans.is_file():
            for line in plans.read_bytes().splitlines():
                if not line.strip():continue
                v=json.loads(line)
                forecasts[v["round"]]=v
        for n,line in enumerate(p.read_bytes().splitlines(),1):
            if not line.strip():continue
            e=json.loads(line)
            k=e.get("round",n)
            plan=forecasts.get(k)
            if e.get("mode")!="cold_switch":continue
            yield p.name,k,e,plan


def describe(name,n,e,plan):
    target=e["target_seed"]
    actual=e.get("seed")
    tid=e.get("tid")
    same=actual==target
    paired=bool(plan and "tid" not in plan and
                all(plan.get(k)==e.get(k) for k in ["round","index","target_seed","adjust","planned_f1",
                                                     "planned_f2","watch","estimate","method","prior_counts"]))
    status=("已有目标" if e.get("already_at_target") else "中止" if e.get("error") else
            "偏行" if not same else "条件跳过" if e.get("skipped_phase") else "只测 seed" if not tid else "取名完成")
    guess=plan.get("estimate") if paired else None
    method=("交叉" if paired and plan.get("method")=="cross" else
            "历史" if paired and plan.get("prior_counts") else "")
    scored=bool(guess and method and status=="取名完成")
    times=e.get("timeline",[])
    entry=next((p for p in reversed(times) if p.get("scheduled")==e.get("planned_base",-10000)+e.get("planned_f1",0)-1),{})
    active=entry.get("sound") or {}
    rng=entry.get("rng",active.get("rng"))
    steps=game_steps(actual,rng) if rng is not None and same else None
    ref=2*entry["vb"]-steps if steps is not None else None
    spans=observed_spans(e.get("observations")) or [None]*4
    sig=before_name(times) or (None,)*6
    return {
        "文件":name,"轮次":n,"状态":status,"目标seed":f"{target:04X}","实机seed":f"{actual:04X}" if actual is not None else "",
        "表行":e["index"],"行校正":e["adjust"],"固定校正":int(bool(e.get("locked"))),"计划F1":e.get("planned_f1"),
        "计划F2":e.get("planned_f2"),"剧情A次数":e.get("story_presses"),"按键抽查":int(bool(e.get("watch"))),
        "有独立计划":int(paired),"预测方式":method,"预测TID":guess,"实测TID":tid,
        "命中":int(guess==tid) if scored else None,
        "有符号误差":((int(tid)-int(guess)+32768)%65536-32768) if scored else None,
        "取名读取":e.get("keyboard_reads"),"全轮读取":e.get("reads"),"取名前采样":entry.get("vb"),
        "说明前段基准":sig[3],"说明后段基准":sig[4],"剧情开始基准":sig[5],
        "音乐序号":active.get("song"),"节拍基准":active.get("beat_origin"),"节拍步长":active.get("step"),
        "音乐计数":active.get("clock"),"节拍余数":active.get("counter"),"DMA基准":active.get("pcm_origin"),
        "驱动基准":active.get("c15_origin"),"声音前扫描线":active.get("before"),"声音后扫描线":active.get("after"),
        "进取名前进度参照":ref,"确认进度参照":" ".join(map(str,e.get("result_offsets",[]))),
        "末段发键延迟ms":entry.get("late_ms"),"实收或推算":" ".join(str(p["label"])+"="+str(p["observed"])+("*" if p["inferred"] else "")
                   for p in times if p.get("observed") is not None),
        "抽查F1":spans[0],"抽查首字":spans[1],"抽查START":spans[2],"抽查F2":spans[3],
        "含持续帧推算":e.get("inferred"),"中止原因":e.get("error")
    }


def export(path,folder=DATA):
    observations=[]
    for name,n,e,plan in rows(folder):
        d=describe(name,n,e,plan)
        data=(folder/name).with_suffix(".phase.ndjson")
        prior=None
        if data.is_file():
            for line in data.read_bytes().splitlines():
                saved=json.loads(line)
                if (saved.get("round")==n and saved.get("pre_entry",10**6)<e.get("planned_base",0)+e.get("planned_f1",0)
                    and all(saved.get(k)==e.get(k) for k in ("signature","story_presses","phase_estimate","phase_counts"))
                    and "tid" not in saved):
                    prior=saved.get("phase_estimate")
        d["条件预测"]=prior
        d["条件核对场景数"]={3:1,6:4}.get(len(e.get("signature") or []))
        d["条件预测命中"]=int(prior==e["tid"]) if prior and d["状态"]=="取名完成" else None
        observations.append(d)
    if not observations:raise ValueError("缺少冷启动记录")
    with path.open("w",encoding="utf-8-sig",newline="") as stream:
        out=csv.DictWriter(stream,fieldnames=list(observations[0]))
        out.writeheader()
        out.writerows(observations)
    return observations


def main():
    p=argparse.ArgumentParser()
    p.add_argument("--folder",default=DATA,type=Path)
    p.add_argument("--csv",type=Path,required=True)
    args=p.parse_args()
    obs=export(args.csv,args.folder)
    print("总轮次",len(obs),dict(Counter(r["状态"] for r in obs)))
    for method in ["历史","交叉"]:
        score=[r["命中"] for r in obs if r["预测方式"]==method and r["命中"] is not None]
        print(method,"评分轮次",len(score),"精确命中",sum(score))
    score=[r["条件预测命中"] for r in obs if r["条件预测命中"] is not None]
    print("条件预测","评分轮次",len(score),"精确命中",sum(score))


if __name__=="__main__":main()
