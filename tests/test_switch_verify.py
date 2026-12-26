import csv
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from experiments import switch_verify as verify, switch_search as model
from finder import write_json


class EvidenceTests(unittest.TestCase):
    def setUp(self):
        self.point=model.Route(2577,895,107,3.5,False,338274,"Axen","male")
        self.route=model.Candidate(2577,895,107,"console",watch=False,beat=338274,player="Axen")
        self.miss=dict(file="a",round=1,target=0,estimate="00000",tid="00107",status="未命中",
                       player="Axen",gender="male",prior=True,eligible=True,identity_verified=True,
                       f1=2577,f2=895,seed=model.SEED,adjust=3.5,watch=False,source="phase",beat=338274)
        self.hit=dict(self.miss,file="b",target=107,estimate="00107",status="命中",source="console")
        self.points={("a",1):self.point,("b",1):self.point}

    def test_previous_reading_and_replay_are_distinct(self):
        first=verify.Ledger({("a",1):self.point},[self.miss])
        self.assertEqual(first.status(self.route).label,"实机读到")
        self.assertEqual(first.status(replace(self.route,estimate=0)),verify.Evidence(1,0,1,0))
        self.assertEqual(list(first.verified()),[])
        second=verify.Ledger(self.points,[self.miss,self.hit,self.hit])
        self.assertEqual(second.status(self.route),verify.Evidence(2,2,1,1))
        self.assertTrue(second.status(self.route).confirmed)
        self.assertEqual(len(list(second.verified())),1)

    def test_changed_identity_adjustment_or_result_has_no_credit(self):
        for key,val in (("seed",0),("identity_verified",False),("prior",False),("eligible",False),
                        ("estimate",1),("watch",True),("gender","female"),("player","AXEN"),
                        ("status","已是目标"),("adjust",4),("f1",2580),("tid","00000")):
            with self.subTest(key=key):
                book=verify.Ledger(self.points,[dict(self.hit,**{key:val})])
                self.assertEqual(book.status(self.route).exact,0)
                self.assertFalse(list(book.verified()))

    def test_one_tid_in_two_names_is_one_number(self):
        more=replace(self.point,player="Aron")
        book=verify.Ledger({("b",1):self.point,("c",1):more},[self.hit,dict(self.hit,file="c",player="Aron")])
        rows=list(book.verified())
        self.assertEqual(len(rows),2)
        self.assertEqual(len({c.estimate for c,_ in rows}),1)
        self.assertTrue(all(item.label=="目标命中" for _,item in rows))

    def test_local_failed_plan_overrides_same_bundled_round(self):
        with TemporaryDirectory() as f, patch.object(verify,"snapshot",return_value=[dict(self.hit,prior=False)]):
            file=Path(f)/"profile.json"
            write_json(file,[self.miss,self.hit])
            rows=verify.trials(Path(f),file)
            self.assertEqual(len(rows),2)
            self.assertFalse(list(verify.Ledger(self.points,rows).verified()))

    def test_exports_do_not_confuse_readout_and_hit(self):
        with TemporaryDirectory() as f:
            file=Path(f)/"x.csv"
            model.export(file,[replace(self.route,hits=1,total=1)],verify.Ledger({("a",1):self.point},[self.miss]))
            with file.open(encoding="utf-8-sig") as stream:
                row=next(csv.DictReader(stream))
            self.assertEqual((row["实机出现次数"],row["是否已有实机命中"],row["实机验证状态"]),("1","否","实机读到"))
            verify.export(file,[self.miss,self.hit])
            with file.open(encoding="utf-8-sig") as stream:
                rows=list(csv.DictReader(stream))
            self.assertEqual([r["环形偏差"] for r in rows],["107","0"])
            self.assertEqual([r["目标TID"] for r in rows],["00000","00107"])

    def test_matching_f2_residues_need_consistent_readings(self):
        a=model.Route(2673,900,27346,3.5,True,338274)
        b=replace(a,f2=588,observed=11171)
        c=replace(a,player="Leaf",gender="female",watch=False,observed=27320)
        d=replace(c,player="Leap")
        def values(*points):
            return list(model.paired_predictions(points,"Red","female"))
        self.assertEqual(values(a,b,c),[])
        self.assertEqual(values(a,b,c,replace(d,observed=27220)),[])
        self.assertEqual(values(a,replace(b,f2=589),c,d),[])
        self.assertEqual(values(a,replace(b,watch=False),c,d),[])
        self.assertEqual(values(a,replace(b,beat=338392),c,d),[])
        self.assertEqual(values(a,b,c,d,replace(c,f2=588,player="Red",observed=11174)),[])
        guess,=values(a,b,c,d)
        self.assertEqual((guess.f1,guess.f2,guess.estimate,guess.source,guess.hits),(2673,588,11145,"paired",0))
        picked=model.search(11145,player="Red",gender="female",data=[a,b,c,d],limit=1)
        self.assertEqual(picked,[guess])
