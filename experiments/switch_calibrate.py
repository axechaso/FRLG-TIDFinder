"""Collect independent English FireRed hardware measurements and blind trials."""
from __future__ import annotations

from dataclasses import dataclass
import argparse
import json
import time

from experiments import switch_soft as soft
from experiments.switch_instrument import Instrument
from switch_usb import StopTest, get_usb, output_path, as_id, DATA
from switch_finder import HardwareBook, Route, decode, diff


@dataclass(frozen=True)
class SamplePlan:
    route: Route
    long: bool = False
    offset: int = 0
    kind: str = "axes"
    f0: int = 600
    quiet: bool = False

    def describe(self):
        r=self.route
        return (f"{self.kind}  F1 {r.f1}  F2 {r.f2}  SELECT {r.steps}  "
                f"结束键 {'长按' if self.long else '普通'}  标题偏移 {self.offset}"
                + (f"  新游戏 A 发送帧 {self.f0}" if self.kind=="frame0" else "")
                + (("  低频" if self.quiet else "  常规") if self.kind=="load" else ""))


def row(x,y,taps=()):
    return Route(1081,x,y-x,tuple(taps))


def contrast(mode,rounds):
    for i in range(rounds):
        r=Route(1081,2673,587)
        if mode=="hold":
            yield SamplePlan(r,long=i%8 in (1,2,4,7),kind=mode)
        elif mode=="load":
            yield SamplePlan(r,quiet=i%8 in (1,2,4,7),kind=mode)
        elif mode=="seed":
            shift=(0,4,4,0,8,0,0,8)[i%8]
            yield SamplePlan(Route(1081,2673,587,title_offset=shift,menu_at=564),offset=shift,kind=mode)
        elif mode=="frame0":
            at=(600,598,602,600,596,604)[i%6]
            yield SamplePlan(Route(1081,2673,587,menu_at=564),kind=mode,f0=at)
        else:raise ValueError("对照模式无效。")


def steps():
    # Nearest neighboring rows first. Offset the two axes independently
    # to avoid sampling only the same few keyboard delays.
    for i in range(1,201):
        for sign in (1,-1):
            yield sign*i


def next_axis(book,used):
    table=book.timing
    x0,y0=2673,3261
    if table.delay is None:
        pivot=587 if book.menu=="ordinary" else 590
        for taps in ((),(180,)):
            r=Route(1081,x0,pivot,taps)
            if not book.records.get(r):return SamplePlan(r,kind="phase")
        raise StopTest("相位对照不足，请复核起点与 SELECT 读数。")
    options=[]
    if (x0,y0) not in table.cells:
        options.append(row(x0,y0))
    for k in steps():
        for x,y in ((x0,y0+k),(x0+k,y0)):
            if (x,y) in table.cells:continue
            options.append(row(x,y))
            if len(options)>=16:break
        if len(options)>=16:break
    if not options:raise StopTest("标定范围已完成。")
    return SamplePlan(min(options,key=lambda r:used.count(r)))


def blind_plan(book,used):
    options=[]
    for x,b,taps,p in book.timing.grid(((),(180,))):
        r=Route(1081,x,b,taps)
        if r in used or (x,x+b) in book.timing.cells or p.transfer:continue
        options.append((p.scatter,-p.paths,len(taps),abs(x-2673)+abs(r.end-3261),r))
    if not options:raise StopTest("没有未测的交叉点。先采集计时表。")
    return SamplePlan(min(options)[-1],kind="blind")


def recommend(book,used,mode,n):
    if mode=="frame0" and book.menu!="ordinary":
        raise ValueError("无旧档没有新游戏菜单，不能做这组对照。")
    if mode in ("seed","hold","frame0","load"):
        choice=list(contrast(mode,n+1))[-1]
        if mode=="seed" and book.menu=="empty" and not choice.offset:
            return SamplePlan(Route(1081,2673,587),kind=mode)
        return choice
    if mode=="blind":return blind_plan(book,used)
    if mode=="axes" and n%6==5:
        try:return blind_plan(book,used)
        except StopTest:pass
    return next_axis(book,used)


