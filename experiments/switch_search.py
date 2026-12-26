"""Offline target search for the guarded English Switch FireRed route.

A model match, a previous console reading and a new hardware hit are distinct.
The reference contains only numerical timings. No game or save is required.
"""
from __future__ import annotations

from collections import Counter,defaultdict
from dataclasses import dataclass,asdict
from functools import lru_cache
from pathlib import Path
from copy import copy
import csv
import json
import os
from experiments.switch_sequence import allowed,MIN_F1,MAX_F1,MIN_F2,MAX_F2,FPS
from experiments import switch_cold as cold
from experiments import switch_name
from finder import ROOT,delta,read_json,write_json
from emulator import CORE_BUILD
from switch_usb import as_id,DATA

SEED=0x2CEE
INDEX=106
ADJUST=3.5
BASE=2721
BOOT=cold.SeedRow(INDEX,25134,SEED)
PROFILE=ROOT/"profiles"/"nx-clock.json"
CALIBRATION=ROOT/"profiles"/"nx-console.json"
PLAYER_A_PROFILE=ROOT/"profiles"/"nx-name-a.json"
LABELS={"console":"实机记录","cross":"三点推算","model":"模拟器校正","probe":"近邻试探","phase":"相位推算","layout":"同节奏推算","page":"翻页推算","paired":"同相位差值"}


@dataclass(frozen=True)
class Route:
    f1:int
    f2:int
    observed:int
    adjust:float=ADJUST
    watch:bool=True
    beat:int|None=None
    player:str="A"
    gender:str="male"

    def __post_init__(self):
        if (not allowed(self.f1,self.f2) or type(self.observed)!=int or not 0<=self.observed<=65535
                or type(self.watch)!=bool or type(self.adjust) not in (int,float)
                or not -8<=self.adjust<=8 or self.adjust*2%1 or
                self.beat is not None and (type(self.beat)!=int or not 0<self.beat<10000000)):
            raise ValueError("实测记录的格式不符。")
        switch_name.check(self.player)
        switch_name.check_gender(self.gender)
        if self.f2<switch_name.minimum(self.player):raise ValueError("主角名操作时间超过 F2。")


@dataclass(frozen=True)
class Candidate:
    f1:int
    f2:int
    estimate:int
    source:str
    adjust:float=ADJUST
    watch:bool=True
    beat:int|None=None
    correction:int=0
    hits:int=0
    total:int=0
    basis:tuple=()
    player:str="A"
    gender:str="male"

    @property
    def key(self):return self.f1,self.f2,self.watch,self.adjust,self.player,self.gender

    @property
    def label(self):return LABELS[self.source]

    @property
    def seconds(self):return round((BASE+self.f1+self.f2)/FPS+15)

    def __post_init__(self):
        if self.source not in LABELS:raise ValueError("未知的候选来源。")
        Route(self.f1,self.f2,self.estimate,self.adjust,self.watch,self.beat,self.player,self.gender)


