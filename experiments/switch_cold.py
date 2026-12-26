"""Low-traffic cold-start route for the English FireRed Switch release."""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from dataclasses import dataclass
import json
from pathlib import Path
import struct
import sys
import time

from experiments import switch_soft as soft
from experiments import switch_phase
from experiments.switch_instrument import phase_parts,phase_sample
from experiments.switch_sequence import (program, entry_program, allowed, valid_traffic, SINGLE_MS,
                                         MIN_F1, MAX_F1, MIN_F2, MAX_F2, FPS)
from experiments import switch_name
from switch_usb import DATA, TRAINER, get_usb, output_path, StopTest, Session, Sample, as_id


@dataclass(frozen=True)
class SeedRow:
    index: int
    ms: int
    seed: int


class SkipPhase(Exception):
    """A matching title seed was followed by a different pre-naming route."""

class RouteTiming(StopTest):
    """A known intro page is still visible. Only a guarded relaunch can recover."""


def read_nx(path):
    """Local Ten Lines fr_eng_nx file. Time column + independent seed columns."""
    path=Path(path)
    if path.name.lower()!="fr_eng_nx.bin" or not 16<=path.stat().st_size<=4_000_000:
        raise ValueError("请指定 Ten Lines 的 fr_eng_nx.bin。")
    data=path.read_bytes()
    n=int.from_bytes(data[:4],"little")
    if not 1<=n<65536 or 4+2*n>=len(data):raise ValueError("时间表长度无效。")
    times=struct.unpack_from(f"<{n}H",data,4)
    pos=4+2*n
    columns={}
    while pos<len(data):
        end=data.find(b"\0",pos,pos+48)
        if end<0 or end+5>len(data):raise ValueError("时间表缺少列名。")
        code=data[pos:end].decode("ascii")
        count=int.from_bytes(data[end+1:end+5],"little")
        start=end+5
        pos=start+3*count
        if count!=n or code in columns or pos>len(data):
            raise ValueError("时间表的行数或列名不符。")
        values=[int.from_bytes(data[j:j+3],"little") for j in range(start,pos,3)]
        if max(values)>65536:raise ValueError("seed 数据超出范围。")
        columns[code]=[SeedRow(i,ms,v) for i,(ms,v) in enumerate(zip(times,values)) if v<65536]
    if "mono_h_a" not in columns:raise ValueError("缺少 mono_h_a 列。")
    return columns


def locate_table():
    root=Path(sys.executable if getattr(sys,"frozen",False) else __file__).resolve()
    for parent in list(root.parents)[:5]:
        for path in (parent/"fr_eng_nx.bin", parent/"ten-lines-frlg-held-items/public/generated/fr_eng_nx.bin"):
            if path.is_file():return path
    return None


def seed_number(text):
    v=str(text).strip().upper().removeprefix("0X")
    if not 1<=len(v)<=4 or any(c not in "0123456789ABCDEF" for c in v):
        raise ValueError("初始 seed 应为 1 到 4 位十六进制数。")
    return int(v,16)


def find_seed(path,target):
    result=[r for r in read_nx(path)["mono_h_a"] if r.seed==target]
    if not result:raise ValueError(f"本地 Ten Lines 的 mono_h_a 列未收录 {target:04X}。")
    return result


def choose_row(rows,index=None):
    row=next((r for r in rows if 40<=r.index<=2200 and (index is None or index==r.index)),None)
    if row is None:
        raise StopTest("当前时间表没有对应的可执行行。仅支持第 40–2200 行的自动定时。")
    return row


def unique_mode(counts):
    leaders=counts.most_common(2)
    return leaders[0][0] if leaders and (len(leaders)==1 or leaders[0][1]>leaders[1][1]) else None


def clock_cells(samples,seed,index,adjust):
    cells=defaultdict(Counter)
    for s,i,x,d,tid,j in samples:
        if (s,i,j)==(seed,index,adjust):cells[x,x+d][tid]+=1
    return cells


def clock_cross(cells,x,y):
    """Predict the missing corner from disjoint observations with equal 8-frame phase.

    x denotes entry and y denotes the absolute exit relative to the same base.
    Holding y fixed holds the BGM tick at exit. Shifting x by 8k keeps the
    keyboard residue. Never consult the target cell while fitting a rectangle.
    """
    rows={a for a,b in cells if b==y and a!=x and (x-a)%8==0}
    cols={b for a,b in cells if a==x and b!=y}
    for a in sorted(rows):
        for b in sorted(cols):
            keys=[(x,b),(a,y),(a,b)]
            if not all(k in cells for k in keys):continue
            values=[unique_mode(cells[k]) for k in keys]
            if None in values:continue
            yield dict(estimate=(values[0]+values[1]-values[2])&65535,
                       input=[[u,v-u,t] for (u,v),t in zip(keys,values)])