def collect(mode,rounds,*,menu="ordinary",fixed=None,connector=get_usb,runner=Instrument,
            report=print,notify=None,stop=None,deadline=None,target=None,stop_file=None):
    if target is not None:target=as_id(target)
    if type(rounds)!=int or not 1<=rounds<=500:raise ValueError("轮数应为 1 到 500。")
    if menu not in ("ordinary","empty"):raise ValueError("存档类型不符。")
    if mode not in ("axes","blind","seed","hold","fixed","frame0","load"):raise ValueError("模式不符。")
    if mode=="frame0" and menu!="ordinary":raise ValueError("无旧档没有新游戏菜单。")
    if fixed is not None and mode!="fixed":raise ValueError("对照模式不接受固定路线。")
    if mode=="fixed" and not isinstance(fixed,Route):raise ValueError("请指定固定路线。")
    book=HardwareBook.load(menu=menu)
    used=[]
    path=output_path(mode if mode in ("frame0","load") else "learn" if menu=="ordinary" else "empty",".jsonl")
    report(str(path))
    with connector() as link,path.open("x",encoding="utf8") as log, path.with_suffix(
            ".plans.ndjson").open("x",encoding="utf8") as plans:
        session=runner(link,report=report,notify=notify,stop=stop)
        state=session.calibrate(automatic=True)
        if (session.title!=soft.EN_FR or session.plugin not in ("2.42","FRLG-USB 1.0")
                or session.clock!=session.game.vb):
            raise StopTest("当前主机不符合英文火红 USB 路线。")
        if mode=="hold" and session.plugin!="2.42":
            raise StopTest("长按对照需要 USB 插件 2.42。")
        if mode=="load" and session.plugin!="2.42":
            raise StopTest("读取频率对照需要 USB 插件 2.42。")
        if state.stage=="名字确认" and session.confirm_result(soft.KEYBOARD)!=state.word:
            raise StopTest("原确认框发生了变化。")
        if state.stage=="名字确认" and target==state.word:
            report(f"已经命中 {target:05d}，保留确认框。")
            return True
        session.expected_menu=menu
        for n in range(rounds):
            if stop_file is not None and stop_file.is_file():
                report("已在本轮软复位前暂停。移走暂停标记后可重新启动。")
                break
            if deadline is not None and time.time()>=deadline:break
            choice=SamplePlan(fixed,kind="fixed") if fixed else recommend(book,used,mode,n)
            r=choice.route
            pre=book.forward(r) if not choice.long else None
            known=(r.f1,r.end) in book.timing.cells
            pre_id=pre.value if pre else None
            plan=dict(round=n+1,kind=choice.kind,requested_base=r.base,requested_f1=r.f1,
                      requested_f2=r.f2,requested_select=list(r.taps),requested_long=choice.long,
                      requested_offset=choice.offset,estimate=pre_id,point_previously_seen=known,
                      train_size=book.size,menu=menu)
            seed_plan=book.seed_plan(r) if mode not in ("frame0","hold") else {}
            if seed_plan:plan["seed_tid"]=seed_plan
            def preview_seed(seed):
                guess=seed_plan.get(f"{seed:04X}")
                if guess:report(f"同一初始 seed 的历史 TID {guess}，等待实测核对。")
            session.check_seed=preview_seed
            if mode=="frame0":plan["planned_f0"]=choice.f0
            if mode=="load":plan["quiet"]=choice.quiet
            plans.write(json.dumps(plan,ensure_ascii=False)+"\n")
            plans.flush()
            report(f"{n+1}/{rounds} {choice.describe()}  事前预测 {pre_id if pre_id is not None else '无'}")
            session.hold_finish=choice.long
            session.planned_f0=choice.f0
            session.quiet=choice.quiet
            session.title_offset=choice.offset
            try:
                event=session.execute(*r.args[:3],case=choice.kind,letter_at=r.letter,plus_at=r.plus)
                observed,value=decode(event,expected_mode="empty_soft" if menu=="empty" else "soft_reset")
            except (StopTest,ValueError,KeyboardInterrupt) as e:
                log.write(json.dumps(dict(**plan,error=str(e) or 'cancelled',
                    trace=getattr(session,"trace",[]),stages=getattr(session,"stages",[])),
                    ensure_ascii=False)+"\n")
                raise
            event.update(plan)
            history=seed_plan.get(f"{event['seed_menu'][1]:04X}")
            event.update(seed_estimate=history,seed_error=diff(value,int(history))
                if history is not None and observed==r else None)
            event.update(matched=(observed==r),prediction_error=diff(value,pre_id)
                if pre is not None and observed==r else None)
            log.write(json.dumps(event,ensure_ascii=False)+"\n")
            log.flush()
            used.append(r)
            if not choice.long and mode not in ("frame0","load"):
                book.add(observed,value,(path.name,n+1),seed=event["seed_menu"][1])
            session.notify(event)
            report(f"实机 {value:05d}   误差 {event['prediction_error']}   按住区间 {event['holds'][-1][-2:]}")
            if target==value:
                report(f"已命中 {value:05d}，停止标定并保留确认框。")
                return True
            if n+1<rounds:
                session.pause(4.2)
                if session.confirm_result(soft.KEYBOARD)!=value:
                    raise StopTest("确认框已变化，停止复位。")
    report("标定已结束。")
    return False


def main():
    parser=argparse.ArgumentParser(description="英文火红自动标定，每轮软复位，丢失未保存进度。")
    parser.add_argument("mode",choices=("axes","blind","seed","hold","fixed","frame0","load"))
    parser.add_argument("--rounds",type=int,default=1)
    parser.add_argument("--menu",choices=("ordinary","empty"),default="ordinary")
    parser.add_argument("--f1",type=int,default=2673)
    parser.add_argument("--f2",type=int,default=587)
    parser.add_argument("--select",type=int,choices=(0,1,2),default=0)
    parser.add_argument("--run",action="store_true")
    parser.add_argument("--target",type=as_id)
    args=parser.parse_args()
    try:
        fixed=Route(1081,args.f1,args.f2,(180,230)[:args.select]) if args.mode=="fixed" else None
        if not args.run:
            book=HardwareBook.load(menu=args.menu)
            plan=SamplePlan(fixed,kind="fixed") if fixed else recommend(book,[],args.mode,0)
            print(plan.describe())
            print("模型",book.forward(plan.route))
            print("仅显示第一轮。加 --run 执行实机软复位。")
            return
        collect(args.mode,args.rounds,menu=args.menu,fixed=fixed,target=args.target,
                stop_file=DATA/"pause-calibration.flag")
    except (StopTest,OSError,ValueError,ImportError) as exc:
        parser.exit(2,str(exc)+"\n")


if __name__=="__main__":main()