class Timing:
    """Index absolute end time minus the periodic keyboard cost, by low word."""
    def __init__(self,doc):
        if (not isinstance(doc,dict) or
                tuple(doc.get(k) for k in ("game","version","core","seed"))!=("us",1,CORE_BUILD,SEED)):
            raise ValueError("计时表版本不符，请重新解压完整程序。")
        self.start=doc["starts"]
        self.phase=doc["phases"]
        self.first=doc["first"]
        self.early=doc["early"]
        self.player=switch_name.check(doc.get("name","A"))
        self.gender=switch_name.check_gender(doc.get("gender","male"))
        self.derived=False
        self.anchor=self.early
        self.max_f2=doc.get("max_f2",self.early+len(doc["stops"])-1)
        correction=doc.get("phase_correction")
        if isinstance(correction,list):correction={"*":correction}
        if correction is not None and (not isinstance(correction,dict) or not correction
                or any(not isinstance(matrix,list) or len(matrix)!=8 for matrix in correction.values())
                or any(any(not isinstance(row,list) or len(row)!=8 for row in matrix) for matrix in correction.values())
                or any(type(value)is not int or not -2<=value<=2 for matrix in correction.values()
                       for row in matrix for value in row)):
            raise ValueError("名字相位校正表格式无效。")
        validation=doc.get("phase_validation")
        if validation is not None and (not isinstance(validation,dict)
                or type(validation.get("points")) is not int or validation["points"]<64
                or type(validation.get("max_error")) is not int or validation["max_error"]>64):
            raise ValueError("名字相位校正的长 F2 留出核对无效。")
        self.phase_correction=correction
        self.phase_validation=validation
        stops=doc["stops"]
        if (type(self.first)is not int or type(self.early)is not int
                or not isinstance(self.start,list) or not isinstance(self.phase,list)
                or not isinstance(stops,list) or len(self.phase)!=len(self.start)
                or not self.start or not stops
                or any(type(p)!=int or not 0<=p<8 for p in self.phase)
                or any(type(k)!=int or not 0<=k<=65535 for k in self.start+stops)
                or not allowed(self.first,self.early)
                or self.early<switch_name.minimum(self.player)):
            raise ValueError("计时表缺少有效的起点或终点。")
        self.last=self.first+len(self.start)-1
        self.end_max=self.early+len(stops)-1
        if (self.last>MAX_F1 or type(self.max_f2)is not int or not self.early<=self.max_f2<=MAX_F2
                or self.end_max>MAX_F2+(self.last-self.first)):
            raise ValueError("计时表范围超出工具支持的帧数。")
        self.index=defaultdict(list)
        self.stop=[]
        for j,k in enumerate(stops):
            y=self.first+self.early+j
            v=(k-1700*((y-self.first)%8==self.phase[0]))&65535
            self.stop.append(v)
            self.index[v].append(y)

    def at(self,x,d):
        i=x-self.first
        j=i+d-self.anchor
        if not (0<=i<len(self.start) and self.early<=d<=self.max_f2 and 0<=j<len(self.stop)):return None
        matrix=(self.phase_correction or {}).get(str(self.phase[i]),(self.phase_correction or {}).get("*"))
        correction=(matrix[x%8][d%8]*1700 if matrix else 0)
        return (self.stop[j]-self.start[i]+1700*(d%8==self.phase[i])+correction)&65535

    def matches(self,value,low,high):
        for i,st in enumerate(self.start):
            x=i+self.first
            for residue in range(8):
                shift=1700*(residue==self.phase[i])
                matrix=(self.phase_correction or {}).get(str(self.phase[i]),(self.phase_correction or {}).get("*"))
                if matrix:shift+=1700*matrix[x%8][residue]
                for y in self.index.get((st+value-shift)&65535,()):
                    d=y-x
                    if max(low,self.early)<=d<=min(high,self.max_f2) and d%8==residue:
                        yield x,d


@lru_cache(maxsize=1)
def clocks():
    """Original short experimental reference, retained for comparisons."""
    return Timing(read_json(PROFILE,{}))


def starts_for_gender(gender,mode,first,starts):
    if switch_name.check_gender(gender)=="male":return starts
    seed={"nx":SEED,"natural":0x24D2}[mode]
    doc=read_json(ROOT/"profiles"/f"us-female-{mode}.json",{})
    result=doc.get("starts")
    if (tuple(doc.get(k) for k in ("game","version","gender","core","first","seed"))!=
            ("us",1,gender,CORE_BUILD,first,seed) or not isinstance(result,list)
            or len(result)!=len(starts) or any(type(x)!=int or not 0<=x<=65535 for x in result)):
        raise ValueError("女主角计时表不完整，请恢复程序的 profiles 文件夹。")
    return result


def phase_shift(player):
    # On the English keyboard each completed page change shifts the
    # 8-frame delay by two slots. Keep the anchor's normalized stop clock.
    return (2*len(switch_name.controls(player)[2]))%8


@lru_cache(maxsize=1)
def _base_table():
    table=Timing(read_json(PLAYER_A_PROFILE,{}))
    if not _table_ready(table,"A") or table.gender!="male":
        raise ValueError("内置起止计时表不完整。")
    return table


