from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
import json

from experiments import switch_cold as cold
from experiments import switch_metrics, switch_phase, switch_easycon
from switch_usb import StopTest


class Calibration(TestCase):
    def test_bounded_grid_counts_restarts(self):
        seq=iter((False,True,True,False,True,True))
        rows=[]
        def trial(seed,**kw):
            self.assertTrue(kw["locked"])
            self.assertIsNone(kw["target"])
            kw["notify"]({"round":1})
            return next(seq)
        with patch.object(cold,"run",side_effect=trial) as mock:
            self.assertTrue(cold.collect_grid(seed=1,auto=True,attempts=7,f1=2673,f2=587,notify=rows.append,report=lambda s:None))
        self.assertEqual([r["round"] for r in rows],[1,2,3,4,5,6])
        self.assertEqual([(call.kwargs["f1"],call.kwargs["f2"]) for call in mock.call_args_list],
                         [(2673,587),(2673,587),(2673,588),(2681,579),(2681,579),(2681,580)])
        with patch.object(cold,"run",return_value=False) as mock:
            self.assertFalse(cold.collect_grid(seed=1,auto=True,attempts=4,f1=2673,f2=587,report=lambda s:None))
            self.assertEqual(mock.call_count,4)
        with self.assertRaises(ValueError):cold.collect_grid(seed=1,auto=False,attempts=9,f1=2673,f2=587)
        self.assertEqual(cold.rectangle(2440,576)[-1],(2448,569))
        with self.assertRaises(ValueError):cold.rectangle(2440,180)
        with self.assertRaises(ValueError):cold.run(0x2cee,adjust=3.25)

    def test_button_age_bounds_and_ambiguity(self):
        self.assertEqual(cold.observed_press(56,1,1,1,16,16),56)
        self.assertEqual(cold.observed_press(56,0,1,1,15,16),55)
        self.assertEqual(cold.observed_press(56,0,8,8,38,40),54)
        self.assertIsNone(cold.observed_press(56,0,0,8,38,40))
        self.assertIsNone(cold.observed_press(56,0,8,8,10,40))
        self.assertIsNone(cold.observed_press(56,0,8,8,40,40))
        self.assertEqual(cold.game_steps(1,1103515245+24691),1)
        self.assertIsNone(cold.game_steps(1,None,5))

    def test_signature_cannot_learn_from_result(self):
        def sample(beat):
            return {"scheduled":3824,"task":"08133B9D","sound":{"song":0x086CFEB4,"step":118,"beat_origin":beat,
                                                                 "pcm_origin":5,"c15_origin":12}}
        intro=[sample(k) for k in (273450,299130,326610)]
        for row,song in zip(intro,switch_phase.INTRO_MUSIC):
            row["sound"]["song"]=song
        route=intro+[sample(338274),sample(338274)]
        self.assertIsNone(switch_phase.before_name(route[1:]))
        entry=dict(sample(338392),task="08133C5D",command="clickSeq")
        self.assertEqual(switch_phase.before_name(route+[entry,sample(338392)]),(338274,5,12,273450,299130,326610))
        self.assertIsNone(switch_phase.before_name(intro+[sample(338392),sample(338274)]))
        prior=[(0x2cee,106,2673,588,False,46,338274,5,12,273450,299130,326610,11171)]
        e=dict(target_seed=0x2cee,index=106,planned_f1=2673,planned_f2=588,watch=False,target=42)
        self.assertEqual(switch_phase.predict(prior,e,46,route)["phase_estimate"],"11171")
        self.assertIsNone(switch_phase.predict(prior,e,47,route)["phase_estimate"])
        self.assertIsNone(switch_phase.predict(prior,dict(e,watch=True),46,route)["phase_estimate"])
        self.assertEqual(switch_phase.target_signatures(prior,0x2cee,106,2673,588,False,11171),
                         {(46,338274,5,12,273450,299130,326610)})
        three=prior+[(0x2cee,106,2681,579,False,46,338274,5,12,273450,299130,326610,44645),
                     (0x2cee,106,2681,580,False,46,338274,5,12,273450,299130,326610,14319)]
        plan=switch_phase.predict(three,dict(e,planned_f2=587),46,route)
        self.assertEqual((plan["phase_method"],plan["phase_estimate"]),("cross","41497"))
        self.assertIsNone(switch_phase.predict(three,dict(e,planned_f2=587),47,route)["phase_estimate"])

    def test_stats_do_not_credit_an_unpaired_or_skipped_trial(self):
        with TemporaryDirectory() as d:
            p=Path(d)/"coldtid-1.jsonl"
            plan=dict(round=1,mode="cold_switch",index=106,target_seed=0x2cee,adjust=4,planned_f1=2673,
                      planned_f2=587,watch=False,prior_counts={"00123":1},estimate="00123")
            records=[dict(plan,seed=0x2cee,tid='00123'),dict(plan,round=2,seed=0x7604),
                     dict(plan,round=3,seed=0x2cee,tid='00123')]
            p.write_text("".join(json.dumps(r)+"\n" for r in records))
            p.with_suffix(".plans.ndjson").write_text(json.dumps(plan)+"\n"+json.dumps(dict(plan,round=2))+"\n")
            data=switch_metrics.export(Path(d)/"results.csv",Path(d))
            self.assertEqual([r["命中"] for r in data],[1,None,None])

    def test_easycon_absolute_times_and_scene_guard(self):
        class Context:
            def __init__(self):self.t=0;self.pressed=[]
            def is_running(self):return True
            def wait(self,sec):self.t+=sec
            def press(self,k,ms):
                self.pressed.append((round(1000*self.t),k,ms))
                self.wait((ms+2)/1000)
        ctx=Context()
        switch_easycon.play(ctx,lambda s:True,clock=lambda:ctx.t,sleep=ctx.wait)
        self.assertEqual(ctx.pressed,[(p.ms,p.key,p.hold_ms) for p in switch_easycon.route()])
        self.assertEqual(len(ctx.pressed),51)
        ctx=Context()
        with self.assertRaises(RuntimeError):
            switch_easycon.play(ctx,lambda s:s=="说明末页",clock=lambda:ctx.t,sleep=ctx.wait)
        self.assertEqual(len(ctx.pressed),47)
        self.assertNotIn("PLUS",[k for ms,k,hold in ctx.pressed])

