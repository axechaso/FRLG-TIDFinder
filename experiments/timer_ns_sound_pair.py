"""Two pre-registered, same-input diagnostic repetitions. These are not new predictions."""
from experiments import timer_ns_pair as pair
from experiments.timer_first_console import start_closed
from experiments.switch_instrument import audio_fields
from experiments.timer_ns_evidence import clocks
from switch_usb import DATA, get_usb
import argparse
import hashlib
import json
import struct

OUT=pair.OUT
PLAN=OUT/"ns_sound_plan.json"
RUN=DATA/"ns-sound-01"
FROZEN="42d067ea44fc341756c0096fd9ab16ecb5fc1317f7c6bd7bcc93597eca949786"


def proposal():
    previous=pair.frozen()
    arms=[]
    for i, ref, baseline in ((1,1,11171),(2,3,28489)):
        arm=dict(previous["inputs"][ref-1],round=i,kind="diagnostic",reference=ref,baseline=baseline)
        del arm["forecast"]
        arms.append(arm)
    return dict(common=previous["common"],inputs=arms,max_launches=2,calibration=previous["calibration"],
                old_plan=pair.FROZEN,replace_misses=False,sha256="b68d1363acc87366fa51f89943fbfd0fff2286cbb9dfdc5729ceca7773cf11ae",
                rule="Compare same verified edges only. Counts are post-hoc diagnostics. Do not rescore the original forecasts.",
                source="Two Timer1 samples around m4aSoundMain on the read frame. Ignore the start frame audio words while Timer1 was stopped.",
                emulator=dict(before=-2,window=-1391,tail=0,total=-1393))


def frozen():
    data=PLAN.read_bytes()
    if hashlib.sha256(data).hexdigest()!=FROZEN or json.loads(data)!=proposal():
        raise ValueError("changed sound plan")
    return json.loads(data)


class AudioPair(pair.Pair):
    def describe_phase(self, vb, data):
        # The two diagnostics bytes now hold partial timer counts rather
        # than lines. BGM, PCM, channel state, and interrupt line are unchanged.
        if len(data)!=73:return None
        snap=audio_fields(struct.pack("<I",vb)+data[4:56]+data[69:73])
        pcm=data[65]
        if not snap or data[57]!=150 or not 1<=pcm<=snap["period"]:return None
        return dict(**snap,song=struct.unpack_from("<I",data,20)[0],rng=struct.unpack_from("<I",data)[0],
                    before="TM1",after="TM1",pcm=pcm,
                    beat_origin=vb*snap["step"]-150*snap["clock"]-snap["counter"],
                    c15_origin=(vb+snap["c15"])%15,pcm_origin=(vb+pcm)%snap["period"])


def split(report, plan):
    import experiments.timer_mailbox as mb
    packet=report["packet"]
    row=clocks(packet,plan["calibration"])
    b=mb.unpack(bytes.fromhex(packet["raw"])[64:],b"T1R1")
    mix=(b.after-b.before)&65535
    tail=(b.value-b.after)&65535
    before=row["read_phase"]-mix-tail if "read_phase" in row else None
    arm=report["arm"]
    checks=dict(clocks=not row["clock_flags"], identity=report["route"]["identity_verified"],
                context=report["matched"],rfu=row["start_rfu"]==row["read_rfu"]==1,
                seed=report["seed"]==int(row["seed"],16)==0x2cee,usb=report["route"]["keyboard_reads"]==0,
                vb=[row["vb_start"],row["vb_read"]]==arm["expected_vb"],
                rng=[row["start_index"],row["read_index"]]==arm["rng_steps"],
                baseline=b.value==arm["baseline"],timing=before is not None and 0<before<15000
                and 30000<mix<50000 and 0<tail<10000)
    return dict(arm=arm["arm"],tid=b.value,frames=row["n"],start=row.get("start_phase"),
                read=row.get("read_phase"),before=before,window=mix,tail=tail,
                failed=[k for k,v in checks.items() if not v])


def run():
    plan=frozen()
    RUN.mkdir(exist_ok=False)
    (RUN/"plan.json").write_bytes(PLAN.read_bytes())
    print(RUN,FROZEN,flush=True)
    with get_usb() as link:
        t=AudioPair(link,report=lambda s:print(s,flush=True))
        for arm in plan["inputs"]:
            if (RUN/"stop").exists():break
            i=arm["round"]
            r=dict(arm=arm, plan_hash=FROZEN, completed=False)
            print("sound",i,arm["arm"],flush=True)
            with (RUN/f"trial-{i}.json").open("x",encoding="utf8") as fp:
                try:
                    pair.launch(t,arm,plan["common"],r,closed_start=start_closed if i==1 else None)
                    if r.get("completed"):
                        r["split"]=split(r,plan)
                        print(r["split"],flush=True)
                except (Exception,KeyboardInterrupt) as e:
                    r.update(status="stopped",reason=str(e))
                    raise
                finally:
                    t.finish_script()
                    json.dump(r,fp,ensure_ascii=False,indent=2)
                    print("status",r["status"],flush=True)
            if i==1:t.pause(1.5)


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--run",action="store_true")
    if p.parse_args().run: run()
    else: print(json.dumps(frozen(),indent=2))
