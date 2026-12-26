"""USB 2.42 test. One bounded controller sequence from the naming prompt."""
import argparse
import json
import time

from experiments import switch_soft as soft
from experiments.switch_instrument import Instrument
from switch_usb import StopTest, DATA, get_usb, output_path

# Bounds on the desktop controller, not a game limit. A long idle gap
# belongs to the host so that Stop is effective even during a long wait.
MIN_F1, MAX_F1 = 2440, 36000
MIN_F2, MAX_F2 = 180, 36000
# Wall time for the Switch port. GBA emulation uses finder.FPS instead.
FPS = 60
SINGLE_MS = 9900


def allowed(f1,f2):
    return (type(f1) is int and type(f2) is int and
            MIN_F1<=f1<=MAX_F1 and MIN_F2<=f2<=MAX_F2)


def valid_traffic(e):
    reads=e.get("keyboard_reads")
    f2=e.get("planned_f2")
    if type(f2)!=int or type(reads)!=int:return False
    retries=e.get("keyboard_retries",0)
    if type(retries)!=int or retries<0 or retries*3>2*reads:return False
    reads-=retries
    baseline=4 if e.get("watch") else 0
    split=round(f2*1000/FPS)>SINGLE_MS or e.get("player","A")!="A"
    if bool(e.get("split"))!=split:return False
    if not split:return reads==baseline
    return baseline+1<=reads<=baseline+1+f2//750


def entry_program(lead=0):
    if lead not in (0,100):raise ValueError("脚本提前量无效。")
    return "clickSeq "+("W100," if lead else "")+"+A,W42,-A,W1458,+A,W42,-A,W624,+PLUS,W42,-PLUS"


def program(at=(1500,2166,9783),hold=42):
    if (len(at)!=3 or any(type(x)!=int for x in at) or not 1470<=at[0]<=1540
            or not 2140<=at[1]<=2200 or not 3000<=at[2]<=SINGLE_MS or hold not in (42,50)):
        raise ValueError("只接受预设取名顺序内的校准时点。")
    seq=[]
    elapsed=0
    for when,key in zip((0,*at),("A","A","PLUS","A")):
        if when:
            seq.append("W"+str(when-elapsed))
        seq.extend(("+"+key,"W"+str(hold),"-"+key))
        elapsed=when+hold
    return "clickSeq "+",".join(seq)


class Sequence(Instrument):
    def measure_key(self,when,key,label,event):
        self.wait_until(when-9)
        until=time.monotonic()+.65
        while time.monotonic()<until:
            s=self.frame()
            if s.vb>when+11:return None
            if s.keys==soft.KEYS[key] and (not event or s.event==event):
                self.input_seen(label,s)
                return s.vb
            self.pause(.001)
        return None

    def run_program(self,at,quiet,hold=42,planned=None):
        command=program(at,hold)
        self.seed_control=False
        self.test_f0=False
        self.trace=[]
        self.stages=[]
        self.holds=[]
        self.initial_seed=None
        self.menu_at=540
        self.reset()
        base=self.story(2673)
        self.wait_until(base+2673-26)
        seed_before=self.seed_snapshot()
        estimate=(planned or {}).get(f"{self.initial_seed:04X}")
        if estimate:
            self.report(f"同 seed 的参考 TID {estimate}，实收帧待核对。")
        entry=base+2673
        check=self.wait_until(entry-2)
        if check.ptr!=soft.PROMPT or check.held or check.vb not in (entry-2,entry-1):
            raise StopTest("进取名时点或状态不符，未发脚本。")
        self.pause(self.shift if check.vb==entry-2 else 0)
        self.link.control=True
        n0=self.link.read_calls
        started=time.monotonic()
        self.link._request(command)
        received=[]
        try:
            if not quiet:
                until=started+.24
                first=None
                while time.monotonic()<until:
                    s=self.frame()
                    if s.keys==1:
                        first=s.vb
                        self.input_seen("进取名 A",s)
                        break
                received=[first]
                for k,key,label,event in ((90,"A","首字 A",5),(130,"PLUS","START",9),(round(at[-1]*.06),"A","结束 A",5)):
                    received.append(self.measure_key((first or entry)+k,key,label,event))
            # No commands, including no peeks during the entire silent arm.
            self.pause(max(0,started+(at[-1]+760)/1000-time.monotonic()))
        finally:
            # A submitted sequence runs on the console. Allow keys to release
            # before the USB context can issue detachController, even on cancel.
            wait=started+(at[-1]+hold+220)/1000-time.monotonic()
            if wait>0:time.sleep(wait)
        reads=self.link.read_calls-n0
        tid=self.confirm_result(soft.KEYBOARD)
        actual=None
        if received and None not in received:
            first,letter,plus,finish=received
            actual=[first-base,letter-first,plus-first,finish-first]
        self.report(f"实机 TID {tid:05d}   脚本内读取 {reads} 次   实收 {actual or '未观测'}")
        return dict(mode="keyboard_script",menu=self.menu_type,base=base,initial_seed=self.initial_seed,
                    seed_before=seed_before,seed_estimate=estimate,tid=f"{tid:05d}",quiet=quiet,
                    at_ms=list(at),hold_ms=hold,received=received,actual=actual,reads=reads,holds=self.holds,
                    before=check.vb,matched=actual==[2673,90,130,round(at[-1]*.06)] if actual else None)


