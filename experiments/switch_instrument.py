"""Measure input holds and two FRLG naming counters on the console."""
from __future__ import annotations

from collections import Counter
import time
import struct

from experiments import switch_soft as soft
from switch_usb import TRAINER, StopTest


# Verified on the English Switch game with the driver's two identifiers,
# its period, and the advancing BGM tempo accumulator. Relative to gRngValue.
SOUND_INFO=0x1DC0
BGM_PLAYER=0x3170

def phase_parts(vb,rng):
    return ((rng,4),(rng+SOUND_INFO,16),(rng+BGM_PLAYER,36),
            (vb+0x464,1),(vb+0xC6C,12),(vb,4))

def phase_sample(frame,data):
    """Extra fields of the existing USB snapshot. No PCM data is collected."""
    if len(data)!=73:return None
    snap=audio_fields(struct.pack("<I",frame)+data[4:56]+data[69:73])
    if not snap:return None
    after,intr,before,pcm=data[56],data[57],data[61],data[65]
    if not (intr==150 and 160<=before<228 and after<228 and 1<=pcm<=snap["period"]):
        return None
    return dict(**snap,song=struct.unpack_from("<I",data,20)[0],rng=struct.unpack_from("<I",data)[0],
                before=before,after=after,pcm=pcm,
                beat_origin=frame*snap["step"]-150*snap["clock"]-snap["counter"],
                c15_origin=(frame+snap["c15"])%15,pcm_origin=(frame+pcm)%snap["period"])


def audio_fields(data):
    """Two bounded m4a observations, accepted only within a single VBlank."""
    if len(data)!=60:return None
    frame,ident=struct.unpack_from("<II",data)
    end=struct.unpack_from("<I",data,56)[0]
    dma,channels,freq,c15,period=data[8],data[10],data[12],data[14],data[15]
    song,status=struct.unpack_from("<II",data,20)
    tracks=data[28]
    clock=struct.unpack_from("<I",data,32)[0]
    tempo,scale,step,counter=struct.unpack_from("<HHHH",data,48)
    if (frame!=end or ident not in (0x68736D53,0x68736D54) or not 0<channels<=12
            or not 0<freq<=12 or c15>14 or not 1<=period<=16 or dma>period
            or not 0x08000000<=song<0x0A000000 or not 1<=tracks<=16
            or status & 0x80000000 or not 0<tempo<=1024 or not 0<step<=1024 or counter>=150):
        return None
    return dict(frame=frame,clock=clock,step=step,counter=counter,period=period,dma=dma,c15=c15)


def count_phase(samples,late=()):
    # If a VBlank starts before the keyboard counters change, the first
    # reading belongs to the previous task tick. Two adjacent residues
    # describe that boundary. In a late-only sample use the current tick.
    def counts(rows):
        return Counter((k+c)%8 for k,c,d in rows if 0<=c<8 and d==c+1)
    later=counts(late)
    all_ticks=counts(samples)
    if sum(all_ticks.values())<6: return None
    if later:
        top,n=later.most_common(1)[0]
        if n>=6 and n*4>=3*len(late) and set(all_ticks)<={top,(top+1)%8}:
            return (top+2)%8
    if len(all_ticks)==2:
        for k in all_ticks:
            if (k+1)%8 in all_ticks:
                return (k+2)%8
    return None


