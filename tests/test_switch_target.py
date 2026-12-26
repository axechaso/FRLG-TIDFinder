from contextlib import nullcontext
from dataclasses import replace
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock,patch

from experiments import switch_search as s,switch_target as t,switch_cold as cold
from experiments import switch_sequence as seq,switch_easycon
from switch_usb import StopTest


class Targets(TestCase):
    def test_range_and_real_numbers(self):
        self.assertTrue(seq.allowed(2673,900))
        self.assertTrue(seq.allowed(2440,180))
        self.assertTrue(seq.allowed(36000,36000))
        for x,d in ((2439,588),(2440,179),(2440,36001),(2673,True),(2673,595.1)):
            self.assertFalse(seq.allowed(x,d))
        for num in [0,520,12345,65535]:
            candidates=s.search(num,data=[],limit=50)
            self.assertGreater(len(candidates),5)
            self.assertEqual(len({r.key for r in candidates}),len(candidates))
            for r in candidates:
                self.assertEqual(r.estimate,num)
                self.assertEqual((s.name_table("A").at(r.f1,r.f2)+r.correction)&65535,num)
                self.assertEqual(r.source,"model")
                self.assertEqual(r.total,0)
                self.assertEqual(r.hits,0)
        for bad in ("-1","99999","000001","１２３４５",65536):
            with self.assertRaises(ValueError):s.search(bad)

    def test_table_references_and_non_circular_projection(self):
        r=lambda x,d,z:s.Route(x,d,z,beat=338274)
        table=s.clocks()
        self.assertEqual(table.at(table.first,588),21793)
        self.assertIsNone(table.at(2673,35000))
        data=[r(2673,587,58797),r(2673,900,27346),r(2681,579,44645)]
        first=s.search(13194,data=data)[0]
        self.assertEqual((first.f1,first.f2,first.source),(2681,892,"cross"))
        self.assertEqual(len(first.basis),3)
        self.assertFalse(any(p[:2]==first.key[:2] for p in first.basis))
        data.append(r(2681,892,13202))
        self.assertFalse(any(c.key==first.key for c in s.cross_points(data)))
        self.assertEqual(s.search(13202,data=data)[0].source,"console")
        data[0]=replace(data[0],beat=338392)
        self.assertEqual(list(s.cross_points(data[:3])),[])

    def test_failed_choice_changes_without_hiding_real_record(self):
        a=s.search(520,data=[])[0]
        b=s.search(520,data=[],avoid=[a.key])[0]
        self.assertNotEqual(a.key,b.key)
        prior=s.Route(2673,900,520,beat=338274)
        observations=[prior,replace(prior,observed=521),prior]
        r=s.search(520,data=observations)[0]
        self.assertEqual((r.source,r.hits,r.total),("console",2,3))
        self.assertEqual(s.search(520,data=observations,low=900,high=900)[0],r)
        self.assertEqual(switch_easycon.route(2673,36000)[-1].ms,644550)
        with TemporaryDirectory() as folder:
            path=Path(folder)/"out.csv"
            s.export(path,[r])
            self.assertIn("00520",path.read_text(encoding="utf-8-sig"))

    def test_split_wait_uses_one_guard_and_does_not_queue_end(self):
        trial=cold.Cold(Mock(),report=lambda _:None)
        trial.track_wait=Mock()
        trial.pause=Mock()
        trial.issue=Mock()
        trial.schedule=Mock(return_value=(SimpleNamespace(ptr=t.soft.KEYBOARD,
            s=SimpleNamespace(stage="结束列",word=t.SEED)),115))
        self.assertTrue(trial.play_name(100,5393,t.SEED,900,False,[]))
        self.assertEqual(trial.issue.call_count,2)
        first,second=trial.issue.call_args_list
        self.assertEqual(first.args[0].count("+A,"),2)
        self.assertTrue(first.args[0].endswith("-PLUS"))
        self.assertEqual(second.args[0],"clickSeq W100,+A,W42,-A")
        trial.schedule.assert_called_once_with(6293)
        trial.issue.reset_mock()
        trial.schedule.return_value[0].s.stage="名字确认"
        with self.assertRaises(StopTest):trial.play_name(100,5393,t.SEED,900,False,[])
        self.assertEqual(trial.issue.call_count,1)
        self.assertTrue(seq.valid_traffic(dict(planned_f2=900,watch=True,split=True,keyboard_reads=5)))
        self.assertFalse(seq.valid_traffic(dict(planned_f2=900,watch=True,split=True,keyboard_reads=4)))
        self.assertFalse(seq.valid_traffic(dict(planned_f2=588,watch=True,split=True,keyboard_reads=5)))

    def test_session_freezes_plan_before_keys_and_stops_on_zero(self):
        with TemporaryDirectory() as folder,patch("switch_usb.DATA",Path(folder)), \
                patch.object(t.switch_home,"relaunch") as launch,patch.object(t.cold,"Cold") as create:
            trial=create.return_value
            trial.sample_at.return_value=(SimpleNamespace(ptr=t.soft.MENU),0)
            trial.title_press.side_effect=[0xE475,0xE475,t.SEED,t.SEED]
            actual=iter(["00072","00000"])
            def result(row,seed,*,f1,f2,watch):
                self.assertEqual(seed,t.SEED)
                return dict(planned_base=t.BASE,tid=next(actual),split=f2>594,
                    keyboard_reads=4*watch+int(f2>594))
            trial.to_name.side_effect=result
            def check_plan(_):
                lines=next(Path(folder).glob("*.plans.ndjson")).read_bytes().splitlines()
                self.assertEqual(len(lines),launch.call_count)
                self.assertNotIn("tid",json.loads(lines[-1]))
            launch.side_effect=check_plan
            events=[]
            self.assertTrue(t.run("00000",attempts=7,notify=events.append,report=lambda m:None,
                connector=lambda:nullcontext(SimpleNamespace(read_calls=0)),book=[]))
            self.assertEqual([e["adjust"] for e in events][:3],[3.5,3.5,4])
            self.assertEqual([t.score(e) for e in events],["偏行","偏行","未命中","命中"])
            self.assertEqual(launch.call_count,4)
            self.assertNotEqual(events[-2]["route"],events[-1]["route"])
            self.assertEqual(len(s.records(Path(folder),None)),2)
            self.assertEqual([r["status"] for r in t.report_rows(Path(folder))],["偏行","偏行","未命中","命中"])
            file=next(Path(folder).glob("*.plans.ndjson"))
            file.write_text("",encoding="utf8")
            self.assertEqual(list(t.report_rows(Path(folder)))[-1]["status"],"未核对")

    def test_already_there_never_restarts(self):
        with TemporaryDirectory() as folder,patch("switch_usb.DATA",Path(folder)), \
                patch.object(t.switch_home,"relaunch") as launch,patch.object(t.cold,"Cold") as create:
            trial=create.return_value
            trial.sample_at.return_value=(SimpleNamespace(ptr=t.soft.KEYBOARD,s=SimpleNamespace(stage="名字确认")),0)
            trial.confirm_result.return_value=0
            self.assertTrue(t.run(0,attempts=8,report=lambda m:None,
                connector=lambda:nullcontext(SimpleNamespace(read_calls=0)),book=[]))
            trial.to_name.assert_not_called()
            launch.assert_not_called()
            self.assertEqual(list(t.report_rows(Path(folder)))[0]["status"],"已是目标")
            self.assertFalse(s.records(Path(folder),None))

    def test_device_not_opened_on_invalid_parameters(self):
        def nope():self.fail("unexpected USB")
        for extra in [dict(attempts=0),dict(auto=False,attempts=3),dict(auto=False,strict=True),
                      dict(first=s.Candidate(2673,588,0,"console")),dict(low=1,high=3)]:
            with self.assertRaises(ValueError):t.run(2222,connector=nope,book=[],**extra)

    def test_stop_before_finish_does_not_start_next_step(self):
        trial=cold.Cold(Mock(),report=lambda _:None)
        trial.track_wait=Mock(side_effect=StopTest("cancel"))
        trial.issue=Mock()
        with self.assertRaises(StopTest):trial.play_name(0,5393,t.SEED,36000,False,[])
        self.assertEqual(trial.issue.call_count,1)
        self.assertTrue(trial.issue.call_args.args[0].endswith("-PLUS"))