def name_table(player,rom=None,*,gender="male",report=lambda _:None,stop=None,precise=False):
    """Fast offline estimates, or explicitly request a full named measurement."""
    player=switch_name.check(player)
    gender=switch_name.check_gender(gender)
    if stop and stop.is_set():raise RuntimeError("搜索已取消。")
    if precise:
        if gender!="male":raise ValueError("完整逐帧建表目前仅支持男主。")
        return measured_table(player,rom,report=report,stop=stop)
    if gender=="male" and player=="A":return _base_table()
    if gender=="male":
        cache=DATA/f"timing-{player}.json"
        if cache.is_file():
            try:
                table=Timing(read_json(cache,{}))
                if _table_ready(table,player) and table.gender==gender:return table
            except (KeyError,TypeError,ValueError):pass
    base=_base_table()
    table=copy(base)
    table.gender,table.player=gender,player
    table.derived=True
    table.phase_validation=table.phase_correction=None
    table.start=starts_for_gender(gender,"nx",base.first,base.start)
    table.early=max(base.early,switch_name.minimum(player))
    offset=phase_shift(player)
    table.phase=[(p+offset)%8 for p in base.phase]
    report(f"按{switch_name.GENDERS[gender]}主角起始时钟及 {len(switch_name.controls(player)[2])} 次 SELECT 推算，等待实机验证。")
    return table


def measured_table(player,rom=None,*,report=lambda _:None,stop=None):
    """Load a complete timing table for one exact player name, building it locally if needed."""
    player=switch_name.check(player)
    packaged=PLAYER_A_PROFILE if player=="A" else None
    for source in (packaged,):
        if source is None:continue
        doc=read_json(source,{})
        if doc:
            try:
                table=Timing(doc)
                if _table_ready(table,player):
                    return table
            except (KeyError,TypeError,ValueError):pass
    cache=DATA/f"timing-{player}.json"
    doc=read_json(cache,{})
    if not doc and packaged is not None:
        doc=read_json(packaged,{})
    if doc:
        try:
            table=Timing(doc)
            if _table_ready(table,player):
                return table
        except (KeyError,TypeError,ValueError):
            pass
    if rom is None or not Path(rom).is_file():
        raise ValueError("此主角名需要建立本地计时表。请在窗口顶部选择英文火红 1.1 游戏文件后重试。")
    from experiments.switch_bridge import build_name,calibrate_phase_correction
    if doc:
        try:
            old=Timing(doc)
            if old.player==player and old.first==2440 and old.last>=4200:
                from experiments.switch_bridge import extend_name_table
                required_end=old.max_f2+(old.last-old.first)
                if old.end_max<required_end:
                    report(f"为 {player} 扩展 F1 和 F2 完整范围。")
                    doc=extend_name_table(rom,doc,player,report=report,stop=stop)
                    old=Timing(doc)
                report(f"为 {player} 核对名字相位及 F2 上限。")
                correction,validation=calibrate_phase_correction(rom,doc,player,stop=stop,report=report)
                doc["phase_correction"]=correction
                doc["phase_sample"]=[old.early,old.early+7]
                doc["phase_validation"]=validation
                write_json(cache,doc)
                table=Timing(doc)
                if _table_ready(table,player):return table
        except (KeyError,TypeError,ValueError):
            pass
    temporary=cache.with_name(cache.stem+f"-{os.getpid()}.building.json")
    report(f"为主角名 {player} 建表。首次通常需要数十分钟，长名字会更久；完成后会缓存。只使用所选本地 ROM。")
    try:
        build_name(rom,temporary,player,first=2440,last=4200,
                   late=MAX_F2+(4200-2440),stop=stop,report=report)
        table=Timing(read_json(temporary,{}))
        if not _table_ready(table,player):
            raise ValueError("名字计时表未覆盖完整搜索范围。")
        temporary.replace(cache)
        return table
    finally:
        try:temporary.unlink()
        except FileNotFoundError:pass


def _table_ready(table,player):
    validation=table.phase_validation
    phase_keys=set(table.phase_correction or ())
    required_phases={str(phase) for phase in set(table.phase)}
    phase_points=(validation.get("phase_points",{}) if isinstance(validation,dict) else {})
    return (table.player==player and table.first==2440 and table.last>=4200
            and table.max_f2>=MAX_F2
            and table.end_max>=table.max_f2+(table.last-table.first)
            and required_phases.issubset(phase_keys) and isinstance(validation,dict)
            and validation.get("points",0)>=64 and validation.get("max_error",65535)<=64
            and all(phase_points.get(phase,0)>=64 for phase in required_phases)
            and validation.get("f1_min",MAX_F1+1)<=table.last-7
            and validation.get("f1_max",0)>=table.last
            and validation.get("f2_max",0)>=table.max_f2)