def forecast(samples,row,f1,f2,adjust):
    """Predict before the console run. No desired TID enters the calculation."""
    cells=clock_cells(samples,row.seed,row.index,adjust)
    counts=cells.get((f1,f1+f2),Counter())
    top=unique_mode(counts)
    crosses=list(clock_cross(cells,f1,f1+f2))
    cross=unique_mode(Counter(v["estimate"] for v in crosses))
    if not counts:top=cross
    return dict(estimate=None if top is None else f"{top:05d}",
                method="history" if counts else "cross" if crosses else "unknown",
                prior_counts={f"{k:05d}":n for k,n in counts.most_common()},
                cross_estimate=f"{cross:05d}" if cross is not None else None,crosses=crosses[:16])

def projected(samples):
    """Only unmeasured combinations. Keep calibration and keyboard phase separate."""
    groups=defaultdict(list)
    for p in samples:
        if p[5] is not None:groups[p[0],p[1],p[5]].append(p)
    for (seed,index,adjust),points in groups.items():
        cells=clock_cells(points,seed,index,adjust)
        ys={b for a,b in cells}
        for x in sorted({a for a,b in cells}):
            for y in sorted(ys):
                d=y-x
                if not allowed(x,d) or (x,y) in cells:continue
                votes=Counter(p["estimate"] for p in clock_cross(cells,x,x+d))
                value=unique_mode(votes)
                if value is not None:yield (seed,index,x,d,value,adjust)


def rectangle(x,d):
    """Select two entry frames and two end frames within the permitted controller script."""
    for dx in (8,-8):
        for dy in (1,-1):
            points=((x,d),(x,d+dy),(x+dx,d-dx),(x+dx,d+dy-dx))
            if all(allowed(a,b) for a,b in points):return points
    raise ValueError("当前 F1/F2 靠近范围边界，无法构成四组时点。请调整 F1 或 F2。")


def collect_grid(*,seed,attempts,auto,f1,f2,report=print,notify=None,stop=None,**options):
    """Bound the total relaunch count, including seed misses. Stop on any scene error."""
    if not auto or type(attempts)!=int or not 4<=attempts<=12:
        raise ValueError("四组标定需要本机自动重开，总上限为 4–12 次。")
    points=rectangle(f1,f2)
    options.update(name=True,locked=True,target=None)
    k=0
    for n in range(1,attempts+1):
        if stop and stop.is_set():raise StopTest("标定已停止。")
        x,d=points[k]
        report(f"第 {n}/{attempts} 次重开    ·    时点 {k+1}/4    ·    F1 {x}   F2 {d}")
        def receive(event):
            if notify:notify(dict(event,round=n))
        ok=run(seed,attempts=1,auto=True,f1=x,f2=d,report=report,notify=receive,stop=stop,**options)
        if ok:
            k+=1
            if k==4:
                report("四组实测完成。首次测到的新组合和历史复验分开记录。")
                return True
    report(f"已到重开上限，完成 {k}/4 个时点。")
    return False


def lookup(samples,target):
    target=as_id(target)
    points=list(samples)
    known=Counter(p for p in points if p[4]==target)
    if known:
        return known.most_common(1)[0][0],"history"
    for point in projected(points):
        if point[4]==target:return point,"cross"
    return None,None


def describe_forecast(plan):
    prior=plan["prior_counts"]
    if plan.get("method")=="cross":
        if not plan["estimate"]:return "多组交叉预测有冲突，未给出唯一预测。"
        return f"新组合交叉预测 {plan['estimate']}    ·    由另外三个实测时点计算，待实机检验"
    if not prior:return "本次校正及按键计划没有同组记录，暂不预测。"
    detail="、".join(f"{k} × {v}" for k,v in list(prior.items())[:4])
    guess="记录并列，暂不预测" if plan["estimate"] is None else f"命中 seed 后的历史预测 {plan['estimate']}"
    return f"{guess}    ·    同组 {sum(prior.values())} 次（{detail}）"


def game_steps(seed,value,limit=24000):
    """Check the forward sequence of the game's ordinary 32-bit PRNG."""
    for i in range(limit+1):
        if seed==value:return i
        seed=(seed*1103515245+24691)&0xffffffff
    return None


def observed_press(vb,new,held,mask,repeat,initial):
    """The two/three-frame clicks do not reach auto-repeat. Reject other held keys."""
    if held!=mask or initial not in (16,40):return None
    if new==mask:return vb
    age=initial-repeat
    if new==0 and 1<=age<=2:return vb-age
    return None


