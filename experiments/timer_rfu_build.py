"""Optional in-memory RFU timing fixture. No connections or ROM changes."""
from experiments import timer_marker_build as marker
from experiments.timer_marker_build import argparse, Path, build3

FIELDS5=marker.FIELDS4+["calls51","calls4b","calls49"]
def patch(src):
    marker.patch(src)
    p=src/'src/gba/bios.c'
    s=p.read_text(encoding='utf8')
    needle='if(immediate==0x4d && frlg_vb==0x23a4) {'
    if s.count(needle)!=1:raise ValueError(needle)
    s=s.replace(needle,"""
    if(frlg_vb==0x23a4 && frlg_extra>=0) {
        if(immediate==0x51) {ft.calls51++; cpu->gprs[0]=0;}
        if(immediate==0x4b) {ft.calls4b++; cpu->gprs[0]=0;}
        if(immediate==0x49) {ft.calls49++; cpu->gprs[0]=0;}
    }
    """+needle)
    p.write_text(s,encoding="utf8")

if __name__=="__main__":
    ap=argparse.ArgumentParser()
    ap.add_argument("archive",type=Path)
    ap.add_argument("dest",type=Path)
    ap.add_argument("--cmake",default="cmake")
    ap.add_argument("--ninja",default="ninja")
    args=ap.parse_args()
    build3.FIELDS=FIELDS5
    build3.patch=patch
    build3.build(args.archive,args.dest,args.cmake,args.ninja)