"""Paired mGBA timer edges for the pre-existing Switch control ONLY.
One root and one shared pre-confirmation checkpoint, no TID lookup/fit.
"""
from experiments.timer_probe import PROBE,OUT,FRAME,SEED,A,START,open_core,setup,read_frame,actor,trainer_id,hashlib
from experiments.timer_rfu_build import FIELDS5
from experiments.timer_inverse import write_csv,delta

def measure():
    path=OUT/'fixed_edges.csv'
    if path.exists():raise ValueError("paired trace exists")
    rows=[];events=[]
    with open_core(True,0,probe=PROBE.parent/"trace5",fields=FIELDS5) as em:
        root=bytearray(setup(em,2673))
        if root[0x1c22c]:raise ValueError("RFU initial state")
        root[0x1c22c]=1
        em.restore(bytes(root))
        def advance(f,key,which):
            d=read_frame(em,key)
            if d["key_value"]!={0:0,A:1,START:8}[key] or (d["key_reads"]!=1 and (key or f in (3,93,133,591,592,594,595))):
                raise ValueError(("poll",f,key,d["key_reads"],d["key_value"]))
            if f in (0,1,2,3,23,24,25,90,91,92,93,130,131,132,133) or f>=588:
                events.append(dict(arm=which,f=f,**d))
            return d
        for f in range(588):
            key=A if f<3 or 90<=f<93 else START if 130<=f<133 else 0
            d=advance(f,key,"shared")
            if d["starts"]:
                if f!=24 or d["starts"]!=1:raise ValueError("start edge")
                a=d
            if d['reads'] or d['stops']:raise ValueError("early exit")
        state=em.state()
        stamp=hashlib.sha256(state).hexdigest()
        for arm,wait,hold in [('A1',0,3),('B1',0,6),('B2',0,6),('A2',0,3),
                              ('down_late_A',1,3),('down_late_B',1,6)]:
            em.restore(state)
            for i in range(25+wait):
                b=advance(588+i,A if wait<=i<wait+hold else 0,arm)
                if b['starts'] or (i<24+wait and (b['reads'] or b['stops'])):raise ValueError("edge")
            if b['reads']!=1 or b['stops']!=1:raise ValueError("timer read")
            end=em.state()
            if actor(em,end)!=('bbff',0) or end[0x1c22c]!=1:raise ValueError("player / RFU")
            start0=a['vblank']-FRAME
            read0=b['vblank']-FRAME
            n,remainder=divmod(read0-start0,FRAME)
            t=trainer_id(end)
            if remainder or n!=b['read_vb']-a['start_vb'] or (b['read']-a['start'])%65536!=t:raise ValueError("clock")
            rows.append(dict(arm=arm,seed=f'{SEED:04X}',rfu=1,player='A',gender=0,checkpoint=stamp,
                input=588+wait,width=hold,start=a["start"],read=b["read"],stop=b['stop'],
                n=n,start_phase=a['start']-start0,read_phase=b['read']-read0,stop_phase=b['stop']-read0,
                vblank_start=a['start_vb'],vblank_read=b['read_vb'],start_line=a['start_line'],
                read_line=b['read_line'],start_mix_end=a["sound_end"]-start0,read_mix_end=b["sound_end"]-read0,
                key_to_start=a["start"]-a["key_cycle"],key_to_read=b["read"]-b["key_cycle"],tid=t))
    base=rows[0]
    for r in rows:
        r.update(d_start=r["start_phase"]-base["start_phase"],d_read=r["read_phase"]-base["read_phase"],
                 d_frames=18752*(r["n"]-base["n"]),d_tid=delta(r["tid"],base["tid"]))
        print(*[r[k] for k in ('arm','start_phase','read_phase','stop_phase','n','tid','d_tid')])
    write_csv(path,rows)
    write_csv(OUT/'fixed_edge_events.csv',events)
if __name__=='__main__':measure()