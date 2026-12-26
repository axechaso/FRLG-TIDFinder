"""Offline timing plan for a possible follow-up. No USB commands are sent.
The second and third diagnostic hypotheses use older samples, not unseen controls.
"""
from experiments.timer_relative import STAGES, relative
from experiments.timer_console import frozen, PLAN
from experiments.timer_inverse import OUT,write_once,delta
import json

# Calibrated on previous rounds only. Press indices refer to the RFU route,
# adjusted by two calls per held frame. The target is fixed before any tests.
ROUTES=[
    ([6536,6709,6789,7705],50,11171,11172),
    ([6538,6711,6791,7707],50,11046,11047),
    ([6536,6709,6791,7707],100,28489,28488)]
def plan():
    # Same four edges in both arms, with small compensation for the later
    # buttons. Each interval is measured from the initial A down.
    return [dict(p,program=p["program"].replace("W616,","W612,").replace("W7584,","W7582,"),
                 mode="alignment",on_ms=[0,1500,2162,9794],
                 hypotheses=ROUTES,require_signature=PLAN['signature'],story_count=46)
            for p in frozen()]

def classify(e):
    if e.get("tid") is None:return e.get("status","no_tid")
    if e.get('seed')!=0x2cee or e.get("identity_verified") is not True:return "wrong_identity_or_seed"
    if list(e.get("signature") or [])!=PLAN["signature"] or e.get("story_presses")!=46:return "wrong_context"
    s=relative(e)
    if not s:return "incomplete"
    for idx,hold,known,pred in ROUTES:
        if s["key_indices"]!=idx:continue
        if hold==e["hold_ms"]:return "calibration_same" if int(e["tid"])==known else "calibration_changed"
        return "conditional_exact" if int(e["tid"])==pred else "conditional_miss"
    return "route_changed"

if __name__=="__main__":
    write_once(OUT/"alignment_plan.json",plan())