def observed_spans(marks):
    if not marks or len(marks)!=6:return []
    _,base,entry,letter,plus,end=marks
    if entry is None:return []
    return [entry-base if base is not None else None,
            *[v-entry if v is not None else None for v in (letter,plus,end)]]


def pulse_train(n,gap_ms):
    if type(n) is not int or not 1<=n<=12 or gap_ms not in (400,1000):
        raise ValueError("无效的剧情段长度。")
    return "clickSeq "+(f",W{gap_ms-42},").join(["+A,W42,-A"]*n)


def blink_count(frame):
    if (frame.ptr!=0x0807C399 or int.from_bytes(frame.s.tasks[8:10],"little")!=3 or
            int.from_bytes(frame.s.tasks[80:84],"little")!=0x0807CB65):
        return None
    counter,hidden,period=struct.unpack_from("<3H",frame.s.tasks,88)
    if hidden not in (0,1) or period not in (30,60) or counter>=(30 if hidden else 60):
        return None
    return counter+60*hidden


class Cold(Session):
    """Check each scene between short, precomposed batches. Never enable fast polling."""
    def sample(self):
        if not getattr(self,"tracing_result",False):return super().sample()
        f,_=self.sample_at()
        return f.s

    def describe_phase(self, vb, data):
        return phase_sample(vb, data)

    def sample_at(self,when=0):
        self.pause(max(0,when-time.perf_counter()))
        for attempt in range(3):
            begin=time.perf_counter()
            raw=self.link.read((self.clock,16),(self.game.task,96),(TRAINER,2),
                               *phase_parts(self.clock,self.game.rng))
            end=time.perf_counter()
            if end-begin<.039:break
            self.pause(.12)
        else:raise StopTest("读取帧时 USB 延迟过大。")
        vb=struct.unpack_from("<I",raw)[0]
        keys,new=struct.unpack_from("<HH",raw,8)
        self.repeat=struct.unpack_from("<H",raw,14)[0]
        f=soft.Frame(Sample(vb,int.from_bytes(raw[112:114],"little"),raw[16:112]),new,keys)
        if hasattr(self,"timeline"):
            rng=struct.unpack_from("<I",raw,114)[0] if raw[:4]==raw[-4:] else None
            self.timeline.append(dict(vb=vb,task=f"{f.ptr:08X}",keys=new,held=keys,event=f.event,rng=rng,
                                      rtt=round((end-begin)*1000,2),attempt=attempt+1,
                                      repeat=self.repeat,consistent=raw[:4]==raw[-4:],
                                      sound=self.describe_phase(vb,raw[114:])))
        return f,(begin+end)/2

    def schedule(self,vb,lead=.35):
        f,mark=self.last
        target=mark+(vb-f.vb)/FPS
        if target<time.perf_counter():raise StopTest("已错过下一阶段。")
        self.pause(max(0,target-time.perf_counter()-lead))
        self.guard()
        self.pause(.115)
        f,mark=self.sample_at()
        self.last=f,mark
        if not f.held and soft.on_menu(f,0) and vb-f.vb<5:
            raise RouteTiming(f"主菜单仍在 CONTINUE，已错过计划时点 {vb}。")
        if f.held or not 5<=vb-f.vb<=42:raise StopTest(f"阶段时点偏离或按键未松开 {vb} / {f.vb} / {f.held:04X}")
        if getattr(self,"timeline",None):self.timeline[-1]["scheduled"]=vb
        return f,mark+(vb-f.vb)/FPS

    def issue(self,command,when,lasting):
        self.pause(max(0,when-time.perf_counter()-.023))
        self.pause(max(0,when-time.perf_counter()))
        if time.perf_counter()-when>.010:raise StopTest("错过发键时点。")
        self.link.control=True
        sent=time.perf_counter()
        self.link._request(command)
        if getattr(self,"timeline",None):
            self.timeline[-1].update(command=command,late_ms=round(1000*(sent-when),3),
                                     send_ms=round(1000*(time.perf_counter()-sent),3))
        self.not_before=time.perf_counter()+lasting+.11

    def identify_cold(self):
        self.identify()
        if self.title!=soft.EN_FR or self.plugin!="2.42":
            raise StopTest("冷启动仅验证英文火红和 USB 2.42。")
        self.clock=self.game.vb
        self.pause(.13)

    def title_press(self,row,adjust):
        f,mark=self.sample_at()
        if not 0<f.vb<1300 or f.ptr not in soft.INTRO:
            raise StopTest("请在关闭并重新启动游戏后的前 15 秒内开始，保留完整片头。")
        self.report(f"片头 {f.vb} 帧，保持默认 USB 设置。")
        self.pause((1694-f.vb)/FPS)
        for _ in range(10):
            f,mark=self.sample_at()
            if blink_count(f) is not None:break
            self.pause(.205)
        else:raise StopTest("未找到标题闪烁起点。")
        self.guard()
        self.pause(.11)
        f,mark=self.sample_at()
        count=blink_count(f)
        if count is None or f.held or not 1719<=f.vb-count<=1731:
            raise StopTest("标题闪烁计数或启动方式不符。")
        delay=(row.index+adjust-count-1)/FPS
        if delay<.15 or delay>39:raise StopTest("本次已错过目标行或等待超限。")
        self.report(f"第 {row.index} 行，表内时间 {row.ms} ms，标题计数 {count}。")
        self.issue("clickSeq +A,W2100,-A",mark+delay,2.10)
        self.pause(3.55)
        self.guard()
        self.pause(.11)
        f,mark=self.sample_at()
        self.last=f,mark
        if not soft.on_menu(f,0) or f.held:raise StopTest("未确认普通旧档的主菜单，已停止。")
        ptr=int.from_bytes(self.link.read((self.game.rng+12,4)),"little")
        if not 0x02020000<=ptr<=0x0203fff0 or ptr&3:raise StopTest("无法复核游戏设置。")
        opts=self.link.read((TRAINER+ptr-0x02020000+0x13,3))
        if opts[2]&1 or opts[0]&3:
            raise StopTest("本组仅适用 MONO 和 HELP。没有改变游戏设置。")
        self.report(f"目标 seed {row.seed:04X}    实机 {f.s.word:04X}")
        return f.s.word

    def once(self,when,label,mask,event=0):
        # The script is already on the controller. A single time-stamped
        # observation replaces per-frame polling. A missed pulse stays unknown.
        f,mark=self.sample_at(when+.026)
        obs=self.timeline[-1]
        first=observed_press(f.vb,f.keys,f.held,mask,self.repeat,16 if event else 40) if obs['consistent'] else None
        event_confirmed=not event or f.event==event
        if event and f.ptr!=soft.KEYBOARD:first=None
        inferred=first is not None and first!=f.vb
        obs.update(label=label,observed=first,inferred=inferred,event_confirmed=event_confirmed,
                   after_ms=round((mark-when)*1000,2))
        self.report(f"{label}   {first if first is not None else '未捕获'}"+("（按持续帧推算）" if inferred else ""))
        return first

    def keyboard(self,finish,watch):
        cmd=program((round(90*1000/FPS),int(130*1000/FPS),finish))
        if watch:cmd=cmd.replace("clickSeq ","clickSeq W100,")
        return cmd,100 if watch else 0,watch,42

    def track_wait(self,deadline,ptr,word,stage=None):
        """Keep long pauses cancellable. Check the GBA clock about once per 15 seconds."""
        while deadline-self.last[0].vb>1200:
            last,mark=self.last
            self.pause(max(0,mark+15-time.perf_counter()))
            self.guard()
            self.pause(.115)
            f,now=self.sample_at()
            if (not 750<=f.vb-last.vb<=1030 or f.held or f.ptr!=ptr or f.s.word!=word or
                    stage is not None and f.s.stage!=stage):
                raise StopTest("等待期间帧计数、按键或画面发生变化。未继续发键。")
            self.last=f,now

    def play_name(self,when,entry_vb,observed,f2,watch,marks,player="A"):
        player=switch_name.check(player)
        if f2<switch_name.minimum(player):
            raise ValueError(f"主角名 {player} 至少需要 F2 {switch_name.minimum(player)} 帧。")
        finish=round(f2*1000/FPS)
        end=when+finish/1000
        split=finish>SINGLE_MS or player!="A"
        if player=="A" and not split:
            cmd,lead_ms,observe,hold_ms=self.keyboard(finish,watch)
            self.issue(cmd,when-lead_ms/1000,(finish+hold_ms+lead_ms)/1000)
            if observe:
                for frame,label,key,event in [(0,"进取名",1,0),(90,"首字",1,5),(130,"START",8,9)]:
                    ms=frame*1000/FPS
                    marks.append(self.once(when+ms/1000,label,key,event))
        else:
            chunks=switch_name.script(player)
            route=tuple(pair for chunk in chunks for pair in chunk.events)
            first_letter=next(frame for frame,key in route[1:] if key=="A")
            start_frame=route[-1][0]
            watched=((0,"进取名",1,0),(first_letter,"首字",1,5),(start_frame,"START",8,9))
            for chunk in chunks:
                command,duration=chunk.command()
                self.issue(command,when+chunk.start/FPS-.1,duration)
                if watch:
                    for frame,label,key,event in watched:
                        if any(item[0]==frame for item in chunk.events):
                            marks.append(self.once(when+frame/FPS,label,key,event))
            self.pause(max(0,when+start_frame/FPS+switch_name.HOLD/1000+.12-time.perf_counter()))
            self.report(f"已输入主角名 {player}，结束 A 按目标帧 {entry_vb+f2} 单独定时。")
            self.track_wait(entry_vb+f2,soft.KEYBOARD,observed,"结束列")
            f,end=self.schedule(entry_vb+f2)
            if f.ptr!=soft.KEYBOARD or f.s.stage!="结束列" or f.s.word!=observed:
                raise StopTest("结束前未核对到原取名界面的结束列。已停下，未按 A。")
            self.issue("clickSeq W100,+A,W42,-A",end-.1,.142)
        if watch:marks.append(self.once(end,"结束 A",1,5))
        self.pause(max(0,end+.81-time.perf_counter()))
        return split

    def check_gender(self,gender):
        ptr=int.from_bytes(self.link.read((self.game.rng+12,4)),"little")
        if not 0x02020000<=ptr<=0x0203FFF0 or ptr&3:
            raise StopTest("主角资料指针无效，未开始取名。")
        value=self.link.read((TRAINER+ptr-0x02020000+8,1))
        if value!=bytes([switch_name.gender_byte(gender)]):
            raise StopTest("剧情选择的主角性别和计划不符，未开始取名。")

    def to_name(self,row,observed,*,f1=2673,f2=587,watch=False,player="A",gender="male"):
        player=switch_name.check(player)
        female=switch_name.check_gender(gender)=="female"
        if observed!=row.seed:raise StopTest("seed 不符，不进入新游戏。")
        if not allowed(f1,f2):
            raise ValueError(f"本工具的执行范围为 F1 {MIN_F1}–{MAX_F1}，F2 {MIN_F2}–{MAX_F2}。")
        if f2<switch_name.minimum(player):
            raise ValueError(f"主角名 {player} 至少需要 F2 {switch_name.minimum(player)} 帧。")
        start=2240+row.index-106
        planned_base=start+481
        def check(ok,stage,frame):
            if not ok:raise StopTest(f"{stage}未通过核对，帧 {frame.vb}，任务 {frame.ptr:08X}。")
        f,at=self.schedule(start-60,lead=.61)
        check(soft.on_menu(f,0) and f.s.word==observed,"主菜单",f)
        self.issue("clickSeq +DDOWN,W42,-DDOWN",at,.042)
        f,at=self.schedule(start,lead=.54)
        check(soft.on_menu(f,1) and f.s.word==observed,"新游戏光标",f)
        marks=[]
        if watch:
            self.issue("clickSeq W100,+A,W42,-A",at-.10,.142)
            marks.append(self.once(at,"新游戏",1))
        else:self.issue("clickSeq +A,W42,-A",at,.042)
        f,at=self.schedule(start+60)
        check(0x08132A00<=f.ptr<=soft.PAGE,"说明首页",f)
        self.report(f"新游戏 A 的计划发送帧 {start}，说明页分两段播放。")
        self.issue(pulse_train(4,1000),at,3.042)
        f,at=self.schedule(start+300)
        check(0x08132A00<=f.ptr<=soft.PAGE,"说明中页",f)
        self.issue(pulse_train(4,1000),at,3.042)
        if watch:marks.append(self.once(at+3,"说明末页",1))
        k=0
        down_at=None
        while k<52:
            target=planned_base+47+k*24
            f,at=self.schedule(target,lead=.345 if k<44 else .315)
            if k==0 and f.ptr==soft.PAGE and target-f.vb>=9:
                f,mark=self.sample_at(at-.095)
                if f.held or not 3<=target-f.vb<=10:
                    raise StopTest("说明末页复核时点已错过，未按剧情键。")
                self.last=f,mark
                self.timeline[-1]["scheduled"]=target
                at=mark+(target-f.vb)/FPS
            if k==0 and f.ptr==soft.PAGE and f.s.word==observed and not f.held:
                raise RouteTiming("本轮仍在说明末页。")
            if f.ptr==soft.PROMPT:break
            check(0x08133229<=f.ptr<soft.PROMPT,"剧情",f)
            count=8 if k<40 else 4 if k==40 else 1
            # Do not choose a gender by assuming a fixed dialogue length.
            # The English task at 0x08133AA1 accepts BOY / GIRL input.
            if female and k>=40:
                count=1
                if f.ptr==0x08133AA1 and down_at is None:
                    self.issue("clickSeq +DDOWN,W42,-DDOWN",at,.042)
                    down_at=k
                    self.report(f"性别菜单第 {k+1} 次操作按下，下一次按 A。")
                    k+=1
                    continue
            self.issue(pulse_train(count,400),at,.4*(count-1)+.042)
            k+=count
        else:raise StopTest("未到达主角取名提示。")
        if female and down_at is None:raise StopTest("未捕获性别菜单，已在取名前停止。")
        self.check_gender(gender)
        self.report(f"已核对取名提示和性别 {switch_name.GENDERS[gender]}，剧情段共操作 {k} 次。")
        if getattr(self,"on_prompt",None):self.on_prompt(k,self.timeline)
        self.track_wait(planned_base+f1-1,soft.PROMPT,observed)
        f,when=self.schedule(planned_base+f1-1)
        check(f.ptr==soft.PROMPT and f.s.word==observed,"进取名",f)
        if getattr(self,"timeline",None):
            snap=self.timeline[-1]["sound"]
            if snap:self.report(f"取名前 {f.vb} 帧    BGM 基准 {snap['beat_origin']}    扫描线 {snap['before']}–{snap['after']}")
        before=self.link.read_calls
        initial_samples=len(self.timeline)
        split=self.play_name(when,planned_base+f1-1,observed,f2,watch,marks,player)
        retries=sum(max(0,p.get("attempt",1)-1) for p in self.timeline[initial_samples:])
        silent=self.link.read_calls-before
        confirm_at=len(self.timeline)
        self.tracing_result=True
        try:
            tid=self.confirm_result(soft.KEYBOARD,expected_name=player,expected_gender=gender)
        finally:self.tracing_result=False
        offsets=[]
        for snap in self.timeline[confirm_at:]:
            steps=game_steps(tid,snap.get("rng"),500)
            if steps is not None:
                offsets.append(2*snap["vb"]-steps)
        if offsets:self.report(f"确认框进度参照 {offsets}")
        self.report(f"取名段 USB 读取 {silent} 次    实机 TID {tid:05d}")
        actual=None
        inferred=any(p.get('inferred') for p in self.timeline)
        spans=observed_spans(marks)
        if spans:
            status="含持续计数推算" if inferred else "直接按键读数"
            nums=" / ".join("—" if v is None else str(v) for v in spans)
            self.report(f"F1 / 首字 / START / F2    {nums}    {status}")
        if watch and all(marks[1:]) and not inferred and all(p.get("event_confirmed",True) for p in self.timeline):
            actual=spans
        return dict(planned_base=planned_base,planned_f0=start,planned_f1=f1,planned_f2=f2,
                    story_presses=k,keyboard_reads=silent,keyboard_retries=retries,player=player,
                    gender=gender,gender_down_at=down_at,identity_verified=True,
                    tid=f"{tid:05d}",actual_frames=actual,observations=marks,
                    result_offsets=offsets,inferred=inferred,observed_spans=spans,watch=watch,split=split)

    def finish_script(self):
        remaining=getattr(self,"not_before",0)-time.perf_counter()
        if remaining>0:time.sleep(remaining)

