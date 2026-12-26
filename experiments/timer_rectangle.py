"""Retrospective transfer diagnostic with four matched keyboard intervals.
No matching by TID, no new Switch operations, no claim of blind testing.
"""
from experiments.timer_relative import relative
from experiments.timer_rfu import *
from experiments.switch_diagnostics import DATA,extract

def points():
    points={}
    for r in extract():
        if not (r["player"]=="A" and r["gender"]=="male" and r["adjust"]==3.5 and r["seed"]==0x2cee and
                r["signature"]==(338274,5,12,273450,299130,326610)):continue
        e=json.loads((DATA/r["file"]).read_bytes().splitlines()[r['round']-1])
        if not e.get("timeline"):continue
        s=relative(e)
        if not s or (s['letter'],s['start'])!=(90,130):continue
        x=2673+(s['key_indices'][0]-6536)//2
        if (s['key_indices'][0]-6536)%2 or x not in (2673,2681):continue
        y=x+s["f2"]
        if y not in (3261,3573):continue
        points.setdefault((x,y),[]).append(dict(tid=int(r["tid"]),file=r["file"],row=r["round"],story=r["story"]))
    if len(points)!=4 or any(len({v["tid"] for v in vs})!=1 for vs in points.values()):raise ValueError("ambiguous data")
    return points

def run():
    path=OUT/"rectangle.csv"
    if path.exists():raise ValueError("already measured")
    data=points()
    rows=[]
    with open_core(True,0,probe=PROBE.parent/"trace5",fields=FIELDS5) as em:
        root=bytearray(setup(em,2673))
        for wireless in (0,1):
            root[0x1c22c]=wireless
            for width in ("2222","3333"):
                for (x,y),traces in sorted(data.items()):
                    em.restore(bytes(root));em.step(x-2673)
                    r,t=cell(em,em.state(),x,y,width)
                    tid=traces[0]['tid']
                    d=delta(tid,r['tid'])
                    rows.append(dict(rfu=wireless,x=x,y=y,f2=y-x,width=width,hardware=tid,model=r['tid'],
                        residual=d,start_phase=r["start_phase"],read_phase=r["read_phase"],sources=traces))
                q=rows[-4:]
                def cross(field):return delta(q[0][field]+q[3][field],q[1][field]+q[2][field])
                print(wireless,width,[r["residual"] for r in q],cross("hardware"),cross("model"),flush=True)
    write_csv(path,rows)
if __name__=="__main__":run()