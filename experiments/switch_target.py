"""Search a target, execute a plan and verify the result on Switch USB."""
from __future__ import annotations

from collections import Counter
from dataclasses import asdict,replace
import argparse
import json
from pathlib import Path

from experiments import switch_cold as cold, switch_home, switch_phase, switch_soft as soft
from experiments import switch_name
from experiments.switch_search import (search, sample, records, Candidate, BOOT, BASE, SEED, INDEX,
                                       ADJUST, export, MIN_F2, MAX_F2, name_table)
from switch_usb import StopTest,as_id,get_usb,output_path,DATA
from finder import delta

# Neighbours observed in the English MONO / HELP / A title table. There
# is no need to distribute the Ten Lines data file to run this route.
NEAR={0x1A9D:-3,0x9B03:-2,0xE475:-1,SEED:0,0x7604:1,0x9532:2,0xDA3C:3}


def log(stream,row):
    stream.write(json.dumps(row,ensure_ascii=False,separators=(",",":"))+"\n")
    stream.flush()


def preflight(c,target,n,adjust,auto,strict,player="A",gender="male"):
    if (c.player,c.gender)!=(player,gender) or c.estimate!=target:
        raise ValueError("启动参数和目标训练家不一致。")
    return dict(mode="target_switch",version=1,round=n,auto=auto,target=target,
                estimate=f"{c.estimate:05d}",source=c.source,route=asdict(c),
                player=player,gender=gender,target_seed=SEED,index=INDEX,ms=BOOT.ms,adjust=adjust,planned_f1=c.f1,
                planned_f2=c.f2,watch=c.watch,strict=strict)


def score(e):
    if e.get("error"):return "中止"
    if e.get("already_at_target"):return "已是目标"
    if e.get("seed_hit") is False:return "偏行"
    if e.get("skipped_phase"):return "节拍不同"
    if e.get("timing_retry"):return "流程偏帧"
    if e.get("hit"):return "命中"
    if e.get("tid"):return "未命中"
    return "未完成"


def report_rows(folder=DATA):
    # A missing or modified plan is never evidence of a prospective hit.
    for path in sorted(folder.glob("target-*.jsonl")):
        planfile=path.with_suffix(".plans.ndjson")
        try:plans=[json.loads(s) for s in planfile.read_bytes().splitlines()]
        except (OSError,ValueError):plans=[]
        for i,line in enumerate(path.read_bytes().splitlines()):
            try:
                e=json.loads(line)
                if not isinstance(e,dict) or e.get("mode")!="target_switch":continue
                p=plans[i] if i<len(plans) else {}
                try:c=Candidate(**p["route"]) if "route" in p else None
                except (ValueError,TypeError,KeyError):c=None
                normalized=dict(p)
                if "route" in normalized and "player" not in normalized:
                    normalized["player"]="A"
                    normalized["route"]=dict(normalized["route"],player="A")
                observed=dict(e)
                if "route" in observed and "player" not in observed:
                    observed["player"]="A"
                    observed["route"]=dict(observed["route"],player="A")
                for event in (normalized,observed):
                    if "route" in event and "gender" not in event:
                        event["gender"]="male"
                        event["route"]=dict(event["route"],gender="male")
                expected=(json.loads(json.dumps(preflight(c,as_id(e["target"]),i+1,e["adjust"],
                                                          e["auto"],e["strict"],e.get("player","A"),e.get("gender","male"))))
                          if c and (c.player,c.gender,c.estimate)==(e.get("player","A"),e.get("gender","male"),as_id(e["target"])) else {})
                ok=bool(c and expected and normalized==expected
                        and all(observed.get(k)==v for k,v in normalized.items()))
                status=score(e)
                if status in ("命中","未命中") and (not ok or not sample(e)
                    or (as_id(e["tid"])==as_id(e["target"]))!=e.get("hit")
                    or (as_id(e["tid"])==as_id(e["estimate"]))!=e.get("prediction_hit")):status="未核对"
                yield dict(file=path.name,round=i+1,target=e["target"],source=e["source"],
                           player=e.get("player","A"),gender=e.get("gender","male"),
                           f1=e["planned_f1"],f2=e["planned_f2"],seed=e.get("seed"),status=status,
                           estimate=e["estimate"],tid=e.get("tid"),reads=e.get("reads"),
                           prior=ok,error=e.get("error"),beat=(e.get("signature") or [None])[0],
                           adjust=e.get("adjust"),watch=e.get("watch"),keyboard_reads=e.get("keyboard_reads"),
                           identity_verified=e.get("identity_verified",False),eligible=e.get("eligible",False),
                           story=e.get("story_presses"),strict=e.get("strict"),intro=(e.get("signature") or [])[3:],
                           samples=e.get("observations") or [],observed_spans=e.get("observed_spans") or [],
                           direct=e.get("actual_frames") or [],inferred=e.get("inferred"),
                           key_events=[[t.get("label"),t.get("vb"),t.get("keys"),t.get("held"),
                                        t.get("repeat"),t.get("inferred"),t.get("event_confirmed")]
                                       for t in e.get("timeline") or [] if t.get("label")])
            except (KeyError,ValueError,TypeError,AttributeError):continue