def sample(e):
    if (not isinstance(e,dict) or e.get("mode") not in ("cold_switch","target_switch") or e.get("error")
            or e.get("seed")!=SEED or e.get("target_seed")!=SEED or e.get("index")!=INDEX
            or e.get("planned_base")!=BASE or not e.get("seed_hit") or not cold.valid_traffic(e)
            or not e.get("tid")):return None
    if e.get("gender","male")!="male" and e.get("identity_verified") is not True:return None
    if e.get("route") is not None:
        route=e["route"]
        if not isinstance(route,dict) or any(route.get(k,default)!=e.get(k,default)
                for k,default in (("player","A"),("gender","male"))):return None
    sig=e.get("signature")
    if not sig:
        from experiments.switch_phase import before_name
        sig=before_name(e.get("timeline",[]))
    return Route(e["planned_f1"],e["planned_f2"],as_id(e["tid"]),e["adjust"],e.get("watch",False),
                 sig[0] if sig else None,switch_name.check(e.get("player","A")),switch_name.check_gender(e.get("gender","male")))


def pilot_record(e):
    # Legacy gender experiment recorded a guarded observation, not a blind hit.
    if (e.get("mode")!="gender_pilot" or e.get("identity_verified") is not True
            or e.get("seed")!=SEED or e.get("planned_base")!=BASE or not e.get("tid")
            or e.get("gender")!="female" or e.get("gender_down_at")!=43
            or not cold.valid_traffic(e)):return None
    from experiments.switch_phase import before_name
    sig=before_name(e["timeline"])
    return Route(e["planned_f1"],e["planned_f2"],as_id(e["tid"]),e["adjust"],e["watch"],
                 sig[0] if sig else None,e["player"],e["gender"])


def records(folder=DATA,profile=CALIBRATION):
    data={}
    if profile:
        for name,n,*point in read_json(profile,[]):
            data[name,n]=Route(*point)
    if folder:
        for pat in ("coldtid-*.jsonl","target-*.jsonl","gender-pilot-*.jsonl"):
            for path in sorted(folder.glob(pat)):
                for n,line in enumerate(path.read_bytes().splitlines(),1):
                    try:
                        e=json.loads(line)
                        r=pilot_record(e) if pat.startswith("gender") else sample(e)
                        if r is not None:data[path.name,n]=r
                    except (KeyError,ValueError,TypeError,AttributeError):continue
    return data


def save_calibration(dest=CALIBRATION,folder=DATA):
    from finder import write_json
    data=records(folder,None)
    write_json(dest,[[p,n,*asdict(r).values()] for (p,n),r in data.items()])
    return len(data)


def historical(data,target,player="A",gender="male"):
    groups=defaultdict(Counter)
    for r in data:
        if (r.player,r.gender)!=(player,gender):continue
        groups[r.f1,r.f2,r.watch,r.adjust][r.observed,r.beat]+=1
    for (x,d,watch,adjust),counts in groups.items():
        subset=Counter({beat:n for (k,beat),n in counts.items() if k==target})
        if not subset:continue
        beat=subset.most_common(1)[0][0]
        yield Candidate(x,d,target,"console",adjust,watch,beat,hits=sum(subset.values()),total=sum(counts.values()),player=player,gender=gender)


def cross_points(data,player="A",gender="male"):
    """Only predict a new cell. A stable observed beat at entry is required."""
    groups=defaultdict(list)
    for r in data:
        if (r.player,r.gender)!=(player,gender):continue
        if r.beat is not None:
            groups[r.adjust,r.watch,r.beat].append((SEED,INDEX,r.f1,r.f2,r.observed,r.adjust))
    for (adjust,watch,beat),points in groups.items():
        cells=cold.clock_cells(points,SEED,INDEX,adjust)
        byx=defaultdict(set)
        for x,y in cells:byx[x].add(y)
        for x in sorted(byx):
            others={b for a,b in cells if (a-x)%8==0 and a!=x}
            for y in sorted(others-byx[x]):
                if not allowed(x,y-x) or y-x<switch_name.minimum(player):continue
                votes=list(cold.clock_cross(cells,x,y))
                top=cold.unique_mode(Counter(v["estimate"] for v in votes))
                if top is None:continue
                basis=next(v["input"] for v in votes if v["estimate"]==top)
                yield Candidate(x,y-x,top,"cross",adjust,watch,beat,basis=tuple(map(tuple,basis)),player=player,gender=gender)


def layout_signature(player):
    """Exact event and chunk timings, distinguishing letters, page changes and movements."""
    return tuple(tuple((f,"move" if k.startswith("D") else k) for f,k in c.events)
                 for c in switch_name.script(player))


