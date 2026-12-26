"""Cycle-level FireRed controls. Uses a separate local mGBA measurement build only."""
import ctypes as ct
from pathlib import Path
import hashlib, json, importlib.util, struct
from experiments.timer_probe_build import FIELDS, ARCHIVE
from finder import HOME, read_json, delta
import emulator as cart
from emulator import A, START, u16,u32,trainer_id

ROOT=Path(__file__).resolve().parents[1]
LAB=ROOT.parent/".tmp/frlg-switch"
SRC=LAB/"clockwork/src/fr"
PROBE=LAB/"timer-study/trace3"
OUT=ROOT/"experiments/timer_data"
FRAME=280896
SEED=0x2CEE
def open_core(nx,extra=-1,render=False,probe=PROBE,fields=FIELDS,*,test_overlay=False):
    info=read_json(probe/"probe.json",{})
    if info["fields"]!=fields or info["archive"]!=ARCHIVE:raise ValueError("probe mismatch")
    spec=importlib.util.spec_from_file_location("trace_emulator",cart.__file__)
    lib=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(lib)
    lib.DLL=probe/"build/mgba_libretro.dll"
    lib.CORE_HASH=info["sha256"]
    if hashlib.sha256(lib.DLL.read_bytes()).hexdigest()!=lib.CORE_HASH:raise ValueError("probe changed")
    dll=ct.CDLL(str(lib.DLL))
    v=lib._Info()
    dll.retro_get_system_info(ct.byref(v))
    lib.CORE_BUILD=v.version.decode()
    if nx:
        path=SRC/"pokefirered_switch.gba"
        digest=(SRC/"firered_switch.sha1").read_text().split()[0]
        if digest!="baa452d0b24629dd7782cfc07a8984085dde1311":raise ValueError("Switch ROM revision")
        if test_overlay:
            from experiments.timer_overlay import TEST, image
            path=TEST
            payload=path.read_bytes()
            if payload!=image():raise ValueError("unverified Timer1 overlay")
            digest=hashlib.sha1(payload).hexdigest()
        lib.GAMES["us"]=("Switch FireRed",digest)
    else:path=read_json(HOME/"games.json",{})["us"]
    dll.frlg_mode(int(nx),extra)
    em=lib.Emulator("us",path,render=render)
    em.probe_fields=fields
    em.nx=nx
    em.vb=0x19000+(0x23a4 if nx else 0x3114)
    em.bgm=0x19000+(0x7440 if nx else 0x7300)
    em.sb=0x19000+(0x42dc if nx else 0x500c)
    return em

def take(em):
    fields=em.probe_fields
    buf=(ct.c_uint32*len(fields))()
    em.dll.frlg_read(ct.byref(buf))
    return dict(zip(fields,buf))

def title(em):
    em.step(180)
    for _ in range(5):
        em.step(1,A)
        em.step(59)
    return em.state()

def setup(em,x=2673,seed=SEED):
    from experiments.switch_factor_seed import phase,NATURAL,enter_story
    state=title(em)
    em.step(1,A)
    natural=trainer_id(em.state())
    if natural!=(0x24d9 if em.nx else NATURAL):raise ValueError(("title",natural))
    # Align the title timer only. No changes to memory/ID or the naming timer.
    em.restore(phase(state,(seed+NATURAL-natural)&65535))
    em.step(1,A)
    if trainer_id(em.state())!=seed:raise ValueError("wrong seed")
    em.step(59)
    for _ in range(7):
        em.step(1,A)
        em.step(59)
    em.step(12)
    em.pulses(216)
    em.step(x-2160)
    take(em)
    return em.state()

def read_frame(em,button):
    take(em)
    em.step(1,button)
    d=take(em)
    if d['vblank_count']!=1:raise ValueError("ambiguous frame")
    return d

def actor(em,s):
    sb=u32(s,em.sb)-0x02000000+0x21000
    if not 0x21000<=sb<0x60ff0:raise ValueError("invalid player")
    return s[sb:sb+2].hex(),s[sb+8]

def music(em,s):
    p=em.bgm
    return (u32(s,p),u32(s,p+12),u16(s,p+32),u16(s,p+34))