def run(target,*,player="A",gender="male",table=None,rom=None,attempts=1,auto=True,first=None,strict=False,
        low=MIN_F2,high=MAX_F2,report=print,notify=None,stop=None,connector=get_usb,book=None):
    target=as_id(target)
    player=switch_name.check(player)
    gender=switch_name.check_gender(gender)
    if type(attempts)!=int or not 1<=attempts<=200 or (not auto and attempts!=1):
        raise ValueError("自动重开上限为 1–200 次，手动启动一次只跑一轮。")
    if type(strict)!=bool or type(auto)!=bool or strict and not auto:
        raise ValueError("节拍筛选需要自动重开。")
    data=list(records().values() if book is None else book)
    failures=Counter()
    if table is None:table=name_table(player,rom,gender=gender,report=report,stop=stop)
    choices=search(target,data=data,low=low,high=high,limit=10000,table=table,player=player,gender=gender)
    if not choices:raise ValueError("所选 F2 范围没有候选，可扩大范围。")
    if first is not None:
        if first not in choices:raise ValueError("所选参数已过期，请重新搜索。")
        candidate=first
    else:candidate=choices[0]
    dest=output_path("target",".jsonl")
    report(str(dest))
    misses=[]
    adjust=candidate.adjust
    scored=0
    with connector() as link,dest.open("x",encoding="utf8") as out, \
            dest.with_suffix(".plans.ndjson").open("x",encoding="utf8") as plans:
        t=cold.Cold(link,report=report,stop=stop)
        t.recovery_seed=t.skipped_prompt_word=SEED
        for n in range(1,attempts+1):
            if stop and stop.is_set():raise StopTest("已停止。")
            t.timeline=[]
            e=preflight(candidate,target,n,adjust,auto,strict,player,gender)
            log(plans,e)
            base=link.read_calls
            label=candidate.label
            report(f"第 {n}/{attempts} 次    {player} · {switch_name.GENDERS[gender]}    目标 {target:05d}    {label} {e['estimate']}    "
                   f"F1 {candidate.f1}    F2 {candidate.f2}    校正 {adjust:+g}")
            def before(k,points):
                sig=switch_phase.before_name(points)
                e.update(signature=sig,story_presses=k)
                if strict and candidate.beat and (not sig or sig[0]!=candidate.beat):
                    e["skipped_phase"]=True
                    t.skipped_prompt_word=SEED
                    raise cold.SkipPhase
            t.on_prompt=before
            try:
                if auto:
                    t.identify_cold()
                    f,_=t.sample_at()
                    if f.ptr==soft.KEYBOARD and f.s.stage=="名字确认":
                        try:current=t.confirm_result(soft.KEYBOARD,expected_name=player,expected_gender=gender)
                        except StopTest as exc:
                            if not any(msg in str(exc) for msg in ("当前主角名与计划不符","当前主角性别与计划不符")):raise
                            current=t.confirm_result(soft.KEYBOARD,expected_name=None)
                            report(f"旧确认框主角名已核对，当前 TID {current:05d}。将按计划输入 {player}。")
                        else:
                            if current==target:
                                e.update(already_at_target=True,current_tid=f"{target:05d}")
                                report(f"当前已是 {target:05d}，保留确认框。")
                                return True
                    switch_home.relaunch(t)
                t.identify_cold()
                seed=t.title_press(BOOT,adjust)
                e.update(seed=seed,seed_hit=seed==SEED)
                if seed!=SEED:
                    offset=NEAR.get(seed)
                    e["row_error"]=offset
                    misses.append(offset)
                    if offset in (-1,1) and misses[-2:]==[offset,offset]:
                        adjust=max(2.5,min(4.5,adjust-.5*offset))
                        misses.clear()
                    report(f"偏行，不执行取名。保留此方案，标题校正 {adjust:+g}。")
                else:
                    misses.clear()
                    actor={} if (player,gender)==("A","male") else dict(player=player,gender=gender)
                    result=t.to_name(BOOT,seed,f1=candidate.f1,f2=candidate.f2,
                                     watch=candidate.watch,**actor)
                    if (result.get("player","A"),result.get("gender","male"))!=(player,gender):
                        raise StopTest("主角名或性别与执行计划不一致。")
                    e.update(result)
                    actual=as_id(e["tid"])
                    e.update(hit=actual==target,prediction_hit=actual==candidate.estimate,
                             difference=delta(actual,target))
                    e["eligible"]=sample(e) is not None
                    if not e["eligible"]:report("已核对确认框。抽查记录不完整，本轮不用于校准。")
                    scored+=1
                    report(f"目标 {target:05d}    实机 {actual:05d}    "+("精确命中" if e["hit"] else f"偏差 {e['difference']:+d}"))
            except cold.SkipPhase:
                report("取名前音乐计数不符，本次不计入 TID 验证。")
            except cold.RouteTiming as exc:
                if not auto:raise
                e.update(timing_retry=str(exc))
                report(f"流程偏帧，下一轮重新核对场景。{exc}")
            except (Exception,KeyboardInterrupt) as exc:
                e.update(error=str(exc) or "已取消")
                raise
            finally:
                t.finish_script()
                e.update(reads=link.read_calls-base,timeline=t.timeline)
                log(out,e)
                if notify:notify(e)
            if e.get("hit"):
                report("已命中，停在名字确认框。")
                return True
            if n<attempts:
                if e.get("tid"):
                    point=sample(e)
                    if point:data.append(point)
                    failures[candidate.key]+=1
                    # Replaying a verified route has priority over switching to
                    # the weaker reference, even if the previous attempt missed.
                    if candidate.source!="console":
                        upcoming=search(target,data=data,low=low,high=high,avoid=failures,
                                        player=player,gender=gender,table=table)
                        if upcoming:
                            candidate=upcoming[0]
                            adjust=candidate.adjust
                t.pause(1.5)
    report(f"已到重开上限。完成取名 {scored} 次，未命中 {target:05d}。")
    return False