def run(seed, *, path=None, auto=False, attempts=1, adjust=4, name=False, target=None, index=None,
        f1=2673, f2=587, watch=False, locked=False, match_phase=False, report=print, notify=None, stop=None, connector=get_usb):
    from experiments.switch_home import relaunch
    if target is not None:target=as_id(target)
    if type(attempts)!=int or not 1<=attempts<=12 or (not auto and attempts!=1):
        raise ValueError("手动启动每次只运行一轮，自动启动最多十二轮。")
    if type(adjust) not in (int,float) or not -8<=adjust<=8 or (adjust*2)%1:
        raise ValueError("行校正范围为 −8 到 +8，步长为半帧。")
    if not allowed(f1,f2):raise ValueError("请检查计划的 F1 和 F2。")
    path=path or locate_table()
    if not path:raise ValueError("请选择本地 Ten Lines 的 fr_eng_nx.bin。")
    rows=find_seed(path,seed)
    row=choose_row(rows,index)
    table=read_nx(path)["mono_h_a"]
    dest=output_path("coldtid",".jsonl")
    report(str(dest))
    # Freeze the reference set for the entire task. A retry is never trained on its own outcome.
    prior=list(history(dest.parent,watch=watch,with_adjust=True).values()) if name else []
    phase_prior=list(switch_phase.history(dest.parent).values()) if name else []
    signatures=switch_phase.target_signatures(phase_prior,seed,row.index,f1,f2,watch,target) if match_phase else set()
    if match_phase and (target is None or not signatures or not auto or not name):
        raise ValueError("筛选需要自动重开和带有目标 TID 的同路线声音记录。")
    with connector() as link,dest.open("x",encoding="utf8") as log, \
            dest.with_suffix(".plans.ndjson").open("x",encoding="utf8") as plans:
        t=Cold(link,report=report,stop=stop)
        t.recovery_seed=seed
        if match_phase:t.skipped_prompt_word=seed
        for n in range(1,attempts+1):
            t.timeline=[]
            before=link.read_calls
            e=dict(round=n,mode="cold_switch",index=row.index,ms=row.ms,target_seed=seed,
                   adjust=adjust,target=target,auto=auto,locked=locked,match_phase=match_phase)
            if match_phase:e.update(accepted_signatures=sorted(signatures))
            if name:
                e.update(planned_f1=f1,planned_f2=f2,watch=watch,**forecast(prior,row,f1,f2,adjust))
                report(describe_forecast(e))
            plans.write(json.dumps(e,ensure_ascii=False)+"\n")
            plans.flush()
            def on_prompt(k,timeline):
                info=switch_phase.predict(phase_prior,e,k,timeline)
                e.update(info)
                snap=dict(round=n,story_presses=k,pre_entry=timeline[-1]["vb"],**info)
                with dest.with_suffix(".phase.ndjson").open("a",encoding="utf8") as ref:
                    ref.write(json.dumps(snap,ensure_ascii=False)+"\n")
                if info["phase_estimate"]:
                    tag="同条件交叉" if info.get("phase_method")=="cross" else "同条件实测"
                    report(f"取名前匹配剧情和声音计数，{tag}预测 {info['phase_estimate']}。")
                else:report("取名前的剧情和声音计数没有唯一候选。")
                if match_phase and (k,*(info["signature"] or [])) not in signatures:
                    e.update(skipped_phase=True,story_presses=k)
                    t.skipped_prompt_word=seed
                    raise SkipPhase
            t.on_prompt=on_prompt
            try:
                if auto:
                    t.identify_cold()
                    f,_=t.sample_at()
                    if (target is not None and name and f.ptr==soft.KEYBOARD and
                            f.s.stage=="名字确认" and t.confirm_result(soft.KEYBOARD)==target):
                        e.update(already_at_target=True,current_tid=f"{target:05d}")
                        report(f"确认框已是目标 {target:05d}，不再重开。")
                        return True
                    relaunch(t)
                t.identify_cold()
                actual=t.title_press(row,adjust)
                e.update(seed=actual,seed_hit=actual==seed)
                if actual==seed:
                    if name:
                        e.update(t.to_name(row,actual,f1=f1,f2=f2,watch=watch))
                        if e.get("phase_estimate") is not None:
                            e["phase_hit"]=e["tid"]==e["phase_estimate"]
                            report("条件预测命中。" if e["phase_hit"] else f"条件预测 {e['phase_estimate']}，实际 {e['tid']}。")
                        if e["estimate"] is not None:
                            e["prediction_hit"]=e["tid"]==e["estimate"]
                            report("事前预测命中。" if e["prediction_hit"] else
                                   f"事前预测 {e['estimate']}，实际 {e['tid']}。")
                else:
                    refs=sorted((a.index for a in table if a.seed==actual),key=lambda j:abs(j-row.index))
                    if refs and abs(refs[0]-row.index)<=3:
                        error=refs[0]-row.index
                        e.update(observed_row=refs[0],row_error=error)
                        if not locked:adjust=max(-8,min(8,adjust-error))
                        report(f"实机对应第 {refs[0]} 行，下一轮{'固定' if locked else '建议'}校正 {adjust:+g}。")
                    else:report("实机 seed 在附近行未找到，保留原校正。")
            except SkipPhase:
                report("剧情或声音基准与目标记录不同，跳过本次取名。")
            except (StopTest,KeyboardInterrupt,OSError,ValueError) as exc:
                e.update(error=str(exc) or "已取消")
                raise
            finally:
                t.finish_script()
                e.update(reads=link.read_calls-before)
                if t.timeline:e.update(timeline=t.timeline)
                log.write(json.dumps(e,ensure_ascii=False)+"\n")
                log.flush()
            if notify:notify(e)
            report(f"第 {n} 轮共读取游戏数据 {e['reads']} 次。")
            if e.get("seed_hit") and not e.get("skipped_phase") and (not name or target is None or int(e["tid"])==target):
                return True
            if n==attempts and e.get("skipped_phase"):
                report("停在取名提示。要继续筛选，可保持同一 seed 和筛选模式再运行。")
            if n<attempts:t.pause(1.5)
    return False

