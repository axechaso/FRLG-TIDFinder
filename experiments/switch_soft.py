"""English FireRed Switch, USB only. Repeat from in-game soft reset. No saving."""
from __future__ import annotations

import argparse
import csv
import json
import time
from dataclasses import dataclass
from switch_usb import Session, Sample, StopTest, get_usb, u32, TRAINER, output_path, as_id

EN_FR=0x0100554023408000
MENU=0x080101E5
CONTROLS=0x08132BAD
PAGE=0x08132FA5
PROMPT=0x08133C5D
KEYBOARD=0x080A29E1
INTRO=(0x0807AD59,0x080F01C5,0x0807C399,0x0807D555)
STARTS=(*INTRO,MENU,CONTROLS,PAGE,PROMPT,0x08133229,0x081332BD,0x0813337D,0x08133441,
        0x081334E9,0x08133575,0x08133649,0x081336ED,0x08133765,0x08133875,
        0x081338BD,0x08133985,0x08133AA1,0x08133B9D)
RESET="clickSeq +PLUS,+MINUS,+B,+A,W120,-A,-B,-MINUS,-PLUS"
KEYS={"A":1,"PLUS":8,"MINUS":4,"DDOWN":128}
CASES={"0":(),"1":(180,),"1b":(181,),"2":(180,230),"3":(180,230,280)}
BASE=1080
F1=2673
F2=587

@dataclass(frozen=True)
class Frame:
    s: Sample
    keys: int
    held: int

    @property
    def vb(self):
        return self.s.vb

    @property
    def ptr(self):
        return self.s.pointer

    @property
    def event(self):
        return int.from_bytes(self.s.tasks[10:12],"little")

def on_menu(t, cursor):
    return t.ptr==MENU and t.s.tasks[8:12]==bytes((1,0,cursor,0))