def run(menu,arms,at=(1500,2166,9783),hold=42,*,target=None,report=print,connector=get_usb,stop=None,notify=None):
    from switch_finder import Route, HardwareBook
    if menu not in ("empty","ordinary") or not 1<=len(arms)<=12 or set(arms)-set("qs"):
        raise ValueError("使用 s 观测、q 静默，最多 12 轮。")
    program(at,hold)
    book=HardwareBook.load(menu=menu)
    refs=book.seed_plan(Route(1081,2673,587))
    dest=output_path("sequence",".jsonl")
    report(str(dest))
    with connector() as link,dest.open("x",encoding="utf8") as out:
        trial=Sequence(link,report=report,stop=stop)
        trial.expected_menu=menu
        state=trial.calibrate(automatic=True)
        if trial.title!=soft.EN_FR or trial.plugin!="2.42" or trial.clock!=trial.game.vb:
            raise StopTest("整段按键实验仅支持英文火红和 USB 2.42。")
        if state.stage=="名字确认" and trial.confirm_result(soft.KEYBOARD)!=state.word:
            raise StopTest("原确认框变化。")
        if state.stage=="名字确认" and state.word==target:
            report("已在目标 TID 的确认框，保留当前结果。")
            return True
        for n,arm in enumerate(arms,1):
            if (DATA/"pause-calibration.flag").is_file():break
            report(f"{n}/{len(arms)}   {'静默' if arm=='q' else '观测'}   取名段只下发一次")
            try:
                row=trial.run_program(at,arm=="q",hold,refs)
            except (StopTest,KeyboardInterrupt,ValueError) as exc:
                out.write(json.dumps(dict(round=n,error=str(exc),menu=menu),ensure_ascii=False)+"\n")
                raise
            row["round"]=n
            out.write(json.dumps(row,ensure_ascii=False)+"\n")
            out.flush()
            if notify:notify(row)
            if int(row["tid"])==target:
                report("已实机命中，保留确认框。")
                return True
            if n<len(arms):
                if arm=="s" and not row["matched"]:
                    report("观测帧未对齐，暂停后续实验。")
                    break
                trial.pause(4)
                if trial.confirm_result(soft.KEYBOARD)!=int(row["tid"]):
                    raise StopTest("确认框已改变。")
    return False


def main():
    p=argparse.ArgumentParser(description="固定键盘脚本校准。运行会软复位，丢失未保存进度。")
    p.add_argument("--menu",choices=("ordinary","empty"),default="ordinary")
    p.add_argument("--arms",default="s")
    p.add_argument("--ms",type=int,nargs=3,default=[1500,2166,9783])
    p.add_argument("--hold",type=int,choices=(42,50),default=42)
    p.add_argument("--run",action="store_true")
    a=p.parse_args()
    try:
        print(program(a.ms,a.hold))
        if a.run:run(a.menu,a.arms,a.ms,a.hold)
    except (ValueError,StopTest,OSError) as exc:p.exit(2,str(exc)+"\n")


if __name__=="__main__":main()

