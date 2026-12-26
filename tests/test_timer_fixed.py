"""Only local fixtures, no Switch/ROM, no additional launches."""
import unittest
import json
from experiments.timer_refine import records
from experiments.timer_fixed_run import verify_plan,OUT,EXPECTED,STAGES,predict,PLAN
from experiments.timer_fixed_score import score
from experiments.timer_edge_bounds import interval
from experiments.timer_marker import step_rng
from experiments.timer_inverse import delta,FRAME

class FixedExperimentTests(unittest.TestCase):
    def setUp(self):
        self.plan=json.loads((OUT/'alignment_plan.json').read_bytes())
        self.timeline=[]
        for i,(name,k) in enumerate(zip(STAGES,(6536,6709,6789,7705))):
            rng=step_rng(0x2cee,k)
            key=8 if name=='START' else 1
            self.timeline.append(dict(label=name,consistent=True,rfu=1,keys=key,held=key,
                repeat=40 if not i else 16,vb=(5394,5484,5524,5982)[i],rng_pre=rng,rng=rng))

    def prediction(self,n=1):
        return predict(self.plan[n],0x2cee,46,PLAN['signature'],self.timeline)

    def test_forecast_frozen(self):
        verify_plan()
        self.assertEqual([p['hold_ms'] for p in self.plan],[50,100,100,50])
        self.assertEqual(self.prediction(0)['kind'],'baseline')
        self.assertEqual(self.prediction()['forecast'],11172)
        self.assertEqual(self.prediction()['kind'],'prediction')
        self.timeline.append(dict(timer_marker="结束 A",rng=55555,vb=6010))
        self.assertEqual(self.prediction()['forecast'],11172)
        self.timeline[1]['rfu']=0
        self.assertIsNone(self.prediction()['forecast'])
        self.timeline[1]['rfu']=1
        self.timeline[1]['rng_pre']=1234
        self.assertIsNone(self.prediction()['forecast'])

    def test_changed_score_refused(self):
        p=self.plan[1]
        pre=dict(self.prediction(),before_confirm_ms=140)
        e=dict(p,tid="11173",story_presses=46,identity_verified=True,player="A",gender="male",
            seed=0x2cee,signature=PLAN['signature'],pre=pre,timeline=self.timeline,status='read')
        self.assertEqual(score(p,e,pre)['status'],'prediction_miss')
        self.assertEqual(score(p,e,pre)['error'],1)
        altered=dict(pre,forecast=11173)
        with self.assertRaises(ValueError):score(p,dict(e,pre=altered),altered)
        self.assertEqual(score(p,dict(e,tid="11172"),pre)['status'],'conditional_hit')
        with self.assertRaises(ValueError):score(p,dict(e,hold_ms=50),pre)

    def test_edges_and_width(self):
        rows=records('fixed_edges')
        self.assertEqual(len({r["checkpoint"] for r in rows}),1)
        self.assertEqual(len({r["start"] for r in rows}),1)
        for r in rows:
            self.assertEqual(r['tid'],(r['read']-r['start'])%65536)
            self.assertEqual(r['tid'],(FRAME*r['n']+r['read_phase']-r['start_phase'])%65536)
            self.assertEqual(r['stop']-r['read'],54)
        self.assertEqual([r["d_tid"] for r in rows],[0,1,1,0,17359,17360])
        self.assertEqual([r["d_read"] for r in rows],[0,1,1,0,-1393,-1392])

    def test_rejected_prerequisites(self):
        f=self.plan[1]
        self.assertIsNone(predict(f,0x2cee,47,PLAN["signature"],self.timeline)["forecast"])
        self.assertIsNone(predict(f,0xe475,46,PLAN["signature"],self.timeline)["forecast"])
        sig=PLAN["signature"].copy()
        sig[3]+=120
        self.assertIsNone(predict(f,0x2cee,46,sig,self.timeline)["forecast"])

    def test_maintain_width_uncertainty(self):
        from experiments.timer_fixed_compare import widths
        a=dict(last_min=2,last_max=4)
        b=dict(last_min=6,last_max=8)
        self.assertEqual(widths(b,a),(2,6,[1,2,6,7,12]))
        self.assertIsNone(widths(b,dict(a,last_max=None)))

    def test_console_ledger(self):
        rows=records("fixed_console")
        self.assertEqual([r["trial"] for r in rows],[1,2,3,4])
        self.assertEqual([r["seed"] for r in rows],["2CEE"]*4)
        self.assertEqual([r["status"] for r in rows],
            ["流程偏帧","context_mismatch","prediction_miss","baseline_repeat"])
        self.assertEqual([r["expected"] for r in rows],["","",11172,11171])
        self.assertEqual([r["actual"] for r in rows],["",11207,11171,11171])
        self.assertEqual(rows[2]["error"],-1)
        self.assertEqual(rows[2]["indices"],rows[3]["indices"])
        self.assertTrue(rows[2]["width_min"]>rows[3]["width_max"])
        for row in records("fixed_diagnostics"):
            self.assertEqual(row["marker_frames"],588)
            self.assertEqual(row["ns_start_cycle"],"")
            self.assertEqual(row["ns_read_cycle"],"")
            self.assertEqual((row["estimated_phase_difference"]+588*FRAME)%65536,row["tid"])

    def test_scanline_resolution(self):
        self.assertEqual(interval(198),(46816,48047))
        self.assertEqual(interval(200),(49280,50511))
        self.assertRaises(ValueError,interval,228)
        self.assertRaises(ValueError,interval,150)
