"""What two RFU clock markers can and cannot say about the timer endpoints.
Only combine matching frames for the fixed 2673/588 route. No calibration.
"""
from experiments.timer_fixed_score import SOURCE,read_lines,markers
from experiments.timer_relative import relative
from experiments.timer_refine import records
from experiments.timer_inverse import OUT,write_csv,delta,FRAME

def interval(line):
    # The recorded quantity is VCOUNT at the end of m4aSoundMain, NOT TM1.
    if type(line)!=int or not 160<=line<228:raise ValueError("not in VBlank")
    return (line-160)*1232,(line-159)*1232-1

def decompose(e):
    trace=list(markers(e))
    s=relative(e)
    if len(trace)!=2 or s is None or e.get('tid') is None:return None
    a,b=trace
    if not all(r["rfu"]==1 and r["consistent"] and r['vcount_intr']==150 for r in trace):return None
    base=dict(trial=e['round'],hold_ms=e["hold_ms"],tid=e["tid"],indices=s["key_indices"],
        estimated_spans=[s["letter"],s["start"],s["f2"]],marker_frames=b["vb"]-a["vb"],
        start_marker_calls=a["calls_after_key"],read_marker_calls=b["calls_after_tid"],
        start_mix_line=a['vcount_after'],read_mix_line=b['vcount_after'],
        matched_boundaries=False,estimated_phase_difference=None,reference_tid=None,
        residual=None,start_mix_range=None,read_mix_range=None,
        start_mix_delta=None,read_mix_delta=None,ns_start_cycle=None,ns_read_cycle=None)
    # Require the post-StartTimer1 RNG signature and an unadvanced public ID.
    if (a["calls_after_key"]!=49 or b["calls_after_tid"]!=0 or s["f2"]!=base["marker_frames"]
        or s["letter"]!=90 or s["start"]!=130 or s["f2"]!=588):return base
    x=interval(a['vcount_after']);y=interval(b['vcount_after'])
    z=delta(int(e["tid"]),FRAME*s["f2"])
    base.update(matched_boundaries=True,estimated_phase_difference=z,start_mix_range=x,read_mix_range=y)
    # Only compare to the old A1/B1 reference if the approximate entry and
    # exit VB are also the same. The nominal width is not a measured width.
    if (a['vb'],b['vb'])!=(5418,6006):return base
    arm={50:'A1',100:'B1'}[e["hold_ms"]]
    ref=next(r for r in records("fixed_edges") if r["arm"]==arm)
    base.update(reference_tid=ref["tid"],residual=delta(int(e["tid"]),ref["tid"]),
        start_mix_delta=[v-ref['start_mix_end'] for v in x],
        read_mix_delta=[v-ref['read_mix_end'] for v in y])
    return base

def audit():
    runs=read_lines(SOURCE)
    if len(runs)!=4:raise ValueError("incomplete")
    data=[row for e in runs if (row:=decompose(e)) is not None]
    if data:write_csv(OUT/'fixed_diagnostics.csv',data)
    for row in data:print(row)

if __name__=="__main__":audit()