def main():
    p=argparse.ArgumentParser(description="英文火红实机目标搜索，默认仅生成离线方案。")
    p.add_argument("tid",type=as_id)
    p.add_argument("--player",type=switch_name.check,default="A",help="英文火红主角名，1–7 个字母或数字。")
    p.add_argument("--gender",type=switch_name.gender_arg,default="male",help="男 / 女，也接受 male / female。")
    p.add_argument("--precise",action="store_true",help="使用完整男主名字计时表，缺少时本地建表。")
    p.add_argument("--rom",type=Path,help="首次为新名字建表时使用的英文火红 1.1 ROM。")
    p.add_argument("--attempts",type=int,default=1)
    p.add_argument("--f2",type=int,nargs=2,default=(MIN_F2,MAX_F2),metavar=("MIN","MAX"))
    p.add_argument("--limit",type=int,default=20)
    p.add_argument("--pick",type=int,default=1)
    p.add_argument("--run",action="store_true",help="通过 USB 执行。自动重开将放弃当前未保存进度。")
    p.add_argument("--manual",action="store_true",help="自行启动游戏，保留片头。")
    p.add_argument("--strict",action="store_true",help="有参考节拍时要求取名前匹配。")
    p.add_argument("--csv",type=Path)
    args=p.parse_args()
    try:
        low,high=args.f2
        table=name_table(args.player,args.rom,gender=args.gender,precise=args.precise,report=print)
        first,plus,taps=switch_name.controls(args.player)
        print(f"{args.player} · {switch_name.GENDERS[args.gender]}    seed {SEED:04X}    首字 {first}    START {plus}    SELECT {len(taps)} 次 {taps}")
        rows=search(args.tid,low=low,high=high,limit=args.limit,player=args.player,gender=args.gender,table=table)
        from experiments.switch_verify import Ledger
        ledger=Ledger.load()
        for i,c in enumerate(rows,1):
            v=ledger.status(c)
            print(f"{i:3}  {c.estimate:05d}  {c.label}  F1 {c.f1}  F2 {c.f2}  {c.adjust:+g}  "
                  f"{v.label}  读到 {v.same}/{v.observations}  指定命中 {v.exact}/{v.planned}")
        if args.csv:export(args.csv,rows,ledger)
        if not rows or not 1<=args.pick<=len(rows):raise ValueError("请调整时点范围或方案序号。")
        if not args.run:return 0
        return 0 if run(args.tid,player=args.player,gender=args.gender,table=table,first=rows[args.pick-1],auto=not args.manual,attempts=args.attempts,
                        strict=args.strict,low=low,high=high) else 1
    except (ValueError,OSError,StopTest,ImportError,RuntimeError) as exc:p.exit(2,str(exc)+"\n")


if __name__=="__main__":raise SystemExit(main())

