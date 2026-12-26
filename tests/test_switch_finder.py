import json
from contextlib import nullcontext
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from switch_finder import HardwareBook,Route,TITLE,decode,follow,soft,choose,Counter,StopTest


def sample(value, route):
    r=route
    entry=r.base+r.f1
    events=[("A",i) for i in (181,241,301,361,421,r.base)]
    events += [("进取名 A",entry),("首字 A",entry+r.letter),("START",entry+r.plus)]
    events += [("SELECT",entry+k) for k in r.taps]+[("结束 A",entry+r.f2)]
    return dict(mode="soft_reset",title=TITLE,plugin="2.42",tid=f"{value:05d}",base=r.base,
                entry=entry,confirm=entry+r.f2,f1=r.f1,f2=r.f2,letter=r.letter,start=r.plus,
                select=list(r.taps),trace=[[name,n-1,n-1,n] for name,n in events])


class HardwareSearch(TestCase):
    def test_nearby_is_explicitly_opt_in_even_across_zero(self):
        book=HardwareBook()
        r=Route(1081,2673,587,(180,))
        book.add(r,65535)
        book.add(r,65535)
        book.add(r,22)
        self.assertEqual(book.catalog(),[(65535,2),(22,1)])
        self.assertIsNone(choose(book,0,Counter(),False))
        near=choose(book,0,Counter(),True)
        self.assertEqual((near.route,near.source,near.estimate,near.distance),(r,4,65535,1))
        self.assertNotEqual(choose(book,0,Counter([r]),True).route,r)
        self.assertEqual(book.search(22)[0].source,0)

    def test_already_hit_skips_all_control(self):
        class Found:
            title=soft.EN_FR
            plugin="2.42"
            game=SimpleNamespace(vb=50)
            clock=50
            def __init__(self,*args,**kwargs): pass
            def calibrate(self,automatic): return SimpleNamespace(stage="名字确认")
            def confirm_result(self,task): return 56818
            def execute(self,*args,**kwargs): raise AssertionError("should not reset a hit")
        self.assertTrue(follow(56818,book=HardwareBook.load(root=None),connector=lambda:nullcontext(),
                               runner=Found,report=lambda m:None))

    def test_validated_events(self):
        route=Route(1081,2673,587,(180,))
        row=sample(520,route)
        self.assertEqual(decode(row),(route,520))
        for edit in (dict(title="other"),dict(mode="quick"),dict(select=[]),
                     dict(confirm=0),dict(tid="65536"),dict(trace=[])):
            with self.assertRaises(ValueError):
                decode({**row,**edit})

    def test_real_only_and_variation(self):
        b=HardwareBook()
        a=Route(1081,2673,587,(180,))
        c=Route(1081,2673,587,(181,))
        b.add(a,520)
        b.add(a,521)
        b.add(c,520)
        rows=b.search("00520",include_probes=False)
        self.assertEqual([r.route for r in rows],[c,a])
        self.assertEqual(rows[1].tries,2)
        self.assertEqual(b.search(522,include_probes=False),[])
        self.assertEqual(choose(b,520,Counter([c]),False).route,a)
        self.assertEqual(b.unique,2)

    def test_empty_profile_is_independent_and_replayable(self):
        from experiments.switch_report import events,write_profile
        r=Route(1081,2673,587)
        no_save=dict(sample(2340,r),mode="empty_soft",menu="empty",seed_menu=[558,0x2B8D,0])
        with self.assertRaises(ValueError):
            decode(no_save)
        with self.assertRaises(ValueError):
            decode(dict(no_save,trace=[["新游戏",600,600,601]]+no_save["trace"]),expected_mode="empty_soft")
        with TemporaryDirectory() as folder:
            p=Path(folder)
            paths=[p/"empty-A.jsonl",p/"learn-A.jsonl"]
            for path,event in zip(paths,[no_save,sample(58790,r)]):
                path.write_text(json.dumps(event,ensure_ascii=False)+"\n",encoding="utf8")
            profile=p/"pack.json"
            write_profile(list(events(paths)),profile)
            a=HardwareBook.load(profile,p)
            b=HardwareBook.load(profile,p,menu="empty")
            self.assertEqual(a.catalog(),[(58790,1)])
            self.assertEqual(b.catalog(),[(2340,1)])
            self.assertEqual(b.seed_text(r,2340),"2B8D")
            self.assertEqual(b.zero,6)
            self.assertEqual(b.search(58790,include_probes=False),[])
            self.assertEqual(a.search(2340,include_probes=False),[])
            self.assertEqual(b.search(2340,include_probes=False)[0].route,r)

    def test_no_crossing_screen_or_select_profiles(self):
        b=HardwareBook()
        b.add(Route(1081,2673,587),65530)
        b.add(Route(1081,2673,588),20)
        b.add(Route(1141,2674,586),6)
        b.add(Route(1081,2674,586,(180,)),6)
        self.assertEqual(list(b.crosses()),[])
        b.add(Route(1081,2674,586),6)
        candidate=b.search(32)[0]
        self.assertEqual((candidate.route,candidate.estimate,candidate.source),(Route(1081,2674,587),32,1))

    def test_unknown_numbers_only_proposed(self):
        b=HardwareBook()
        b.add(Route(1081,2673,587),56818)
        for value in (0,1,520,32768,65535):
            rows=b.search(value)
            self.assertTrue(rows)
            self.assertTrue(all(c.source==2 and c.route not in b.records for c in rows))
            self.assertIsNone(choose(b,value,Counter(),False))
            self.assertEqual(len(set(c.route for c in rows)),len(rows))
        with self.assertRaises(StopTest):
            follow(0,book=b,connector=lambda: self.fail("unexpected connection"))

    def test_corrected_rectangle_remains_a_hypothesis(self):
        b=HardwareBook()
        for a,f,t in ((2673,587,58792),(2673,588,11341),(2675,586,39050),(2675,587,58407)):
            b.add(Route(1081,a,f),t)
        self.assertEqual(b.search(30698)[0].source,1)
        b.add(Route(1081,2673,589),28667)
        self.assertEqual(b.corrections(b._points()),{})
        b.add(Route(1081,2673,587,(180,)),56818)
        choice=b.search(18934)[0]
        self.assertTrue(any(c.source==3 and c.estimate==18934 for c in b.crosses()))
        self.assertEqual(choice.source,5)
        self.assertEqual(choice.estimate,b.forward(choice.route).value)
        self.assertEqual(choice.route,Route(1081,2675,585))
        self.assertEqual(b.search(18934,include_probes=False),[])

    def test_portable_profile(self):
        b=HardwareBook.load(root=None)
        self.assertGreater(b.unique,0)
        first=b.search(56818,include_probes=False)[0]
        self.assertIn(first.route.taps,((180,),(180,230)))
        self.assertEqual(first.route.f1,2673)
        self.assertEqual(first.route.f2,587)

    def test_load_verified_and_skip_partials(self):
        with TemporaryDirectory() as tmp:
            r=Route(1081,2673,587,(180,230))
            p=Path(tmp)/"find-1.jsonl"
            p.write_text(json.dumps(sample(0,r))+'\n{"error":"stop"}\n{',encoding='utf8')
            profile=Path(tmp)/"seed.json"
            profile.write_text(json.dumps(dict(title=TITLE,route=1,rows=[
                [p.name,1,r.base,r.f1,r.f2,r.taps,r.letter,r.plus,0]])))
            b=HardwareBook.load(profile,Path(tmp))
            self.assertEqual((b.size,b.skipped),(1,2))
            self.assertEqual(b.search(0)[0].route,r)

    def test_live_reads_override_prediction(self):
        r=Route(1081,2673,587,(180,))
        b=HardwareBook()
        b.add(r,520)
        rows=[]
        class Session:
            title=soft.EN_FR
            plugin="2.42"
            game=SimpleNamespace(vb=50)
            clock=50
            word=0
            def __init__(self,*args,**kwargs): self.notify=kwargs["notify"]
            def calibrate(self,automatic): return SimpleNamespace(stage="取名键盘")
            def execute(self,*args,**kwargs):
                chosen=kwargs["after_story"](1081)
                assert chosen==r.args
                self.word=521 if not rows else 520
                return sample(self.word,r)
            def pause(self,seconds): pass
            def frame(self): return SimpleNamespace(ptr=soft.KEYBOARD,s=SimpleNamespace(word=self.word,stage="名字确认"))
        with TemporaryDirectory() as d,patch("switch_usb.DATA",Path(d)):
            hit=follow(520,5,book=b,runner=Session,connector=lambda:nullcontext(),
                       notify=rows.append,report=lambda s:None)
            self.assertTrue(hit)
            self.assertEqual([v["hit"] for v in rows],[False,True])
            self.assertEqual(b.records[r][520],2)
            self.assertEqual(len(next(Path(d).glob("*.jsonl")).read_text(encoding="utf8").splitlines()),2)

    def test_early_seed_filter_and_ambiguous_results(self):
        book=HardwareBook()
        r=Route(1081,2673,587)
        book.add(r,2356,seed=0x2B9D)
        self.assertEqual(book.seed_plan(r),{"2B9D":"02356"})
        with self.assertRaises(StopTest):
            follow(123,seed_filter=True,book=book,connector=lambda:self.fail("should not connect"))
        calls=[]
        class Trial:
            title=soft.EN_FR
            plugin="2.42"
            game=SimpleNamespace(vb=50)
            clock=50
            def __init__(self,*a,**kwargs):self.notify=lambda event:None
            def calibrate(self,automatic):return SimpleNamespace(stage="取名键盘")
            def pause(self,s): pass
            def execute(self,*args,**kwargs):
                calls.append("menu")
                self.initial_seed=0x2B9D if len(calls)>1 else 0x2BA1
                self.check_seed(self.initial_seed)
                calls.append("enter")
                kwargs["after_story"](1081)
                return dict(sample(2356,r),initial_seed=self.initial_seed)
        with TemporaryDirectory() as d,patch("switch_usb.DATA",Path(d)):
            self.assertTrue(follow(2356,rounds=2,seed_filter=True,book=book,runner=Trial,
                                    connector=nullcontext,report=lambda msg:None))
            events=[json.loads(x) for x in next(Path(d).glob("*.jsonl")).read_text(encoding="utf8").splitlines()]
            self.assertTrue(events[0]["skipped_seed"])
            self.assertEqual(events[1]["seed_estimate"],"02356")
            self.assertEqual(calls,["menu","menu","enter"])
        book.add(r,2357,seed=0x2B9D)
        self.assertEqual(book.seed_plan(r),{})
        self.assertEqual(dict(book.seed_observations(r)[0x2B9D]),{2356:2,2357:1})

    def test_route_constraints(self):
        for f1,f2,taps in [(0,300,()),(2673,119,()),(2400,200,(180,)),(2400,400,(180,200))]:
            with self.assertRaises(ValueError): Route(1081,f1,f2,taps)
