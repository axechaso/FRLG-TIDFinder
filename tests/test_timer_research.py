"""Offline regression checks. No game or device is opened."""
from unittest import TestCase
from experiments.timer_usb_audit import bracket
from experiments.timer_search import solve,search
from experiments.timer_extend import coverage
from experiments.timer_refine import records
from experiments.timer_predict import frozen, OUT, json
from experiments.timer_marker import step_rng

class ResearchTests(TestCase):
    def test_coherent_packet_can_have_old_keys(self):
        row=dict(consistent=True,label='START',held=8,keys=8,vb=5525,repeat=16)
        self.assertEqual(bracket(row),('new',5524,5525))
        self.assertEqual(bracket(dict(row,keys=0,repeat=15)),('repeat',5523,5524))
        for change in [dict(consistent=False),dict(held=0),dict(repeat=15),dict(keys=0)]:
            self.assertIsNone(bracket(dict(row,**change)))

    def test_frozen(self):
        self.assertEqual(frozen(records("fit")),json.loads((OUT/"frozen.json").read_text()))
        self.assertEqual(coverage()[0],65536) # Candidate arithmetic only.
        with self.assertRaises(ValueError):search([-1])
        with self.assertRaises(ValueError):search([65536])

    def test_local_inverse(self):
        for lo in (0,11171,65528):
            for i in range(16):
                a=dict(start_phase=12,tid=(lo+i)%65536)
                for j in range(16):
                    c=dict(start_phase=12,lower_tid=lo,target=(lo+j)%65536)
                    r=solve(c,a)
                    if i==j:
                        self.assertEqual(r["status"],"already_in_anchor")
                        self.assertIsNone(r["width"])
                    else:
                        self.assertEqual(r['predicted_tid'],c['target'])
                        self.assertEqual(r["status"],"predicted")
                        self.assertTrue(all(2<=h<=16 for h in r["press_frames"]))
        self.assertEqual(solve(dict(start_phase=1,lower_tid=0,target=0),dict(start_phase=1,tid=65535))['status'],'off_window')

    def test_console_transitions(self):
        s=records('usb_scanlines')
        self.assertEqual(len(s),16)
        for i in range(0,len(s),4):
            _,a,b,c=s[i:i+4]
            for u,v in ((a,b),(b,c)):
                n=v['vb']-u['vb']
                self.assertEqual(step_rng(u['rng'],2*n),v['rng'])
                self.assertNotEqual(step_rng(u['rng'],n),v['rng'])

    def test_same_vb_stale_packet(self):
        from experiments.timer_fresh import establish,fresh
        pre=2202458166
        a=(5395,pre,pre,5395)
        post=step_rng(pre,2)
        b=(5395,post,post,5395)
        anchor=establish(a,b)
        self.assertIsNotNone(anchor)
        self.assertIsNone(establish(a,a))
        self.assertFalse(fresh(anchor,b,False))
        self.assertFalse(fresh(anchor,a,True))
        self.assertTrue(fresh(anchor,b,True))
        self.assertFalse(fresh(anchor,(5395,pre,post,5395),True))

    def test_transfer(self):
        from experiments.timer_console import frozen
        p=frozen()
        self.assertEqual([v["hold_ms"] for v in p],[50,100,100,50])
        self.assertEqual(p[0]["program"].removesuffix("W50,-A"),p[1]["program"].removesuffix("W100,-A"))
        self.assertTrue(all(v["err"]==0 for v in records("transfer_emulator")))

    def test_wireless_plan(self):
        from experiments.timer_wireless_search import rank
        targets=[12345,65535,0,520,24680,10000]
        p=json.loads((OUT/"wireless_plan.json").read_text())
        self.assertEqual(rank(targets),{int(k):v for k,v in p['pool'].items()})
        self.assertEqual({v["target"] for v in records("wireless_test")},set(targets))
        for v in records("wireless_test"):
            self.assertEqual(v["tid"],v["target"])
            self.assertNotEqual(v["tid"],v["baseline"])

    def test_rfu_relative(self):
        from experiments.timer_relative import distance,verify
        n,skipped=verify()
        self.assertEqual(n,306)
        self.assertEqual(skipped,{(2721,6):19})
        self.assertIsNone(distance(0,174,0,0))
        self.assertEqual(distance(0,174,0,0,6),90)
        self.assertEqual(distance(6536,7707,0,1),588)
        self.assertEqual(distance(6538,7707,1,0),589)
        self.assertEqual(distance(6711,7707,1,0,0),499)

    def test_alignment(self):
        from experiments.timer_alignment import plan
        self.assertEqual(json.loads((OUT/"alignment_plan.json").read_text()),json.loads(json.dumps(plan())))
        for p in plan():
            now=0
            down=[];width=[]
            for part in p["program"].split(' ')[1].split(','):
                if part.startswith('+'):down.append(now-100)
                elif part.startswith('-'):width.append(now-100-down[-1])
                else:now+=int(part[1:])
            self.assertEqual(down,p["on_ms"])
            self.assertEqual(width,[50,50,50,p["hold_ms"]])

    def test_replay_public_id(self):
        s=records("continuous")+records("wireless_continuous")
        self.assertEqual(len(s),12)
        self.assertEqual({r['target'] for r in s},{0,520,10000,12345,24680,65535})
        for r in s:
            self.assertEqual(r['ram_player_tid'],r['target'])
            self.assertEqual(r['ram_player_tid'],(r['read']-r['start'])%65536)
            self.assertEqual(r['f2'],r['elapsed_vb'])