class Instrument(soft.Trial):
    adaptive=True
    hold_finish=False
    expected_menu="ordinary"
    title_offset=0
    planned_f0=600
    quiet=False
    check_seed=None

    def seed_snapshot(self):
        self.guard()
        if self.plugin=="FRLG-USB 1.0":
            vb,seed=struct.unpack("<IH",self.link.read((self.clock,4),(TRAINER,2)))
            return [vb,seed,None]
        vb,seed,current=struct.unpack("<IHI",self.link.read(
            (self.clock,4),(TRAINER,2),(self.game.rng,4)))
        return [vb,seed,current]

    def sound_snapshot(self):
        if self.plugin!="2.42" or self.title!=soft.EN_FR or getattr(self,"audio_unavailable",False):return None
        # Use the Switch layout. The cartridge's relative offsets differ.
        for _ in range(3):
            self.pause(.002)
            snap=audio_fields(self.link.read((self.clock,4),(self.game.rng+SOUND_INFO,16),
                                              (self.game.rng+BGM_PLAYER,36),(self.clock,4)))
            if snap is not None:return snap
        self.audio_unavailable=True
        self.report("声音状态未通过核对，本批次不再读取音频计数。")
        return None

    def choose_new_game(self):
        later=getattr(self,"seed_control",False) or self.expected_menu=="empty"
        m=self.wait_until(550 if later else 526)
        if m.ptr!=soft.MENU:m=self.wait_until(558 if later else 534)
        self.menu_type="ordinary" if soft.on_menu(m,0) else (
            "empty" if m.ptr==soft.CONTROLS and m.s.tasks[4:8]==b"\x01\xfe\xff\x00" else
            "gift" if m.ptr==soft.MENU and m.s.tasks[8:12]==b"\x02\0\0\0" else "unknown")
        self.report(f"菜单布局 {self.menu_type}   任务 {m.ptr:08X}   数据 {m.s.tasks[8:12].hex()}")
        if self.menu_type!=self.expected_menu:
            raise StopTest("实际主菜单与计划存档类型不符，已停在菜单。")
        self.seed_menu=self.seed_snapshot()
        self.initial_seed=self.seed_menu[1]
        if self.seed_menu[1]!=m.s.word:
            raise StopTest("标题 seed 读数不稳定。")
        self.report(f"初始 seed {m.s.word:04X}    菜单帧 {m.vb}")
        if self.check_seed:
            self.check_seed(self.initial_seed)
        if self.menu_type=="ordinary":
            if self.test_f0:
                self.push(564,lambda x:soft.on_menu(x,0),"DDOWN",label="新游戏光标")
                self.wait_until(self.planned_f0-8)
                self.f0_probe=self.seed_snapshot()
                self.push(self.planned_f0,lambda x:soft.on_menu(x,1),label="新游戏")
            else:
                super().choose_new_game()
        elif self.menu_type=="empty":
            # The no-save route goes straight to the first controls page.
            # No cursor move and no A at 600. Resume with the same A at 660.
            self.report("无旧档，已自动进入操作说明，跳过主菜单按键。")
        else:
            raise StopTest("主菜单未识别。")

    def before_entry(self,base,f1):
        self.wait_until(base+f1-26)
        self.reads_start=getattr(self.link,"read_calls",0)
        self.seed_before=self.seed_snapshot()
        self.audio_entry=self.sound_snapshot()

    def dispatch(self,key,label):
        if key=="A" and label=="结束 A" and self.hold_finish:
            # Controller-side release even if the PC disconnects. Do not send
            # another A at the subsequent YES/NO prompt.
            self.link._request("clickSeq +A,W210,-A")
        else:
            super().dispatch(key,label)

    def input_seen(self,label,sample):
        self.stages.append([label,sample.vb,f"{sample.ptr:08X}",sample.s.word])
        start=sample.vb
        code=sample.keys
        current=sample
        final=None
        last=start
        # A release is bounded between the last sample with the key down
        # and the first subsequent sample with the key up.
        long=label=="结束 A" and self.hold_finish
        deadline=time.monotonic()+(.33 if long else .13 if self.story_started else .042)
        while current.vb-start<(18 if long else 7) and time.monotonic()<deadline:
            if not current.held & code:
                final=current.vb
                break
            last=current.vb
            self.pause(.002)
            current=self.frame()
            if current.vb<start: raise StopTest("按键观测时帧号回退。")
        self.holds.append([label,start,code,last-start,None if final is None else final-start])
        if long and final is None:
            raise StopTest("未能确认长按已释放，已停止后续按键。")

    def before_finish(self,entry,finish):
        baseline=getattr(self.link,"read_calls",0)
        begin=time.monotonic()
        if self.quiet:
            # Receive START first. Leave the keyboard alone for most of the
            # wait. Both arms resume the same controls at finish minus 46.
            gap=finish-self.trace[-1][3]
            if gap<180:raise StopTest("低频对照需要更长的键盘等待。")
            self.pause((gap-70)/65)
            self.wait_until(finish-46)
            self.audio_finish=self.sound_snapshot()
        else:
            self.observe_keyboard(entry,finish)
        self.idle_reads=getattr(self.link,"read_calls",0)-baseline
        self.idle_ms=round(1000*(time.monotonic()-begin),1)
        if self.load_study:self.report(f"键盘等待 {self.idle_ms} ms  USB 读取 {self.idle_reads} 次")

    def observe_keyboard(self,entry,finish):
        if self.plugin=="FRLG-USB 1.0":return
        # 02020A20 and 02020802 are the two counters used by the English
        # mGBA measurements. Do not assume the same data layout on Switch.
        # Only retain small values consistent with a keyboard counter.
        first=max(self.trace[-1][3]+70,entry+340)
        if first+25>=finish: return
        self.wait_until(first-2)
        deadline=time.monotonic()+.64
        seen={}
        recent={}
        while len(seen)<15 and time.monotonic()<deadline:
            a,c,d,b=struct.unpack("<IHHI",self.link.read((self.clock,4),(TRAINER+0xa20,2),
                                                         (TRAINER+0x802,2),(self.clock,4)))
            if b>=finish-15: break
            if a==b and a>=first:
                sample=[a-entry,c if c<=32 else -1,d if d<=32 else -1]
                if a not in seen: seen[a]=sample
                else: recent[a]=sample
            self.pause(.0007)
        self.counters=list(seen.values())
        self.late=list(recent.values())
        self.phase=count_phase(self.counters,self.late)
        self.report(f"取名计数样本 {len(seen)}    候选相位 {self.phase}")
        if finish-first>=108:
            self.wait_until(finish-46)
            self.audio_finish=self.sound_snapshot()
            if self.audio_entry and self.audio_finish:
                self.report(f"背景音乐计数 {self.audio_entry['clock']} → {self.audio_finish['clock']}")

    def execute(self,*args,**kwargs):
        self.load_study=kwargs.get("case")=="load"
        if self.quiet and not self.load_study:raise ValueError("低频模式只能用于负载对照。")
        self.test_f0=kwargs.get("case")=="frame0"
        if self.test_f0 and (self.expected_menu!="ordinary" or self.planned_f0 not in (596,598,600,602,604)):
            raise ValueError("新游戏时点对照仅适用于普通存档，发送帧须在预设范围内。")
        self.seed_control=kwargs.get("case")=="seed" or self.test_f0
        if kwargs.get("case","search")!="search":
            self.menu_at=564 if self.seed_control or self.title_offset else 540
        self.holds=[]
        self.stages=[]
        self.seed_menu=self.seed_before=None
        self.audio_entry=self.audio_finish=None
        self.counters=[]
        self.late=[]
        self.phase=None
        self.shift_initial=self.shift
        self.story_started=False
        before=self.frame()
        row=super().execute(*args,**kwargs)
        row.update(idle_reads=self.idle_reads,idle_ms=self.idle_ms,quiet=self.quiet,
                   name_reads=getattr(self.link,"read_calls",0)-self.reads_start)
        if self.test_f0:
            row.update(f0_probe=self.f0_probe,planned_f0=self.planned_f0,
                       actual_f0=next(t[3] for t in self.trace if t[0]=="新游戏"))
        if self.menu_type=="empty":
            row["mode"]="empty_soft"
        row.update(menu=self.menu_type,seed_menu=self.seed_menu,seed_before=self.seed_before,
                   audio_entry=self.audio_entry,audio_finish=self.audio_finish,
                   title_offset=self.title_offset,stages=self.stages,
                   short_wait="sleep",
                   pre_reset_vb=before.vb,holds=self.holds,counters=self.counters,late=self.late,phase=self.phase,
                   confirm_hold_ms=210 if self.hold_finish else 0,
                   initial_shift_ms=round(self.shift_initial*1000,2),shift_ms=round(self.shift*1000,2))
        return row