def history(folder=DATA,profile=Path(__file__).resolve().parents[1]/"profiles"/"cold-us.json",*,watch=False,with_adjust=False):
    """Keep silent and sampled runs distinct, even when the planned timings match."""
    samples={}
    if profile and profile.is_file():
        for name,n,seed,idx,f1,f2,value,*flags in json.loads(profile.read_text(encoding="utf8")):
            if bool(flags and flags[0])!=watch:continue
            adj=flags[1] if len(flags)>1 else None
            samples[name,n]=(seed,idx,f1,f2,as_id(value))+((adj,) if with_adjust else ())
    if folder:
        for p in sorted(folder.glob("coldtid-*.jsonl")):
            for n,line in enumerate(p.read_bytes().splitlines(),1):
                try:
                    e=json.loads(line)
                    if (e.get("mode")!="cold_switch" or "tid" not in e or e.get("error")
                            or e["target_seed"]!=e["seed"] or e.get("watch",False)!=watch
                            or not valid_traffic(e)
                            or e["planned_base"]!=2721+e["index"]-106):continue
                    data=e["seed"],e["index"],e["planned_f1"],e["planned_f2"],as_id(e["tid"])
                    samples[p.name,n]=data+((e.get("adjust"),) if with_adjust else ())
                except (ValueError,AttributeError,KeyError,TypeError):
                    continue
    return samples


