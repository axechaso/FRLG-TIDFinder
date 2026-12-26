"""Frozen 4-launch Switch phase test, English A male only. No device access by default."""
import argparse
import hashlib
import json
import time
from pathlib import Path

from experiments.timer_first_console import recipe, home, model, switch_phase, cold, collect, get_usb, StopTest
from experiments.timer_probe import OUT
from switch_usb import DATA

PLAN = OUT / "ns_phase_plan.json"
RUN = DATA / "ns-phase-01"
FROZEN = "baae26ce916ce1abb5e6dee6c4a0d93e6ca6a0177e892810cacb642759656e81"


def proposal():
    base = recipe()
    if base['program'].count("W7582,") != 1 or base["seed"] != 0x2cee:
        raise ValueError("changed recipe")
    arms = []
    for i, arm in enumerate("ABBA", 1):
        later = int(arm == "B")
        arms.append(dict(round=i, arm=arm, down_ms=[0,1500,2162,9794+17*later], hold_ms=50,
                         program=base["program"].replace("W7582,", "W7599,") if later else base["program"],
                         f2=588+later, forecast=11171+17359*later, kind="new" if later else "replay",
                         expected_vb=[5418,6006+later], rng_steps=[6585,7753+2*later]))
    return dict(common={k:v for k,v in base.items() if k not in ("attempts","purpose","program","f2")},
                inputs=arms, max_launches=4, replace_misses=False, gate=dict(rfu=1, story=46,
                keyboard_reads=0, name="A", gender="male", seed="2CEE", require_six_signatures=True),
                calibration=dict(source="timer1-once-20261226-212610-356168", bracket=6, entry=101, exit=78,
                                 hblank_reference=84785, period=1254, line=1232),
                model="Known 11171 plus fixed pre-existing mGBA 28754 - 11395 when final A is one frame later.",
                score="Every launch counts. Exact TID only. Report any mismatch against pre-fixed event VBs, RNG steps, identity, seed, story, sound, clocks and RFU separately. No inferred key counts certified.")


def frozen():
    payload = PLAN.read_bytes()
    if hashlib.sha256(payload).hexdigest() != FROZEN or json.loads(payload) != proposal():
        raise ValueError("unexpected plan or environment")
    return json.loads(payload)


class Pair(cold.Cold):
    def keyboard(self, finish, watch):
        if finish != round(self.arm["f2"]*1000/cold.FPS) or watch:
            raise StopTest("offline schedule mismatch")
        return self.arm["program"],100,False,50

    def play_name(self, when, entry_vb, observed, f2, watch, marks, player="A"):
        if f2 != self.arm["f2"] or observed != 0x2cee or player != "A":
            raise StopTest("unexpected route")
        reads = self.link.read_calls
        split = super().play_name(when,entry_vb,observed,f2,False,marks,player)
        if split or self.link.read_calls != reads:
            raise StopTest("unexpected traffic")
        return split


def launch(t, arm, common, r, *, closed_start=None):
    t.timeline = r["before_relaunch"] = []
    t.arm = arm
    def prompt(k, points):
        sig = list(switch_phase.before_name(points) or [])
        r.update(signature=sig, story=k, matched=(k==common["story"] and sig==common["signature"]))
        print("story",k,"signature",sig,flush=True)
    t.on_prompt = prompt
    if closed_start is None:
        home.relaunch(t, player="A")
    else:
        closed_start(t)
    t.timeline = r["timeline"] = []
    t.identify_cold()
    r["seed"] = t.title_press(model.BOOT, common["adjust"])
    if r["seed"] != common["seed"]:
        r.update(status="wrong_seed")
        return
    try:
        result = t.to_name(model.BOOT, r["seed"], f1=common["f1"], f2=arm["f2"],
                           watch=True, player="A", gender="male")
    except cold.RouteTiming as e:
        r.update(status="intro_miss", reason=str(e))
        return
    r["route"] = result
    if result["keyboard_reads"] or not result["identity_verified"]:
        raise StopTest("identity/traffic failed")
    packet = collect(t.link)
    r["packet"] = packet
    if packet["word"] != int(result["tid"]):
        raise StopTest("changed result")
    trace = packet["trace"]
    if not trace.get("cycles_to_line1_mod"):
        raise StopTest("unverified Timer1 reference")
    r.update(status="captured", completed=True)
    print("edges",trace["start"]["vb"],trace["read"]["vb"],"raw tid",trace["tid"],flush=True)


def run():
    plan=frozen()
    RUN.mkdir(exist_ok=False)
    (RUN/"plan.json").write_bytes(PLAN.read_bytes())
    print("run",RUN,"sha256",FROZEN,flush=True)
    with get_usb() as link:
        t=Pair(link,report=lambda s:print(s,flush=True))
        for arm in plan["inputs"]:
            if (RUN/"stop").exists():break
            print("trial",arm["round"],arm["arm"],"pre",arm["forecast"],flush=True)
            r=dict(plan_hash=FROZEN, arm=arm, completed=False)
            with (RUN/f"trial-{arm['round']}.json").open("x",encoding="utf8") as fp:
                try:
                    launch(t,arm,plan["common"],r)
                except (Exception, KeyboardInterrupt) as e:
                    r.update(status="stopped",reason=str(e))
                    raise
                finally:
                    t.finish_script()
                    json.dump(r,fp,ensure_ascii=False,indent=2)
                    print("status",r["status"],flush=True)
            if arm["round"] != 4: t.pause(1.5)


if __name__ == "__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--run",action="store_true")
    if p.parse_args().run:run()
    else:print(json.dumps(frozen(),indent=2))
