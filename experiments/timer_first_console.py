"""One opt-in offline timing compatibility check from a closed FireRed HOME tile.
The frozen four-round ledger is read-only. No automatic relaunch or repeat.
"""
import argparse
import hashlib
import json

from experiments import switch_home as home
from experiments.timer_console import OUT, PLAN, F1, F2, model, cold, switch_phase
from experiments.timer_fixed_run import verify_plan
from experiments.timer_mailbox import collect, EN_FR
from experiments.timer_overlay import OVERLAY
from switch_usb import StopTest, get_usb, output_path


def recipe():
    verify_plan()
    case = json.loads((OUT/"alignment_plan.json").read_text(encoding="utf8"))[0]
    trace = json.loads((OUT/"timer1_overlay.json").read_text(encoding="utf8"))
    if (case["hold_ms"], case["f1"], case["f2"], case["seed_goal"], case["adjust"]) != (
            50, F1, F2, model.SEED, model.ADJUST):
        raise ValueError("control changed")
    if hashlib.sha256(OVERLAY.read_bytes()).hexdigest() != trace["local_sha256"]:
        raise ValueError("local overlay changed since validation")
    return dict(program=case["program"], seed=case["seed_goal"], player="A", gender="male",
                f1=F1, f2=F2, adjust=case["adjust"], signature=PLAN["signature"],
                story=46, attempts=1, purpose="compatibility only", local_sha256=trace["local_sha256"])


def start_closed(session):
    data = json.loads(home.DEVICE.read_text(encoding="utf8"))
    link = session.link
    if data.get("title") != EN_FR or data.get("slot") != 2 or link.version() != "2.42":
        raise StopTest("本机绑定、原用户或 USB 版本不符。")
    def require_screen(kind):
        img = home.snapshot(link)
        if not home.similar(home.fingerprint(img, kind), data[kind]):
            raise StopTest("画面与已绑定的 " + kind + " 不符。")
        return img
    def accept(delay):
        link.control = True
        link._request("clickSeq +A,W135,-A")
        session.pause(delay)
    require_screen("closed")
    # Attach the virtual pad using a neutral event. The very first press
    # after a detach can otherwise be lost on the HOME screen.
    link.control = True
    link._request("release X")
    session.pause(.92)
    require_screen("closed")
    accept(1.65)
    img = require_screen("choose")
    if not home.matches_profile(img) or not home.similar(home.fingerprint(img, "player"), data["player"]):
        raise StopTest("当前选择并非绑定的原用户。未进入游戏。")
    accept(5.35)


class Offline(cold.Cold):
    def keyboard(self, finish, watch):
        if finish != 9800 or watch:
            raise StopTest("未匹配冻结的单段取名脚本。")
        return self.plan["program"], 100, False, 50

    def play_name(self, when, entry_vb, observed, f2, watch, marks, player="A"):
        if player != "A" or f2 != 588 or observed != 0x2cee:
            raise StopTest("输入路径变化。")
        start = self.link.read_calls
        split = super().play_name(when, entry_vb, observed, f2, False, marks, player)
        if split or self.link.read_calls != start:
            raise StopTest("取名计时期间存在 USB 读数或按键被拆分。")
        return split


def run(*, reopen=False):
    plan = recipe()
    plan["launch"] = "guarded_relaunch" if reopen else "closed_tile"
    path = output_path("timer1-once", ".json")
    with path.with_suffix(".plan.json").open("x", encoding="utf8") as f:
        json.dump(plan, f, indent=2)
    print(path, flush=True)
    report = dict(plan=plan, timeline=[], completed=False)
    with get_usb() as link, path.open("x", encoding="utf8") as f:
        t = Offline(link, report=lambda s:print(s, flush=True))
        t.timeline = report["timeline"]
        t.plan = plan
        def prompt(k, points):
            sig = list(switch_phase.before_name(points) or [])
            report.update(signature=sig, story=k, matched=k == 46 and sig == plan["signature"])
        t.on_prompt = prompt
        try:
            if reopen:
                home.relaunch(t, player="A")
                report["before_relaunch"] = t.timeline
                report["timeline"] = t.timeline = []
            else:
                start_closed(t)
            t.identify_cold()
            seed = t.title_press(model.BOOT, plan["adjust"])
            report["seed"] = seed
            if seed != plan["seed"]:
                raise StopTest("标题 seed 偏离，停止，不补测。")
            result = t.to_name(model.BOOT, seed, f1=F1, f2=F2, watch=True, player="A", gender="male")
            if result["keyboard_reads"] or not result["identity_verified"]:
                raise StopTest("计时区间或身份未通过。")
            report["route"] = result
            packet = collect(link)
            report.update(packet=packet, completed=True)
            if packet["word"] != int(result["tid"]):
                raise StopTest("确认框 TID 已变化。")
            print(json.dumps(packet["trace"], ensure_ascii=False))
        except (Exception, KeyboardInterrupt) as e:
            report.update(completed=False, error=str(e))
            raise
        finally:
            t.finish_script()
            json.dump(report, f, ensure_ascii=False, indent=2)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    start = ap.add_mutually_exclusive_group()
    start.add_argument("--run-once", action="store_true")
    start.add_argument("--relaunch-once", action="store_true")
    args = ap.parse_args()
    if args.run_once or args.relaunch_once:
        run(reopen=args.relaunch_once)
    else:
        print(json.dumps(recipe(), indent=2))
