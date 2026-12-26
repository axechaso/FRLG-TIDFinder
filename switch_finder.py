"""Hardware TID search for the English FireRed soft-reset route.

A result is empirical only if this exact TID was read after the keyboard.
The timer and matrix models propose trials; neither can declare a hit.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import csv
from dataclasses import dataclass
import json
from pathlib import Path
import statistics

from experiments import switch_soft as soft
from switch_usb import DATA, StopTest, as_id, get_usb, output_path
from switch_timing import ClockTable, standard

PROFILE = Path(__file__).resolve().parent / "profiles" / "switch-us.json"
TITLE = f"{soft.EN_FR:016X}"
CLOCK_STEP = 280896 % 65536
SOURCE = ("已有实测", "交叉推算", "计时探测", "相位试算", "附近读数", "实机预测", "换页预测")


def diff(a,b):
    return (a-b+32768)%65536-32768


@dataclass(frozen=True, order=True)
class Route:
    base: int
    f1: int
    f2: int
    taps: tuple = ()
    letter: int = 90
    plus: int = 130
    title_offset: int = 0
    menu_at: int = 540

    def __post_init__(self):
        if type(self.base) is not int or not 960 <= self.base <= 1280 or type(self.taps) is not tuple:
            raise ValueError("取名路线起点或 SELECT 列表无效。")
        if (type(self.title_offset)!=int or not 0<=self.title_offset<=12 or type(self.menu_at)!=int
                or self.menu_at not in (540,564) or (self.title_offset and self.menu_at!=564)):
            raise ValueError("标题按键或菜单方向键帧无效。")
        soft.validate_route(*self.args)

    @property
    def intro_info(self):
        return f"标题 +{self.title_offset}  ↓{self.menu_at}" if self.menu_at!=540 else ""

    @property
    def args(self):
        return (self.f1,self.f2,self.taps,self.letter,self.plus)

    @property
    def group(self):
        return self.base,self.taps,self.letter,self.plus

    @property
    def steps(self):
        return " ".join(map(str,self.taps)) or "无"

    @property
    def end(self):
        return self.f1+self.f2


@dataclass(frozen=True)
class Candidate:
    route: Route
    estimate: int
    source: int
    hits: int = 0
    tries: int = 0
    distance: int = 0

    @property
    def label(self):
        if self.source==0:
            return f"实测 {self.hits}/{self.tries}"
        return SOURCE[self.source]

    def describe(self,menu="ordinary"):
        r=self.route
        intro=r.intro_info if menu=="ordinary" else f"无旧档  标题 +{r.title_offset}"
        return (f"{self.label}   ·   TID {self.estimate:05d}   ·   起点 {r.base}   ·   "
                f"F1 {r.f1}   F2 {r.f2}   ·   首字 {r.letter}   START {r.plus}   SELECT {r.steps}   {intro}")


def decode(row,*,expected_mode="soft_reset"):
    """Reject incomplete runs, unrelated games, forged intervals and B retries."""
    if (expected_mode not in ("soft_reset","empty_soft","fresh_launch")
            or not isinstance(row,dict) or row.get("title")!=TITLE or row.get("mode")!=expected_mode
            or row.get("plugin") not in ("2.42","FRLG-USB 1.0") or "error" in row):
        raise ValueError("没有可核对的实机取名记录。")
    down=next((t[1] for t in row["trace"] if t[0]=="新游戏光标"),None)
    cursor=row.get("menu_at",down if down is not None else 540)
    if expected_mode=="empty_soft":
        if down is not None or row.get("menu")!="empty" or any(t[0]=="新游戏" for t in row["trace"]):
            raise ValueError("无旧档记录中不应出现主菜单输入。")
        cursor=564 if row.get("title_offset",0) else 540
    elif expected_mode=="soft_reset" and row.get("menu","ordinary")!="ordinary":
        raise ValueError("普通存档路线与菜单不符。")
    if down is not None and down!=cursor:
        raise ValueError("主菜单方向键记录不符。")
    r=Route(row["base"],row["f1"],row["f2"],tuple(row["select"]),row["letter"],row["start"],
            row.get("title_offset",0),cursor)
    if row["entry"] != r.base+r.f1 or row["confirm"] != r.base+r.end:
        raise ValueError("输入间隔不符。")
    trace=row["trace"]
    expected=[("进取名 A",row["entry"]),("首字 A",row["entry"]+r.letter),
              ("START",row["entry"]+r.plus),*(("SELECT",row["entry"]+k) for k in r.taps),
              ("结束 A",row["confirm"])]
    if (not isinstance(trace,list) or not 10<=len(trace)<=300 or
            not any(t[0]=="A" and t[3]==r.base for t in trace) or
            [(t[0],t[3]) for t in trace[-len(expected):]]!=expected):
        raise ValueError("未捕获完整的取名输入。")
    return r,as_id(row["tid"])


class HardwareBook:
    def __init__(self,menu="ordinary"):
        if menu not in ("ordinary","empty"):raise ValueError("请指定存档类型。")
        self.menu=menu
        self.mode="empty_soft" if menu=="empty" else "soft_reset"
        self.zero=6 if menu=="empty" else 3
        self.records=defaultdict(Counter)
        self.ids=set()
        self.seeds=defaultdict(Counter)
        self.skipped=0
        self._timing=None

    def add(self,r,value,identity=None,*,seed=None):
        if identity is not None and identity in self.ids:
            return
        value=as_id(value)
        if identity is not None:
            self.ids.add(identity)
        self.records[r][value]+=1
        if type(seed)==int and 0<=seed<=65535:
            self.seeds[r,value][seed]+=1
        self._timing=None

    def seed_text(self,route,tid):
        counts=self.seeds.get((route,tid),{})
        return " ".join(f"{i:04X}" for i in sorted(counts,key=lambda k:-counts[k])) or "—"

    def seed_observations(self,route):
        """Historical IDs for exactly this opening and route. No interpolation."""
        result=defaultdict(Counter)
        for tid in self.records.get(route,{}):
            for seed,count in self.seeds.get((route,tid),{}).items():
                result[seed][tid]+=count
        return result

    def seed_plan(self,route):
        # Preserve ambiguity. A single past observation is a hypothesis.
        return {f"{k:04X}":f"{next(iter(values)):05d}"
                for k,values in self.seed_observations(route).items() if len(values)==1}

    @property
    def timing(self):
        if self._timing is None: self._timing=ClockTable(self.records,zero=self.zero)
        return self._timing

    def forward(self,r):
        table=self.timing if r.base==1081 else ClockTable(self.records,base=r.base,zero=self.zero)
        if (r.letter,r.plus)!=(90,130) or r.menu_at!=540:return None
        return table.predict(r.f1,r.f2,r.taps)

    def calibrated(self,target,base=None):
        if base not in (None,1081):return
        for x,f2,taps,est in self.timing.grid():
            error=abs(diff(est.value,target))
            if error<=256:
                yield Candidate(Route(1081,x,f2,taps),est.value,6 if est.transfer else 5,
                                distance=est.scatter)

    @property
    def size(self):
        return sum(counter.total() for counter in self.records.values())

    @property
    def unique(self):
        return len(self.catalog())

    def catalog(self):
        counts=Counter()
        for readings in self.records.values():
            counts.update(readings)
        return sorted(counts.items(),key=lambda pair:(-pair[1],pair[0]))

    def load_lines(self,path):
        try:
            with path.open("rb") as f:
                for index,raw in enumerate(f,1):
                    try:
                        event=json.loads(raw)
                        if isinstance(event,dict) and event.get("skipped_seed"):continue
                        route,value=decode(event,expected_mode=self.mode)
                        # The ordinary controller sequence is what the GUI
                        # will replay. Keep explicit long-press trials apart.
                        if path.name.startswith("load-") and (event.get("case")!="load" or event.get("quiet") is not False):
                            continue
                        if event.get("confirm_hold_ms",0)!=0:
                            continue
                        snap=event.get("seed_menu")
                        seed=snap[1] if isinstance(snap,list) and len(snap)>1 else event.get("initial_seed")
                        self.add(route,value,(path.name,index),seed=seed)
                    except (ValueError,KeyError,TypeError,IndexError,OverflowError):
                        self.skipped+=1
        except OSError:
            self.skipped+=1

    @classmethod
    def load(cls,profile=PROFILE,root=DATA,*,menu="ordinary"):
        book=cls(menu)
        if profile and Path(profile).is_file():
            data=json.loads(Path(profile).read_text(encoding="utf8"))
            if data["title"]!=TITLE or data["route"]!=1:
                raise ValueError("内置 Switch 记录与当前版本不符。")
            if menu=="empty":data=data.get("empty",{"rows":[]})
            seeds=data.get("seeds",[None]*len(data["rows"]))
            for record,seed in zip(data["rows"],seeds,strict=True):
                name,i,base,f1,f2,taps,letter,plus,tid,*intro=record
                book.add(Route(base,f1,f2,tuple(taps),letter,plus,*intro),tid,(name,i),seed=seed)
        if root:
            patterns=("empty-*.jsonl","load-*.jsonl") if menu=="empty" else ("soft-*.jsonl","learn-*.jsonl","find-*.jsonl","load-*.jsonl")
            for pattern in patterns:
                for p in sorted(Path(root).glob(pattern)):
                    book.load_lines(p)
        return book

    def _points(self):
        """Do not combine different entry screens, key timings or layouts."""
        groups=defaultdict(dict)
        for r,counts in self.records.items():
            if r.menu_at!=540:continue
            top=counts.most_common(1)[0][0]
            if all(abs(diff(t,top))<=48 for t in counts):
                groups[r.group][r.f1,r.end]=top
        return groups

    def corrections(self,groups):
        # A testable timing hypothesis. Only learn a phase from two separate
        # signals: a SELECT contrast and a complete rectangle on the same page.
        # A sparse profile with only one signal receives no correction.
        corrections={}
        for g,points in groups.items():
            base,taps,letter,plus=g
            if taps: continue
            phases=set()
            for (start,end),tid in points.items():
                for tg,peer in groups.items():
                    if not tg[1] or (tg[0],tg[2],tg[3])!=(base,letter,plus): continue
                    other=peer.get((start,end))
                    if other is not None and 1000<diff(tid,other)<3500:
                        phases.add((end-start)%8)
            if len(phases)!=1: continue
            h=next(iter(phases))
            by_start=defaultdict(set)
            for a,b in points: by_start[a].add(b)
            deltas=[]
            for a,ends in sorted(by_start.items()):
                for x,others in by_start.items():
                    if not a<x<=24+a: continue
                    common=ends&others
                    for b in common:
                        for y in common:
                            if not b<y<=24+b: continue
                            weight=(int((b-a)%8==h)+int((y-x)%8==h)
                                    -int((y-a)%8==h)-int((b-x)%8==h))
                            if not weight: continue
                            displacement=diff(points[a,b]+points[x,y],points[a,y]+points[x,b])
                            delay=round(displacement/weight)
                            if 1000<delay<3500: deltas.append(delay)
            if deltas and max(deltas)-min(deltas)<=96:
                corrections[g]=h,round(statistics.median(deltas))
        return corrections

    def crosses(self):
        # T(entry,end) = stop(end)-start(entry). Three measured corners
        # yield a trial for a fourth corner. Timing phase may break additivity.
        result=defaultdict(list)
        groups=self._points()
        shifts=self.corrections(groups)
        for (base,taps,letter,plus),cells in groups.items():
            h,extra=shifts.get((base,taps,letter,plus),(-1,0))
            by_a=defaultdict(dict)
            by_b=defaultdict(dict)
            for (a,b),v in cells.items():
                by_a[a][b]=v
                by_b[b][a]=v
            for (a,b),corner in cells.items():
                if len(by_a[a])<2 or len(by_b[b])<2: continue
                for y,vy in by_a[a].items():
                    if y==b: continue
                    for x,vx in by_b[b].items():
                        if x==a or (x,y) in cells: continue
                        try:
                            r=Route(base,x,y-x,taps,letter,plus)
                        except ValueError:
                            continue
                        if r not in self.records:
                            correction=extra*(int((y-x)%8==h)+int((b-a)%8==h)
                                              -int((b-x)%8==h)-int((y-a)%8==h))
                            result[r].append(((vx+vy-corner+correction)&65535,abs(x-a)+abs(y-b),extra))
        for r,choices in result.items():
            v,d,extra=min(choices,key=lambda pair:pair[1])
            if all(abs(diff(other,v))<=64 for other,_,_ in choices):
                yield Candidate(r,v,3 if extra else 1,distance=d)

    def search(self,target,limit=12,*,base=None,avoid=(),include_probes=True):
        target=as_id(target)
        if type(limit)!=int or not 1<=limit<=256: raise ValueError("候选数应在 1 到 256 之间。")
        excluded=set(avoid)
        fits=lambda r: r not in excluded and (base is None or r.base==base)
        found=[Candidate(r,target,0,c[target],c.total()) for r,c in self.records.items()
               if fits(r) and c[target]]
        found.sort(key=lambda c:(-c.hits/c.tries,-c.hits,c.route.base!=1081,
                                 c.route.letter!=90 or c.route.plus!=130,len(c.route.taps),c.route))
        if not include_probes or len(found)>=limit: return found[:limit]
        # The same observed input sequence has produced TIDs 31 apart.
        # Retrying a nearby reading is exploratory, never an exact lookup.
        nearby=[]
        for r,values in self.records.items():
            if not fits(r) or target in values: continue
            closest=min(values,key=lambda v:(abs(diff(v,target)),-values[v],v))
            distance=abs(diff(closest,target))
            if distance<=32:
                nearby.append(Candidate(r,closest,4,distance=distance))
        # Once calibrated, keep the inverse consistent with the forward model.
        # The old three-point shortcut ignores the keyboard delay on some routes.
        matrices=[c for c in self.crosses() if fits(c.route) and abs(diff(c.estimate,target))<=20
                  and not (c.route.base==1081 and standard(c.route) and self.timing.delay is not None)]
        forecasts=[c for c in self.calibrated(target,base) if fits(c.route)]
        for c in sorted(nearby+matrices+forecasts,key=lambda c:(abs(diff(c.estimate,target)),
                         c.source!=4,c.source<5,c.route.base!=1081,c.distance,c.route)):
            if c.route not in excluded:
                found.append(c)
                excluded.add(c.route)
        if len(found)>=limit: return found[:limit]
        excluded.update(c.route for c in found)
        found.extend(self.propose(target,limit-len(found),base,excluded))
        return found[:limit]

    def propose(self,target,limit,base,excluded):
        # A frame contains 280896 GBA clock ticks. For each real reference
        # choose delays that bring its timer close to the target modulo 65536.
        # Keys, music and interrupt latency make this a probe, never a hit.
        if not self.records: return []
        ranked={}
        anchors=sorted(self.records,key=lambda r:(
            r.base!=1081, r.letter!=90 or r.plus!=130, -self.records[r].total(), r))
        # Timer values visit a 1024-frame lattice before the residual is applied.
        inv=pow(CLOCK_STEP//64,-1,1024)
        for ref in anchors[:512]:
            if ref.menu_at!=540:continue
            if base is not None and ref.base!=base: continue
            t=self.records[ref].most_common(1)[0][0]
            unit=round(diff(target,t)/64)
            low=max(180,(ref.taps[-1] if ref.taps else ref.plus)+42)
            for offset in range(-4,5):
                d0=((unit+offset)*inv)%1024
                for cycle in (0,-1,1):
                    d=d0+1024*cycle
                    f2=ref.f2+d
                    if not low<=f2<=3600: continue
                    r=Route(ref.base,ref.f1,f2,ref.taps,ref.letter,ref.plus)
                    if r in self.records or r in excluded: continue
                    value=(t+d*CLOCK_STEP)&65535
                    # Prefer nearby timing and standard routes at similar error.
                    cost=(abs(diff(target,value))+min(abs(d),1000)*.06+
                          18*(r.base!=1081)+10*(r.letter!=90 or r.plus!=130)+
                          5*len(r.taps)+8*(d%8!=0))
                    if r not in ranked or cost<ranked[r][0]:
                        ranked[r]=(cost,Candidate(r,value,2,distance=abs(d)))
        return [ranked[r][1] for r in sorted(ranked,key=lambda r:(ranked[r][0],r))[:limit]]


def choose(book,target,used,allow,*,base=None):
    results=book.search(target,limit=16,base=base,include_probes=allow)
    known=[c for c in results if c.source==0]
    if known:
        # Try alternative observed timings before repeating a miss.
        return min(known,key=lambda c:used[c.route])
    if not allow:
        return None
    pool=[c for c in results if not used[c.route]]
    if not pool:
        pool=book.search(target,limit=8,base=base,avoid=set(used))
    return pool[0] if pool else None


class _SkipSeed(Exception):
    pass


def follow(target, rounds=3, *, allow=False, seed_filter=False, first=None, report=print, notify=None, stop=None,
           connector=get_usb, book=None, runner=None,menu="ordinary"):
    """Run bounded soft-reset trials. Verify the live value before another reset."""
    target=as_id(target)
    if type(rounds)!=int or not 1<=rounds<=1000:
        raise ValueError("实机反查轮数应在 1 到 1000 之间。")
    if book is None: book=HardwareBook.load(menu=menu)
    if runner is None:
        from experiments.switch_instrument import Instrument
        runner=Instrument if book.menu=="empty" or seed_filter else soft.Trial
    used=Counter()
    if seed_filter and first is None:
        first=next((c for c in book.search(target,256,include_probes=False)
                    if book.seeds.get((c.route,target))),None)
    initial=first or choose(book,target,used,allow)
    if seed_filter and (not initial or initial.source!=0 or not book.seeds.get((initial.route,target))):
        raise StopTest("此方案缺少目标 TID 的初始 seed 记录，请选择有记录的实测方案。")
    if initial is None:
        raise StopTest("没有实测命中。可以启用未验证方案进行采样。")
    if not allow and (initial.source!=0 or not book.records.get(initial.route,{}).get(target)):
        raise StopTest("本次只允许重放实测方案。")
    report(f"目标 {target:05d}   ·   最多 {rounds} 轮   ·   已有 {book.size} 轮实机记录")
    report(initial.describe(book.menu))
    with connector() as link:
        t=runner(link,report=report,stop=stop,notify=notify)
        t.expected_menu=book.menu
        t.adaptive=True
        state=t.calibrate(automatic=True)
        if (t.title!=soft.EN_FR or t.plugin not in ("2.42","FRLG-USB 1.0")
                or t.clock!=t.game.vb):
            raise StopTest("当前路线仅验证过英文火红，请检查游戏及插件。")
        if state.stage=="名字确认" and t.confirm_result(soft.KEYBOARD)==target:
            report(f"已经是目标 {target:05d}，保留当前确认框。")
            return True
        path=output_path("empty" if book.menu=="empty" else "find",".jsonl")
        report(str(path))
        fields=("round","target","tid","hit","source","estimate","requested_base","requested_f1","requested_f2",
                "requested_letter","requested_start","requested_select","base","entry","confirm",
                "f1","f2","letter","start","select","matched","other_diffs","title_offset","menu_at","initial_seed","seed_estimate","seed_filter","skipped_seed")
        with path.open("x",encoding="utf8") as out,path.with_suffix(".csv").open(
                "x",encoding="utf-8-sig",newline="") as summary:
            writer=csv.DictWriter(summary,fieldnames=fields,extrasaction="ignore")
            writer.writeheader()
            for index in range(rounds):
                pick=initial if not index or seed_filter else choose(book,target,used,allow)
                if not pick: break
                t.title_offset=pick.route.title_offset
                t.menu_at=pick.route.menu_at
                report(f"第 {index+1}/{rounds} 轮   {pick.describe(book.menu)}")
                permitted=book.seeds.get((pick.route,target),{})
                historical=book.seed_plan(pick.route)
                def match_seed(seed):
                    if seed_filter and seed not in permitted:raise _SkipSeed(seed)
                    if seed_filter:report(f"初始 seed {seed:04X} 符合目标历史记录，继续取名。")
                t.check_seed=match_seed
                def align(base):
                    nonlocal pick
                    if base!=pick.route.base:
                        exact=choose(book,target,used,False,base=base)
                        if not seed_filter and exact and (exact.route.title_offset,exact.route.menu_at)==(t.title_offset,t.menu_at):
                            pick=exact
                            report("已切换到当前起点的实测方案。")
                        else:
                            report(f"说明末页从 {pick.route.base} 变为 {base}，保留相对间隔，分开记录。")
                    current=getattr(t,"initial_seed",None)
                    if current is not None and base==pick.route.base:
                        possibilities=book.seed_observations(pick.route).get(current,{})
                        if possibilities:
                            report(f"同 seed 历史 TID  "+ "、".join(f"{v:05d}" for v in sorted(possibilities)))
                    return pick.route.args
                try:
                    actual=t.execute(*pick.route.args[:3],letter_at=pick.route.letter,
                                     plus_at=pick.route.plus,after_story=align)
                    r,value=decode(actual,expected_mode=book.mode)
                except _SkipSeed as skip:
                    seed=skip.args[0]
                    skipped=dict(round=index+1,target=f"{target:05d}",initial_seed=seed,
                                 seed_filter=True,skipped_seed=True,source="跳过 seed",menu=book.menu)
                    out.write(json.dumps(skipped,ensure_ascii=False)+"\n")
                    out.flush()
                    writer.writerow(skipped)
                    summary.flush()
                    report(f"初始 seed {seed:04X} 不在目标历史记录中，跳过本轮取名。")
                    if notify:notify(skipped)
                    if index+1<rounds:t.pause(.25)
                    continue
                except (StopTest,KeyboardInterrupt,ValueError) as exc:
                    out.write(json.dumps(dict(round=index+1,error=str(exc) or "cancelled",
                                              trace=getattr(t,"trace",[])),ensure_ascii=False)+"\n")
                    raise
                hit=value==target
                if actual.get("initial_seed") is not None:
                    report(f"本轮主菜单初始 seed {actual['initial_seed']:04X}")
                plan=pick.route
                seed=actual.get("initial_seed")
                actual.update(seed_filter=seed_filter,skipped_seed=False,
                              seed_estimate=historical.get(f"{seed:04X}") if seed is not None and plan==initial.route else None)
                actual.update(round=index+1,target=f"{target:05d}",hit=hit,source=SOURCE[pick.source],
                              estimate=f"{pick.estimate:05d}",requested_base=plan.base,
                              requested_f1=plan.f1,requested_f2=plan.f2,requested_select=list(plan.taps),
                              requested_letter=plan.letter,requested_start=plan.plus,matched=(r==plan))
                if r!=plan:
                    report("计划 → 实际   ·   "+"   ".join(f"{k} {p} → {v}" for k,p,v in (
                        ("起点",plan.base,r.base),("F1",plan.f1,r.f1),("F2",plan.f2,r.f2),
                        ("首字",plan.letter,r.letter),("START",plan.plus,r.plus),
                        ("SELECT",plan.steps,r.steps)) if p!=v))
                out.write(json.dumps(actual,ensure_ascii=False)+"\n")
                out.flush()
                writer.writerow(actual)
                summary.flush()
                used[pick.route]+=1
                book.add(r,value,(path.name,index+1),seed=actual.get("initial_seed"))
                t.notify(actual)
                if hit:
                    report(f"已实机命中 {target:05d}，保留名字确认框。")
                    return True
                if index+1<rounds:
                    t.pause(3.8)
                    now=t.frame()
                    if now.s.stage!="名字确认" or now.s.word!=value or now.ptr!=soft.KEYBOARD:
                        raise StopTest("当前确认框已改变，已取消下一次复位。")
    report("已到轮次上限或用完方案，未命中。记录已保存。")
    return False


def main():
    p=argparse.ArgumentParser(description="英文火红实机 TID 反查，默认只查参数。")
    p.add_argument("tid",type=as_id)
    p.add_argument("--menu",choices=("ordinary","empty"),default="ordinary")
    p.add_argument("--run",action="store_true",help="连接实机，软复位会放弃未保存进度")
    p.add_argument("--seed-filter",action="store_true",help="锁定已测方案，初始 seed 不符时提前跳过")
    p.add_argument("--probe",action="store_true",help="允许执行未实测的候选，命中以实机读数为准")
    p.add_argument("--rounds",type=int,default=3)
    p.add_argument("--limit",type=int,default=8)
    args=p.parse_args()
    try:
        book=HardwareBook.load(menu=args.menu)
        if args.run:
            return 0 if follow(args.tid,args.rounds,book=book,allow=args.probe,seed_filter=args.seed_filter) else 1
        label="普通存档" if args.menu=="ordinary" else "无旧档"
        print(f"英文火红 USB  ·  {label}  ·  目标 {args.tid:05d}  ·  {book.size} 条记录，{book.unique} 个 TID")
        rows=book.search(args.tid,args.limit)
        if not rows or rows[0].source:
            print("尚无实测命中。推算仅供采样，不能保证结果。")
        for row in rows:
            extra=book.seed_text(row.route,row.estimate)
            print(row.describe(book.menu)+("    初始 seed "+extra if extra!="—" else ""))
        return 0
    except (StopTest,ValueError,OSError,ImportError) as e:
        p.exit(2,str(e)+"\n")
    except KeyboardInterrupt:
        return 130


if __name__=="__main__":
    raise SystemExit(main())