def layout_predictions(data,player,gender):
    # Direction changes may still cost different cycles. This never creates
    # an observed row or contributes to the new player's calibration.
    layout=layout_signature(player)
    groups=defaultdict(list)
    used=set()
    for r in data:
        if r.gender!=gender:continue
        key=r.f1,r.f2,r.adjust,r.watch,r.beat
        if r.player==player:
            used.add(key)
        elif r.beat is not None and layout_signature(r.player)==layout:
            groups[key].append(r)
    for key,points in groups.items():
        if key in used or len(points)<2 or len({p.observed for p in points})!=1:continue
        f1,f2,adjust,watch,beat=key
        refs=tuple((p.player,p.observed) for p in points)
        yield Candidate(f1,f2,points[0].observed,"layout",adjust,watch,beat,
                        basis=refs,player=player,gender=gender)


def page_predictions(data,player,gender):
    """Test only the observed eight-frame effect of changing a name's case."""
    # Keep this out of residuals and history. A page flip can also change
    # the fine timing, and the Switch clock is an independent measurement.
    base=_base_table()
    measured=set()
    groups=defaultdict(list)
    for r in data:
        if r.gender!=gender:continue
        if r.player==player:
            measured.add((r.f1,r.f2))
            continue
        if (r.player.lower()!=player.lower() or r.beat!=338274 or r.adjust!=ADJUST
                or not base.first<=r.f1<=base.last or r.f2<switch_name.minimum(player)):continue
        p=base.phase[r.f1-base.first]
        source=(p+phase_shift(r.player))%8
        dest=(p+phase_shift(player))%8
        change=1700*((r.f2%8==dest)-(r.f2%8==source))
        if change:
            groups[r.f1,r.f2,r.watch].append((r.player,r.observed,change))
    for (f1,f2,watch),basis in groups.items():
        values={(v+shift)&65535 for _,v,shift in basis}
        if (f1,f2) not in measured and len(values)==1:
            yield Candidate(f1,f2,values.pop(),"page",watch=watch,beat=338274,
                            basis=tuple(basis),player=player,gender=gender)


def paired_predictions(data,player,gender):
    """Try a change of F2 measured on a second character at this exact F1.

    A reference pair uses a single source name, gender and read policy. Only
    compare the same keyboard residue, under a single title offset and beat.
    A target group must have at least two agreeing anchor readings. Even then
    these are predictions, and are retired after observing the requested cell.
    """
    dest=(gender,len(switch_name.controls(player)[2]))
    clusters=defaultdict(list)
    tested=set()
    for r in data:
        if r.beat is None:continue
        if (r.player,r.gender)==(player,gender):tested.add((r.f1,r.f2,r.adjust,r.beat))
        clusters[r.f1,r.adjust,r.beat,r.f2%8].append(r)
    for (x,adjust,beat,_),points in clusters.items():
        anchors=defaultdict(list)
        groups=defaultdict(lambda:defaultdict(set))
        for r in points:
            if (r.gender,len(switch_name.controls(r.player)[2]))==dest:
                anchors[r.f2].append(r)
            groups[r.player,r.gender,r.watch][r.f2].add(r.observed)
        votes=defaultdict(dict)
        for d,rows in anchors.items():
            if len(rows)<2 or len({r.observed for r in rows})!=1:continue
            anchor=rows[0]
            for (name,sex,watch),cells in groups.items():
                if len(cells.get(d,()))!=1:continue
                old=next(iter(cells[d]))
                if abs(delta(anchor.observed,old))>1200:continue
                for f2,values in cells.items():
                    if f2==d or len(values)!=1 or f2<switch_name.minimum(player):continue
                    if (x,f2,adjust,beat) in tested:continue
                    other=next(iter(values))
                    guess=(anchor.observed+other-old)&65535
                    votes[f2][guess]=((anchor.player,gender,d,anchor.observed),
                                      (name,sex,d,old),(name,sex,f2,other))
        for f2,values in votes.items():
            if len(values)!=1:continue
            estimate,basis=next(iter(values.items()))
            yield Candidate(x,f2,estimate,"paired",adjust,False,beat,basis=basis,
                            player=player,gender=gender)