class Trial(Session):
    adaptive=False
    shift=.007
    story_started=False
    title_offset=0
    menu_at=540

    def input_seen(self, label, sample):
        """Optional observer used by the USB timing experiment."""

    def before_finish(self, entry, finish):
        """Optional observer, after the last keyboard change."""

    def dispatch(self,key,label):
        self.link._request("clickSeq "+key)

    def choose_new_game(self):
        self.push(self.menu_at,lambda x:on_menu(x,0),"DDOWN",label="新游戏光标")
        self.push(600,lambda x:on_menu(x,1),label="新游戏")

    def intro_schedule(self):
        offset=self.title_offset
        if (type(offset)!=int or not 0<=offset<=12 or self.menu_at not in (540,564)
                or (offset and self.menu_at!=564)):
            raise ValueError("标题时序与菜单时点不匹配。")
        return (180,240,300,360+offset,420+offset,480+offset)

    def before_entry(self,base,f1):
        """Optional game state observation before the naming screen."""

    def frame(self):
        self.pause()
        data=self.link.read((self.clock,12),(self.game.task,96),(TRAINER,2))
        return Frame(Sample(u32(data),int.from_bytes(data[108:110],"little"),data[12:108]),
                     int.from_bytes(data[10:12],"little"),int.from_bytes(data[8:10],"little"))

    def wait_until(self, vb, *, max_late=4):
        self.guard()
        f=self.frame()
        deadline=time.monotonic()+max(0,vb-f.vb)/46+1.5
        while f.vb<vb:
            if time.monotonic()>deadline:
                raise StopTest("帧计数停滞或意外重置。")
            self.pause(max(.0004,min(.12,(vb-f.vb-1)/65)))
            newer=self.frame()
            if newer.vb<f.vb: raise StopTest("等待按键时意外复位。")
            f=newer
        if f.vb>vb+max_late:
            raise StopTest(f"错过计划帧 {vb}，当前 {f.vb}。")
        return f

    def push(self, vb, match, key="A", *, label="", event=0, required=True):
        # Dispatch one frame ahead, then require the game's input event.
        # The measured input (not the dispatch) defines F1 and F2.
        adjust=self.adaptive and self.story_started
        f=self.wait_until(vb-int(bool(adjust)))
        if label=="新游戏光标":self.initial_seed=f.s.word
        if not match(f) or f.held:
            raise StopTest(f"{label or key} 前状态异常，帧 {f.vb}，任务 {f.ptr:08X}，数据 {f.s.tasks[4:16].hex()}。")
        self.pause(self.shift if adjust and f.vb==vb-1 else 0)
        self.link.control=True
        self.dispatch(key,label)
        deadline=time.monotonic()+.14
        seen=None
        while time.monotonic()<deadline:
            r=self.frame()
            if r.keys==KEYS[key] and (not event or r.event==event):
                seen=r.vb
                break
            if r.vb>f.vb+5: break
        self.trace.append((label or key,vb,f.vb,seen))
        if adjust and f.vb==vb-1 and seen is not None:
            error=seen-(vb+1)
            self.shift=min(.014,max(.001,self.shift-.0015*error))
        if label:
            self.report(f"{label}   发送前读数 {f.vb}   游戏新按键 {seen}")
        if required and seen is None:
            raise StopTest(f"{label or key} 缺少游戏输入事件，本轮不纳入对照。")
        if seen is not None:
            self.input_seen(label or key,r)
        return seen

    def reset(self):
        self.guard()
        entry=self.frame()
        if entry.ptr not in STARTS and not (
                entry.ptr==KEYBOARD and entry.s.stage in ("名字确认","取名键盘")):
            raise StopTest(f"请先到英文火红主菜单或主角取名页。当前任务 {entry.ptr:08X}。")
        if (entry.held==0x200 and entry.ptr==KEYBOARD and entry.s.stage=="名字确认"
                and self.title==EN_FR and self.plugin=="2.42"):
            # An idle 2.42 connection can expose a persistent L after the
            # virtual controller detaches. Only send a release, never press.
            self.pause(.35)
            fresh=self.frame()
            if (fresh.held==0x200 and fresh.ptr==entry.ptr and fresh.s.stage==entry.s.stage
                    and fresh.s.word==entry.s.word and self.confirm_result(KEYBOARD)==entry.s.word):
                self.link.control=True
                self.link._request("release L")
                self.pause(.95)
                for _ in range(3):
                    check=self.frame()
                    if (check.held or check.ptr!=entry.ptr or check.s.stage!=entry.s.stage
                            or check.s.word!=entry.s.word):
                        raise StopTest("确认框或手柄状态变化，未复位。")
                    self.pause(.10)
                entry=check
                self.report("已重新接入虚拟手柄，确认框未变，连续三次检测到松键。")
        if entry.held: raise StopTest("请松开按键。")
        self.link.control=True
        self.link._request(RESET)
        self.pause(.55)
        self.guard()
        f=self.frame()
        if not 0<f.vb<48 or f.ptr!=INTRO[0] or f.vb>=entry.vb:
            raise StopTest(f"没有确认软复位，当前 {f.vb}，任务 {f.ptr:08X}。")
        self.report(f"软复位已确认   {entry.vb} → {f.vb}")
        return f.vb

    def story(self, f1=F1):
        self.story_started=False
        self.pages=[]
        for n in self.intro_schedule():
            self.push(n,lambda x:x.ptr in INTRO,required=False)
        self.choose_new_game()
        for n in range(660,BASE+181,60):
            tapped=self.push(n,lambda x:0x08132A00<=x.ptr<=PAGE,required=False)
            fade=self.wait_until(n+5)
            self.pages.append([n,tapped,fade.vb,f"{fade.ptr:08X}",fade.s.tasks[38]])
            if fade.ptr==PAGE and 17<=fade.s.tasks[38]<=24:
                if tapped is None: raise StopTest("未捕获末页输入，不能确认 F1。")
                base=tapped
                self.report(f"末页淡出已确认   A 在 {base}   淡出计数 {fade.s.tasks[38]}")
                break
        else:
            raise StopTest("末页没有按预期淡出。")
        story_start=len(self.trace)
        self.story_started=True
        for n in range(base+47,base+f1-48,24):
            x=self.wait_until(n-4,max_late=16)
            if x.ptr==PROMPT: break
            if x.vb>=n and 0x08133229<=x.ptr<PROMPT and not x.held:
                self.report(f"对白检查晚到，跳过 {n} 的 A，不补发。")
                self.trace.append(("跳过对白",n,x.vb,None))
                continue
            self.push(n,lambda r:0x08133229<=r.ptr<PROMPT,required=False)
        if self.adaptive:
            measured=[s-v for _,v,_,s in self.trace[story_start:] if s is not None]
            self.report(f"剧情校准   ·   按计划接收 {measured.count(1)}/{len(measured)}   ·   提前一帧后等 {self.shift*1000:.1f} ms")
        return base

    def play(self,case):
        return self.execute(F1,F2,CASES[case],case=case)

    def execute(self,f1,f2,taps,*,case="search",letter_at=90,plus_at=130,after_story=None):
        validate_route(f1,f2,taps,letter_at,plus_at)
        self.trace=[]
        self.initial_seed=None
        start=self.reset()
        base=self.story(f1)
        if after_story is not None:
            f1,f2,taps,letter_at,plus_at=after_story(base)
            validate_route(f1,f2,taps,letter_at,plus_at)
        self.before_entry(base,f1)
        a=self.push(base+f1-1,lambda x:x.ptr==PROMPT,label="进取名 A")
        keyboard=lambda x:x.ptr==KEYBOARD and x.s.stage=="取名键盘"
        end=lambda x:x.ptr==KEYBOARD and x.s.stage=="结束列"
        letter=self.push(a+letter_at-1,keyboard,label="首字 A",event=5)
        plus=self.push(a+plus_at-1,keyboard,"PLUS",label="START",event=9)
        select=[]
        for tap in taps:
            k=self.push(a+tap-1,end,"MINUS",label="SELECT",event=8)
            select.append(k-a)
            if self.wait_until(k+6).s.stage!="切换键盘":
                raise StopTest("没有确认 SELECT 切换。")
        self.before_finish(a,a+f2)
        finish=self.push(a+f2-1,end,label="结束 A",event=5)
        value=self.confirm_result(KEYBOARD)
        matched=(a-base,finish-a,letter-a,plus-a,tuple(select))==(f1,f2,letter_at,plus_at,tuple(taps))
        row=dict(mode="soft_reset",plugin=self.plugin,title=f"{self.title:016X}",case=case,
                 requested_f1=f1,requested_f2=f2,requested_select=list(taps),
                 requested_letter=letter_at,requested_start=plus_at,
                 reset_probe=start,base=base,entry=a,confirm=finish,f1=a-base,f2=finish-a,
                 letter=letter-a,start=plus-a,select=select,tid=f"{value:05d}",
                 matched=matched,trace=self.trace)
        row["other_diffs"]=count_deviations(self.trace)
        row["adaptive"]=self.adaptive
        row["pages"]=self.pages
        row["initial_seed"]=self.initial_seed
        row["title_offset"]=self.title_offset
        row["menu_at"]=self.menu_at
        self.report(f"TID {value:05d}   F1 {a-base}   F2 {finish-a}   SELECT {select}   关键帧匹配 {matched}")
        return row

