"""Re-evaluate soft-reset traces and export a compact table without host paths."""
import argparse
import csv
import json
from pathlib import Path
from experiments.switch_soft import on_target, count_deviations

def summarize(paths, output):
    with output.open("x",encoding="utf-8-sig",newline="") as f:
        w=csv.writer(f)
        w.writerow(["批次","轮次","说明末页","进入取名","确认名字","F1","F2","首字","START",
                    "SELECT 次数","SELECT 帧","TID","关键帧","其余检查点偏差数","状态"])
        for batch,path in enumerate(paths,1):
            with path.open(encoding="utf8") as trace:
                for n,line in enumerate(trace,1):
                    r=json.loads(line)
                    if "error" in r:
                        w.writerow([batch,n]+[""]*12+[r["error"]])
                        continue
                    assert r["mode"]=="soft_reset"
                    a,b,c=r["base"],r["entry"],r["confirm"]
                    if b-a!=r["f1"] or c-b!=r["f2"]: raise ValueError("F1 或 F2 与记录时间不符。")
                    sel=r["select"]
                    if "requested_f1" in r:
                        ok=(a,b-a,c-b,r["letter"],r["start"],sel)==(
                            r.get("requested_base",a),r["requested_f1"],r["requested_f2"],
                            r.get("requested_letter",90),r.get("requested_start",130),r["requested_select"])
                    else:
                        ok=on_target(r["case"],b-a,c-b,r["letter"],r["start"],sel)
                    diff=count_deviations(r["trace"])
                    w.writerow([batch,n,a,b,c,b-a,c-b,r["letter"],r["start"],len(sel),
                                " ".join(map(str,sel)),r["tid"],"匹配" if ok else "偏帧",diff,"完成"])

if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("files",nargs="+",type=Path)
    parser.add_argument("--out",required=True,type=Path)
    args=parser.parse_args()
    summarize(args.files,args.out)
