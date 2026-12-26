"""Score the four original rows exactly once, without refitting. No device access."""
import json,hashlib
from pathlib import Path
from experiments.timer_fixed_run import EXPECTED,verify_plan,predict,DATA,OUT,STAGES
from experiments.timer_relative import relative
from experiments.timer_inverse import write_csv,delta
from experiments.switch_cold import game_steps
from experiments.timer_refine import records

SOURCE=OUT/"fixed_raw"/"alignment-rfu-20261226-174520-776567.jsonl"

def read_lines(file):
    return [json.loads(s) for s in file.read_bytes().splitlines()] if file.exists() else []

def score(fixed,e,stored):
    if any(e.get(k)!=v for k,v in fixed.items()):raise ValueError("trial mismatch")
    pre=e.get("pre")
    actual=int(e['tid']) if e.get('tid') is not None else None
    t=e["timeline"]
    result=dict(trial=e["round"],hold_ms=e['hold_ms'],seed=f"{e['seed']:04X}" if 'seed' in e else None,
        story=e.get("story_presses"),rfu=None,spans=None,indices=None,width_min=None,width_max=None,
        expected=None,actual=actual,error=None,status=e["status"],record_ms=None,reads=e.get("reads"))
    if pre!=stored:raise ValueError("saved pre-confirm record mismatch")
    if not pre:
        if actual is not None:raise ValueError("missing pre-confirm decision")
        return result
    prior=predict(fixed,e['seed'],e['story_presses'],e.get('signature'),t)
    if dict(prior,before_confirm_ms=pre['before_confirm_ms'])!=stored:raise ValueError("forecast changed")
    result.update(status=pre["kind"],record_ms=pre['before_confirm_ms'],spans=pre.get("spans"),
        indices=pre.get("indices"),expected=pre["forecast"])
    rfu={p.get("rfu") for p in t if p.get("label") in STAGES or p.get("edge") or p.get("timer_marker")}
    result["rfu"]=1 if rfu=={1} else None
    if 'last_range' in pre:result["width_min"],result["width_max"]=pre["last_range"]
    if actual is None:return dict(result,status="missing_result")
    if rfu!={1} or not e.get("identity_verified") or (e["player"],e["gender"])!=("A","male"):
        return dict(result,status="unverified_context")
    if pre["forecast"] is None:return result
    deviation=delta(actual,pre["forecast"])
    if pre["kind"]=="baseline":status="baseline_repeat" if deviation==0 else "baseline_changed"
    elif pre["kind"]=="prediction":status="conditional_hit" if deviation==0 else "prediction_miss"
    else:raise ValueError("unknown class")
    return dict(result,error=deviation,status=status)

def markers(e):
    s=relative(e)
    for m in e["timeline"]:
        if "timer_marker" not in m:continue
        start=m["timer_marker"]=="进取名"
        steps=game_steps(e["seed"],m["rng"],9000)
        pos=s["key_indices"][0 if start else -1] if s else None
        diff=steps-pos if steps is not None and pos is not None else None
        after=game_steps(int(e["tid"]),m["rng"],100) if not start and e.get("tid") is not None else None
        yield dict(trial=e['round'],edge="start" if start else "read",vb=m["vb"],
                   consistent=m["consistent"],rfu=m["rfu"],vcount_before=m["vcount_before"],
                   vcount_after=m["vcount_after"],vcount_intr=m["intr"],after_ms=m["after_ms"],rtt=m["rtt"],
                   calls_after_key=diff,calls_after_tid=after,virtual_cycle=None)

def evaluate(source=SOURCE):
    verify_plan()
    frozen=json.loads((OUT/"alignment_plan.json").read_text())
    plans=source.with_suffix(".plans.ndjson")
    predictions=source.with_suffix(".predictions.ndjson")
    if read_lines(plans)!=frozen:raise ValueError("plan differs from frozen hash")
    pre=read_lines(predictions)
    lookup={r["round"]:r for r in pre}
    if len(pre)!=len(lookup):raise ValueError("duplicate")
    events=read_lines(source)
    if len(events)!=4:raise ValueError("not all four attempts complete")
    files=[OUT/"alignment_plan.json",plans,predictions,source]
    digests="".join(hashlib.sha256(p.read_bytes()).hexdigest()+"  "+p.name+"\n" for p in files if p.exists())
    if (OUT/"fixed_console.sha256").read_text()!=digests:raise ValueError("source changed")
    rows=[score(f,e,lookup.pop(e["round"],None)) for f,e in zip(frozen,events)]
    if lookup:raise ValueError("extra forecasts")
    write_csv(OUT/"fixed_console.csv",rows)
    mark=[r for e in events for r in markers(e)]
    if mark:write_csv(OUT/"fixed_markers.csv",mark)
    presses=[dict(trial=e["round"],stage=p.get("label",p.get("edge")),kind='down' if p.get('label') else 'extra',
            **{k:p.get(k) for k in ("vb","keys","held","repeat","arrow","cursor","consistent","rng_pre","rng","rfu","rtt","after_ms")})
        for e in events for p in e["timeline"] if p.get("label") in STAGES or p.get("edge")]
    if presses:write_csv(OUT/"fixed_presses.csv",presses)
    for r in rows:print(r)
    return rows

if __name__=="__main__":evaluate()