def validate_route(f1,f2,taps,letter=90,plus=130):
    if not isinstance(taps,(tuple,list)) or len(taps)>6 or any(
            type(i) is not int for i in (f1,f2,letter,plus,*taps)):
        raise ValueError("请使用整数帧和最多 6 次 SELECT。")
    if not 1400<=f1<=7200 or not 180<=f2<=7200:
        raise ValueError("英文火红 F1 支持 1400–7200，F2 支持 180–7200。")
    if not (85<=letter<=105 and 125<=plus<=150 and plus-letter>=30):
        raise ValueError("首字或 START 时点超出取名路线。")
    previous=plus
    for tap in taps:
        if tap-previous<45:
            raise ValueError("SELECT 与前一键须至少相隔 45 帧。")
        previous=tap
    if f2-previous<42:
        raise ValueError("确认前须留出至少 42 帧。")

def on_target(case,f1,f2,letter,start,select):
    return (f1,f2,letter,start,tuple(select))==(F1,F2,90,130,CASES[case])


def count_deviations(trace):
    # Compare non-SELECT inputs with the 1081/3754/4341 reference sequence.
    # No gMain key event was visible for the first skip at VBlank 180.
    # It is a dispatch-only checkpoint, exposed as such in the raw log.
    expected=[180, *range(241,1082,60), *range(1129,2210,24), 3754,3844,3884,4341]
    actual=[(issued if planned==180 and received is None else received)
            for key,planned,issued,received in trace if key!="SELECT"]
    return sum(a!=b for a,b in zip(expected,actual))+abs(len(expected)-len(actual))


