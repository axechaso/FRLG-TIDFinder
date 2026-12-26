"""Re-read the raw console traces without opening a device. No frame interpolation."""
from collections import Counter
from pathlib import Path
import json, statistics
from switch_usb import DATA
from experiments.switch_diagnostics import write_csv

OUT=Path(__file__).parent/'timer_data'
def bracket(t):
    # Only conditional on a coherent key tuple and the main loop updating once
    # per frame. A torn tuple / stalled game has no guaranteed interval.
    if not t.get('consistent') or not t.get('label'):return None
    label=t['label']
    button=8 if label=='START' else 1
    first=16 if label in ('首字','START','结束 A') else 40
    age=first-t['repeat']
    if t['held']!=button:return None
    if t['keys']==button and age==0:mode="new"
    elif not t['keys'] and 1<=age<=2:mode="repeat"
    else:return None
    end=t['vb']-age
    return mode,end-1,end

def load():
    for path in sorted(DATA.glob('width-control-20261226-*.jsonl')):
        for i,l in enumerate(path.read_bytes().splitlines(),1):
            yield path.stem,i,json.loads(l)

def main():
    OUT.mkdir(exist_ok=True)
    buttons=[];rounds=[];all_rtt=[];missed=0;lines=[]
    for file,i,e in load():
        seq=e['timeline']
        rtt=[x['rtt'] for x in seq if 'rtt' in x]
        unseen=sum(x.get('attempt',1)-1 for x in seq)
        missed+=unseen
        all_rtt+=rtt
        rounds.append(dict(file=file,row=i,width=e['hold_ms'],status=e['status'],tid=e.get('tid'),
            total_usb=e['reads'],snapshots=len(rtt),discarded_slow_at_least=unseen,
            discarded_elapsed_ms_at_least=39*unseen,retry_sleep_ms=120*unseen,
            saved_median_ms=statistics.median(rtt),saved_max_ms=max(rtt)))
        for t in seq:
            if not (t.get("label") or t.get("edge")):continue
            method,lo,hi=bracket(t) or ("unknown",None,None)
            if e.get("tid") is not None and t.get("label") in ("进取名","首字","START","结束 A"):
                s=t.get("sound") or {}
                lines.append(dict(file=file,row=i,width=e["hold_ms"],tid=e["tid"],story=e.get("story_presses"),
                    stage=t["label"],vb=t["vb"],basis=method,**{k:s.get(k) for k in
                    ("song","beat_origin","clock","counter","pcm","before","after","dma","c15","rng")}))
            buttons.append(dict(file=file,row=i,width=e['hold_ms'],tid=e.get('tid'),
                kind='down' if t.get('label') else 'release_probe',stage=t.get("label") or t["edge"],
                vb=t['vb'],stable_vb=int(t['consistent']),new=t['keys'],held=t['held'],repeat=t['repeat'],
                basis=method,conditional_low=lo,conditional_high=hi,rtt=t['rtt'],
                discarded=t.get('attempt',1)-1,after_ms=t.get("after_ms"),event_ok=t.get('event_confirmed')))
    write_csv(OUT/'usb_scanlines.csv',lines)
    write_csv(OUT/'usb_buttons.csv',buttons)
    write_csv(OUT/'usb_delays.csv',rounds)
    keys=[t for t in buttons if t['tid'] is not None and t['kind']=='down' and t['stage'] in ('进取名','首字','START','结束 A')]
    print('keys',Counter(t['basis'] for t in keys),'rtt',len(all_rtt),statistics.median(all_rtt),
        max(all_rtt),'>=39',sum(t>=39 for t in all_rtt),'discarded',missed,'min elapsed',39*missed,'wait',120*missed)
    print('extra',[(t['rtt'],t['discarded']) for t in buttons if t['kind']=='release_probe'])

if __name__=='__main__':main()
