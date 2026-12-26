"""mGBA-only validation of sound-boundary sampling on the four existing paths.
No file is created for installation and no Switch connection is made.
"""
import csv
import json
from experiments.timer_mailbox import unpack
from experiments.timer_probe import PROBE
from experiments.timer_probe import OUT, A, START, FRAME, actor, open_core, read_frame, setup, trainer_id
from experiments.timer_verify_overlay import BOX, CASES, FIELDS7, require


def audio_copy(rom):
    # Replace the two diagnostic VCOUNT samples around m4aSoundMain with
    # TM1. The byte after each u8 is linker alignment padding in this build.
    # STRH into aligned IWRAM takes the place of STRB. No new instruction.
    image=bytearray(rom)
    for pos, expected, new in ((0x788,b"\x08\x70",b"\x08\x80"),
                               (0x792,b"\x08\x70",b"\x08\x80"),
                               (0x7cc,b"\x06\0\0\x04",b"\x04\x01\0\x04")):
        require(image[pos:pos+len(expected)]==expected,"wrong ROM")
        image[pos:pos+len(expected)]=new
    return bytes(image)


def check():
    with (OUT/"fixed_edges.csv").open(encoding="utf-8-sig") as f:
        fixed={r["arm"]:r for r in csv.DictReader(f) if r["arm"] in CASES}
    tests=json.loads((OUT/"timer1_overlay.json").read_text())["cases"]
    stock=open_core(True,0,probe=PROBE.parent/"trace7",fields=FIELDS7,test_overlay=True)
    stock.rom=audio_copy(stock.rom)
    results=[]
    with stock as em:
        root=bytearray(setup(em,2673))
        require(root[0x1c22c]==0,"unexpected RFU")
        root[0x1c22c]=1
        em.restore(bytes(root))
        for f in range(588):
            rec=read_frame(em,A if f<3 or 90<=f<93 else START if 130<=f<133 else 0)
            if rec["starts"]:
                require(f==24,"start frame")
                start=rec
        pivot=em.state()
        for key,row in fixed.items():
            em.restore(pivot)
            hold=int(row["width"])
            wait=int(row["input"])-588
            em.step(wait)
            em.step(hold,A)
            em.step(24-hold)
            d=read_frame(em,0)
            snap=em.state()
            t=trainer_id(snap)
            require(actor(em,snap)==("bbff",0) and snap[0x1c22c]==1,"identity")
            baseline=tests[key]
            # First two TM1 reads bracket the sound call. The actual TID is next.
            require((start["start"],d["ref1"],t)==(baseline["entry_cycle"],baseline["read_cycle"],baseline["tid"]),
                    (key,"changed edges",start["start"],d["ref1"],t))
            require(d["stops"]==1 and d["stop"]==baseline["probe_stop"],"stop time")
            pack=snap[BOX:BOX+128]
            base=bytes.fromhex(baseline["raw"])
            require(all(pack[k]==base[k] for k in range(128) if k%64 not in (48,49,50,51)),
                    "unintended sample change")
            b=unpack(pack[64:],b"T1R1")
            mix=(b.after-b.before)&65535
            tail=(t-b.after)&65535
            require((mix,tail)==(d["ref0"]-d["first_tick"],d["ref1"]-d["ref0"]),
                    "sound split does not match direct timestamps")
            origin=d["vblank"]-FRAME
            results.append(dict(arm=key,tid=t,start_phase=int(row["start_phase"]),
                                before=d["first_tick"]-origin,mix_window=mix,after=d["ref0"]-origin,
                                tail=tail,read_phase=d["ref1"]-origin,
                                delta_start=start["start"]-int(row["start"]),delta_read=d["ref1"]-int(row["read"])))
    for r in results:print(r)
    path=OUT/"ns_sound_emulator.csv"
    with path.open("w",encoding="utf8",newline="") as f:
        w=csv.DictWriter(f,fieldnames=list(results[0]));w.writeheader();w.writerows(results)
    return results


if __name__=="__main__":
    check()
