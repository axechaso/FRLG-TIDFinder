"""Hold-range consistency check. No extra trials or fitting. Only compare
the originally registered relative-key branch; never score this as a hit.
"""
from experiments.timer_fixed_score import SOURCE,read_lines
from experiments.timer_console_report import SOURCE as OLD
from experiments.timer_fixed_run import OUT,ROUTES,PLAN,DATA,relative
from experiments.timer_inverse import write_csv,delta

def widths(b,a):
    if any(r[k] is None for r in (a,b) for k in ("last_min","last_max")):return None
    lo=b['last_min']-a['last_max'];hi=b['last_max']-a['last_min']
    if lo>hi:return None
    return lo,hi,sorted({(-5*h)%16 for h in range(lo,hi+1)})

def compare(source=SOURCE):
    events=read_lines(source)
    old=read_lines(DATA/OLD)
    refs=[('old',e) for e in old]+[('fixed',e) for e in events]
    kept=[]
    for tag,e in refs:
        if e.get('tid') is None or e.get('seed')!=0x2cee or e.get('identity_verified') is not True:continue
        if e.get('player')!='A' or e.get('gender')!='male' or e.get('story_presses')!=46:continue
        if e.get('signature')!=PLAN['signature']:continue
        s=relative(e)
        if not s or s['key_indices']!=ROUTES[0][0]:continue
        if any(t.get('rfu')!=1 for t in e['timeline'] if "rfu" in t):continue
        kept.append((tag,e,s))
    out=[]
    for tag,a,x in kept:
        if a['hold_ms']!=50:continue
        for tag2,b,y in kept:
            if b['hold_ms']!=100 or tag2!='fixed':continue
            w=widths(y,x)
            if not w:continue
            lo,hi,mods=w
            err=delta(int(b['tid']),int(a['tid']))
            out.append(dict(base_source=tag,base_round=a["round"],probe_round=b["round"],
                baseline=a["tid"],observed=b["tid"],delta=err,
                base_conditional=[x['last_min'],x['last_max']],probe_conditional=[y['last_min'],y['last_max']],
                extra_min=lo,extra_max=hi,possible_mod16=mods,same_other_widths_compatible=err%16 in mods,
                first_three_widths_proven=False))
    if out:write_csv(OUT/'fixed_width_contrast.csv',out)
    return out
if __name__=='__main__':
    if len(read_lines(SOURCE))!=4:raise ValueError('incomplete')
    print(compare())