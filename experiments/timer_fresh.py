"""Conditional read validation. No actual device or USB operations.
An anchor requires two increments within the SAME VBlank before use.
Only on a verified RFU route with two normal advances per keyboard frame.
"""
from experiments.timer_marker import step_rng
from experiments.timer_refine import records
from experiments.timer_inverse import write_csv,OUT

def establish(a,b):
    # Snapshots are (vb_head, rng_front, rng_back, vb_tail). Acquire twice.
    if a[0]!=a[3] or b[0]!=b[3] or a[0]!=b[0]:return None
    if a[1]!=a[2] or b[1]!=b[2] or step_rng(a[1],2)!=b[1]:return None
    return b[0],b[1]

def fresh(anchor,s,wireless):
    if not anchor or not wireless:return False
    vb,front,back,tail=s
    n=vb-anchor[0]
    return (vb==tail and front==back and 0<=n<=3600
            and step_rng(anchor[1],2*n)==front)

def audit():
    rows=[]
    anchors={}
    for r in records("rfu_events"):
        if not r['rfu'] or not 90<=r['f']<=610:continue
        vb=r['frame_vb'];pre=r['rng_before'];one=step_rng(pre,1);post=r['rng_value']
        def packet(value):return vb,value,value,vb
        g=(r["x"],r["width"])
        if r['f']==90:anchors[g]=establish(packet(pre),packet(post))
        if not (r['rng_count']==2 and r['vb_store']<r['rng_first']<r['new_write']<r['held_write']<r['rng_last']):
            raise ValueError("marker order")
        tests=[packet(pre),packet(one),(vb,one,post,vb),packet(post)]
        outcomes=[int(fresh(anchors[g],t,True)) for t in tests]
        rows.append(dict(x=g[0],width=g[1],f=r["f"],vb=vb,rng1_to_new=r["new_write"]-r["rng_first"],
            held_to_rng2=r["rng_last"]-r["held_write"],prior_ok=outcomes[0],first_ok=outcomes[1],
            torn_ok=outcomes[2],post_ok=outcomes[3]))
    write_csv(OUT/"freshness.csv",rows)
    print(len(rows),[sum(r[k] for r in rows) for k in ("prior_ok","first_ok","torn_ok","post_ok")])
if __name__=="__main__":audit()