import csv
from contextlib import nullcontext
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock,patch

import named_finder as local
from experiments import switch_easycon as easy, switch_name as names, switch_search as search
from experiments import switch_target as target
from switch_usb import Session,StopTest


class NamedRoutes(TestCase):
    def test_name_and_gender_inputs(self):
        for s in ["A","Z9Z9Z9Z","aAaAaAa","Leaf","FIRE123","0"]:
            self.assertEqual(names.decode(names.encode(s).ljust(8,b"\xff")),s)
        for s in ["",None,"12345678","あ","A B"," A","A\n","１２"]:
            with self.assertRaises(ValueError):names.check(s)
        for s in ["","Girl",1,None]:
            with self.assertRaises(ValueError):names.check_gender(s)
        self.assertEqual(names.gender_arg("女"),"female")
        self.assertEqual(names.gender_arg("男"),"male")

    def test_actual_character_and_page_times(self):
        self.assertEqual(names.controls("A"),(90,130,()))
        self.assertEqual(names.controls("Leaf"),(168,595,(208,)))
        self.assertEqual(names.controls("FIRE123"),(155,853,(534,582)))
        for name,count in [("A",0),("Ash",1),("FIRE123",2),("AaA",3),("1A1A1A1",11)]:
            page=names.controls(name)[2]
            self.assertEqual(len(page),count)
            self.assertEqual(search.phase_shift(name),count*2%8)
            minimum=names.minimum(name)
            self.assertEqual(names.events(name,minimum)[-1],(minimum,"A"))
            with self.assertRaises(ValueError):names.events(name,minimum-1)
            self.assertTrue(all(chunk.command()[1]<=4.6 for chunk in names.script(name)))

    def test_confirmation_checks_both_name_and_sex(self):
        obj=Session(Mock())
        obj.game=SimpleNamespace(jp=False,rng=1)
        obj.wait_state=Mock(return_value=SimpleNamespace(vb=10,stage="名字确认",word=0))
        obj.sample=Mock(return_value=SimpleNamespace(vb=15,stage="名字确认",word=0,pointer=55))
        obj.pause=obj.guard=Mock()
        for name,gender,ok in [("Leaf","female",True),("Leaf","male",False),("LEAF","female",False)]:
            obj.link.read.side_effect=[bytes.fromhex("50450202"),names.encode("Leaf").ljust(8,b"\xff")+b"\x01"]
            if ok:self.assertEqual(obj.confirm_result(55,expected_name=name,expected_gender=gender),0)
            else:
                with self.assertRaises(StopTest):obj.confirm_result(55,expected_name=name,expected_gender=gender)

    def test_readonly_identity_uses_active_name_and_gender(self):
        obj=Session(Mock())
        obj.game=SimpleNamespace(jp=False,rng=1,char="A")
        obj.wait_state=Mock(return_value=SimpleNamespace(vb=10,stage="名字确认",word=27320))
        obj.sample=Mock(return_value=SimpleNamespace(vb=15,stage="名字确认",word=27320,pointer=55))
        obj.pause=obj.guard=Mock()
        header=names.encode("Leap").ljust(8,b"\xff")+b"\x01"
        obj.link.read.side_effect=[bytes.fromhex("50450202"),header,header]
        self.assertEqual(obj.confirm_result(55,expected_name=None),27320)
        self.assertEqual((obj.confirmed_name,obj.confirmed_gender),("Leap","女"))
        obj.link.read.side_effect=[bytes.fromhex("50450202"),header,header[:8]+b"\x00"]
        with self.assertRaises(StopTest):obj.confirm_result(55,expected_name=None)

    def test_different_gender_and_name_never_share_hit_or_key(self):
        f=search.Route(2673,900,27320,watch=False,beat=338274,player="Leaf",gender="female")
        data=[f,replace(f,gender="male",observed=8888),replace(f,player="LEAF",observed=7777)]
        result=search.search(27320,player="Leaf",gender="female",data=data)
        self.assertEqual((result[0].hits,result[0].total,result[0].source),(1,1,"console"))
        self.assertEqual(len({x.key for x in result}),len(result))
        for p,g in [("Leaf","male"),("LEAF","female"),("A","male")]:
            r=search.search(27320,player=p,gender=g,data=data)[0]
            self.assertFalse(r.hits)
            self.assertNotEqual(r.key,result[0].key)
        t=search.name_table("Leaf",gender="female")
        self.assertIsNone(t.at(t.first,t.early-1))
        self.assertIsNotNone(t.at(4200,36000))
        with self.assertRaises(ValueError):search.search(0,player="Leaf",table=t)
        with self.assertRaises(ValueError):search.search(0,player="Leaf",gender="female",high=644)

    def test_all_eight_gender_phase_combinations_cover_public_tid_range(self):
        # Intersect the legal end-frame ranges for all F1s. Bit i means
        # normalized clock i occurs at least once within that intersection.
        mask=(1<<65536)-1
        for gender in ("male","female"):
            for name in ("B","b","1","aA"):
                table=search.name_table(name,gender=gender)
                self.assertTrue(table.derived)
                buckets=[0]*8
                for y in range(table.last+4000,table.first+36001):
                    buckets[y%8]|=1<<table.stop[y-table.first-table.anchor]
                seen=0
                for i,st in enumerate(table.start):
                    for mod,bits in enumerate(buckets):
                        cost=1700*((mod-table.first-i)%8==table.phase[i])
                        d=(st-cost)&65535
                        seen|=(bits>>d)|((bits<<(65536-d))&mask)
                    if seen==mask:break
                self.assertEqual(seen.bit_count(),65536)
                for word in (0,65535):
                    x,d=next(table.matches(word,table.early,36000))
                    self.assertEqual(table.at(x,d),word)

    def test_other_names_can_only_supply_an_unconfirmed_timing_hypothesis(self):
        ref=search.Route(2673,900,27320,watch=False,beat=338274,player="Leaf",gender="female")
        self.assertEqual(search.layout_signature("Leaf"),search.layout_signature("Leap"))
        self.assertNotEqual(search.layout_signature("Leaf"),search.layout_signature("Blue"))
        self.assertFalse(list(search.layout_predictions([ref],"Leap","female")))
        self.assertFalse(list(search.layout_predictions([ref,ref],"Leap","male")))
        self.assertFalse(list(search.layout_predictions([ref,replace(ref,observed=3)],"Leap","female")))
        c=search.search(27320,data=[ref,ref],player="Leap",gender="female",limit=1)[0]
        self.assertEqual((c.source,c.hits,c.total,c.player),("layout",0,0,"Leap"))
        wrong=replace(ref,player="Leap",observed=9999)
        self.assertFalse(list(search.layout_predictions([ref,ref,wrong],"Leap","female")))
        self.assertFalse(list(search.layout_predictions([ref,ref,wrong],"Leax","female")))

    def test_change_in_case_is_an_unconfirmed_page_hypothesis(self):
        ref=search.Route(2673,587,58797,watch=False,beat=338274,player="A",gender="male")
        c=next(search.page_predictions([ref],"a","male"))
        self.assertEqual((c.estimate,c.source,c.hits,c.total),(57097,"page",0,0))
        self.assertEqual(c.basis,(("A",58797,-1700),))
        self.assertFalse(list(search.page_predictions([ref],"a","female")))
        self.assertFalse(list(search.page_predictions([replace(ref,f2=588)],"a","male")))
        self.assertFalse(list(search.page_predictions([ref,replace(ref,player="a")],"a","male")))
        self.assertFalse(list(search.page_predictions([ref,replace(ref,observed=1)],"a","male")))

    def test_export_reports_dynamic_buttons(self):
        row=search.Candidate(2673,900,0,"phase",player="Leaf",gender="female")
        with TemporaryDirectory() as tmp:
            dest=Path(tmp)/"x.csv"
            search.export(dest,[row])
            with dest.open(encoding="utf-8-sig") as f:r=next(csv.DictReader(f))
            self.assertEqual((r["候选TID"],r["性别"],r["首字"],r["START"]),("00000","女","168","595"))
            self.assertEqual(r["SELECT帧(F2相对)"],"208")
            self.assertIn("208:MINUS",r["键盘操作(F2相对)"])
            self.assertEqual(r["是否已有实机命中"],"否")

    def test_local_export_is_an_independent_button_timeline(self):
        from experiments.replay_named_csv import read_export
        result=local.Result(0,"Leaf","female",3242,834,0,20)
        with TemporaryDirectory() as folder:
            path=Path(folder)/"local.csv"
            local.export(path,result)
            tid,name,gender,keys=read_export(path)
            self.assertEqual((tid,name,gender),(0,"Leaf","female"))
            self.assertEqual(keys[-1],(5048,"A"))
            self.assertIn((2942,"DOWN"),keys)
            path.write_text(path.read_text(encoding="utf8").replace(",SELECT,1",",DOWN,1"),encoding="utf8")
            with self.assertRaises(ValueError):read_export(path)

    def test_named_retries_keep_all_inputs_and_report_rejects_changed_plan(self):
        with TemporaryDirectory() as folder,patch("switch_usb.DATA",Path(folder)), \
                patch.object(target.switch_home,"relaunch"),patch.object(target.cold,"Cold") as create:
            trial=create.return_value
            trial.sample_at.return_value=(SimpleNamespace(ptr=target.soft.MENU),0)
            trial.title_press.return_value=target.SEED
            def result(row,seed,*,f1,f2,watch,player,gender):
                self.assertEqual((player,gender),("Leaf","female"))
                self.assertGreaterEqual(f2,names.minimum(player))
                return dict(planned_base=target.BASE,player=player,gender=gender,identity_verified=True,
                            tid="00000" if trial.to_name.call_count==2 else "00012",
                            split=True,keyboard_reads=4*watch+1)
            trial.to_name.side_effect=result
            events=[]
            self.assertTrue(target.run(0,attempts=2,player="Leaf",gender="female",notify=events.append,
                report=lambda m:None,connector=lambda:nullcontext(SimpleNamespace(read_calls=0)),book=[]))
            self.assertNotEqual(events[0]["route"],events[1]["route"])
            self.assertEqual([r["status"] for r in target.report_rows(Path(folder))],["未命中","命中"])
            path=next(Path(folder).glob("*.plans.ndjson"))
            path.write_text(path.read_text(encoding="utf8").replace("female","male"),encoding="utf8")
            self.assertEqual([r["status"] for r in target.report_rows(Path(folder))],["未核对","未核对"])
            self.assertIsNone(search.sample(dict(events[0],gender="male")))

    def test_easycon_and_natural_routes(self):
        f=easy.route(2673,900,player="Leaf",gender="female")
        self.assertEqual(f[44].key,"DOWN")
        self.assertEqual(f[44].ms,800+43*400)
        self.assertEqual(f[45].key,"A")
        self.assertEqual(sum(k.key=="MINUS" for k in f),1)
        self.assertTrue(all(k.key in ("UP","DOWN","RIGHT","LEFT","PLUS","MINUS","A") for k in f))
        self.assertEqual(f[-1].ms,59550)
        timeline=dict(local.timeline("Leaf","female",3242,834))
        self.assertEqual((timeline[2942],timeline[2952],timeline[4214]),("DDOWN","A","A"))
        self.assertEqual((timeline[4422],timeline[4809],timeline[5048]),("MINUS","PLUS","A"))
        self.assertNotIn("DDOWN",dict(local.timeline("A","male",2450,200)).values())
        p=local.profile_for("Leaf","female")
        self.assertFalse(p.known)
        self.assertTrue(any(r.pair==(3242,834) for r in p.search(0,16)))
        self.assertNotEqual(p.starts,local.profile_for("Leaf","male").starts)