def residuals(table,data,player="A",gender="male"):
    # Per timing cell, give a reproducible outcome a single vote.
    groups=defaultdict(Counter)
    for r in data:
        if (r.player,r.gender)==(player,gender) and r.beat==338274 and r.adjust==ADJUST:
            groups[r.f1,r.f2][r.observed]+=1
    values=Counter()
    for (x,d),counts in groups.items():
        v=cold.unique_mode(counts)
        expected=table.at(x,d)
        if expected is None or v is None:continue
        k=delta(v,expected)
        if abs(k)<=1200:values[k]+=1
    # Keep a calibrated prior if no user-specific observations are available.
    return [k for k,n in values.most_common(6)] or [-309]


def search(target,*,data=None,low=MIN_F2,high=MAX_F2,limit=40,table=None,avoid=(),player="A",gender="male"):
    target=as_id(target)
    player=switch_name.check(player)
    if not MIN_F2<=low<=high<=MAX_F2 or not 1<=limit<=10000:
        raise ValueError("请检查 F2 范围和结果数量。")
    data=list(data if data is not None else records().values())
    gender=switch_name.check_gender(gender)
    table=table or name_table(player,gender=gender)
    if (table.player,table.gender)!=(player,gender):
        raise ValueError("计时表与所选主角名或性别不匹配。")
    low=max(low,table.early)
    high=min(high,table.max_f2)
    if low>high:
        raise ValueError(f"主角名 {player} 的计时表范围为 F2 {table.early}–{table.max_f2} 帧。")
    blocked=Counter(avoid)
    related=list(layout_predictions(data,player,gender))
    pages=list(page_predictions(data,player,gender))
    paired=list(paired_predictions(data,player,gender))
    data=[r for r in data if (r.player,r.gender)==(player,gender)]
    seen=Counter((r.f1,r.f2,r.watch,r.adjust,r.player,r.gender) for r in data)
    found={}
    def add(c,score):
        if not low<=c.f2<=high:return
        rank=(blocked[c.key],score,c.f1+c.f2,c.f1,c.f2)
        if c.key not in found or rank<found[c.key][0]:found[c.key]=rank,c
    for c in historical(data,target,player,gender):
        add(c,(0,-c.hits,c.total-c.hits,abs(c.adjust-ADJUST)))
    for c in paired:
        if c.estimate==target:add(c,(1,3))
    for c in pages:
        if c.estimate==target:add(c,(1,2))
    for c in related:
        if c.estimate==target:add(c,(1,1))
    for c in cross_points(data,player,gender):
        if c.estimate==target:add(c,(1,0))
    for i,correction in enumerate(residuals(table,data,player,gender)):
        for x,d in table.matches((target-correction)&65535,low,high):
            raw=table.at(x,d)
            estimate=(raw+correction)&65535
            c=Candidate(x,d,estimate,"phase" if table.derived else "model",beat=338274,
                        watch=not table.derived,correction=correction,player=player,gender=gender)
            add(c,(2,seen[c.key],(x+d-2600)//600,i,abs(x-2673)//200))
    return [c for rank,c in sorted(found.values(),key=lambda p:p[0])[:limit]]


def export(dest,rows,ledger=None):
    if ledger is None:
        from experiments.switch_verify import Ledger
        ledger=Ledger.load()
    with Path(dest).open("w",encoding="utf-8-sig",newline="") as stream:
        w=csv.writer(stream)
        w.writerow(["候选TID","依据","主角名","性别","初始seed","标题行","校正","F1","F2","首字","START","BGM基准",
                    "实机出现次数","同计划实测数","校正计数","按键抽查","预计秒数","SELECT次数","SELECT帧(F2相对)","键盘操作(F2相对)","是否已有实机命中","推算依据",
                    "指定命中次数","同目标已执行次数","实机验证状态"])
        for c in rows:
            v=ledger.status(c)
            first,plus,taps=switch_name.controls(c.player)
            events=switch_name.events(c.player,c.f2)
            w.writerow([f"{c.estimate:05d}",c.label,c.player,switch_name.GENDERS[c.gender],f"{SEED:04X}",INDEX,c.adjust,c.f1,c.f2,first,plus,
                        c.beat or "",v.same,v.observations,c.correction,int(c.watch),c.seconds,len(taps)," ".join(map(str,taps)),
                        " ".join(f"{frame}:{key}" for frame,key in events),"是" if v.exact else "否",
                        json.dumps(c.basis,ensure_ascii=False) if c.basis else "",v.exact,v.planned,v.label])