def save_history(dest,folder=DATA):
    rows=[[name,n,*point[:-1],watch,point[-1]] for watch in (False,True)
          for (name,n),point in history(folder,None,watch=watch,with_adjust=True).items()]
    dest.write_text(json.dumps(rows,indent=1)+"\n",encoding="utf8")
    return len(rows)

def main():
    p=argparse.ArgumentParser(description="英文火红 Ten Lines 低频冷启动。默认仅离线查表。")
    p.add_argument("seed",type=seed_number)
    p.add_argument("--table",type=Path)
    p.add_argument("--run",action="store_true")
    p.add_argument("--auto",action="store_true",help="本机已绑定的主机界面，关闭游戏会放弃未保存进度")
    p.add_argument("--name",action="store_true")
    p.add_argument("--grid",action="store_true",help="锁定校正，按 8 帧间隔采集四个时点。总重开次数由 --attempts 限制。")
    p.add_argument("--watch",action="store_true",help="只在六个按键附近各读一次")
    p.add_argument("--tid",type=as_id)
    p.add_argument("--attempts",type=int,default=1)
    p.add_argument("--adjust",type=float,default=4)
    p.add_argument("--locked",action="store_true",help="即使相邻行偏移也固定校正值，用于对照")
    p.add_argument("--match-phase",action="store_true",help="仅在剧情和声音基准符合目标记录时执行取名")
    p.add_argument("--index",type=int,help="若同一 seed 出现多次，指定从零开始的表行")
    p.add_argument("--f1",type=int,default=2673)
    p.add_argument("--f2",type=int,default=587)
    a=p.parse_args()
    try:
        path=a.table or locate_table()
        if not path:raise ValueError("请用 --table 提供 Ten Lines 的 fr_eng_nx.bin。")
        prior=history(watch=a.watch,with_adjust=True).values()
        rows=find_seed(path,a.seed)
        if a.index is not None:rows=[choose_row(rows,a.index)]
        for r in rows:
            print(f"MONO / HELP / A   seed {r.seed:04X}   行 {r.index}   表内 {r.ms} ms")
            print(describe_forecast(forecast(prior,r,a.f1,a.f2,a.adjust)))
        if a.grid:
            if a.tid is not None or a.match_phase:raise ValueError("四组标定不能与按目标重试同时使用。")
            print("四组计划 F1/F2",rectangle(a.f1,a.f2))
            if a.run:
                return 0 if collect_grid(seed=a.seed,path=path,index=a.index,auto=a.auto,attempts=a.attempts,
                          adjust=a.adjust,f1=a.f1,f2=a.f2,watch=a.watch) else 1
        if not a.run:return 0
        return 0 if run(a.seed,path=path,auto=a.auto,attempts=a.attempts,adjust=a.adjust,index=a.index,locked=a.locked,
                       name=a.name or a.tid is not None,target=a.tid,f1=a.f1,f2=a.f2,watch=a.watch,match_phase=a.match_phase) else 1
    except (ValueError,StopTest,OSError,ImportError) as e:p.exit(2,str(e)+"\n")


if __name__=="__main__":raise SystemExit(main())