def run(cases, target=None, *, report=None, stop=None, notify=None, connector=get_usb):
    if not 1<=len(cases)<=24 or any(c not in CASES for c in cases):
        raise ValueError("请用逗号分隔 0、1、1b、2、3，最多 24 轮。")
    report=report or (lambda msg:print(msg,flush=True))
    if target is not None: target=as_id(target)
    path=output_path("soft",".jsonl")
    report(str(path))
    fields=("round","mode","plugin","title","case","base","entry","confirm","f1","f2","letter","start","select","tid","matched","other_diffs")
    with path.open("x",encoding="utf8") as out, path.with_suffix(".csv").open(
            "x",encoding="utf-8-sig",newline="") as numbers, connector() as link:
        writer=csv.DictWriter(numbers,fieldnames=fields,extrasaction="ignore")
        writer.writeheader()
        session=Trial(link,stop=stop,report=report,notify=notify)
        state=session.calibrate(automatic=True)
        if session.title!=EN_FR or session.plugin not in ("2.42","FRLG-USB 1.0"):
            raise StopTest("此软复位路线限英文火红及匹配的 USB 插件。")
        if session.clock!=session.game.vb: raise StopTest("当前帧计数与实测布局不符。")
        if state.stage=="名字确认" and target is not None and session.confirm_result(KEYBOARD)==target:
            report("已命中，保留当前确认框。")
            return True
        for i,case in enumerate(cases):
            session.report(f"软复位对照 {i+1}/{len(cases)}  组 {case}")
            try:
                row=session.play(case)
            except (StopTest,KeyboardInterrupt) as e:
                out.write(json.dumps(dict(case=case,error=str(e) or "cancelled",trace=getattr(session,"trace",[])),ensure_ascii=False)+"\n")
                raise
            row["round"]=i+1
            out.write(json.dumps(row,ensure_ascii=False)+"\n")
            out.flush()
            writer.writerow(row)
            numbers.flush()
            session.notify(row)
            if target is not None and target==int(row["tid"]):
                report("已命中，停在主角名确认画面。")
                return True
            if i+1==len(cases): break
            session.pause(3.8)
    report("对照完成，停在主角名确认画面。")
    return False

if __name__=="__main__":
    p=argparse.ArgumentParser(description="每轮用 A+B+START+SELECT 软复位，放弃当前未保存进度。")
    p.add_argument("--cases",required=True)
    p.add_argument("--tid",type=as_id)
    opts=p.parse_args()
    try:
        run(opts.cases.split(","),opts.tid)
    except (StopTest,ValueError,OSError) as exc:
        p.exit(2,str(exc)+"\n")
