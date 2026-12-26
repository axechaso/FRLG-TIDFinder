import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from contextlib import nullcontext

from experiments import switch_diagnostics as diag, switch_edges as edges, switch_width as widths
from experiments import switch_search as model


class EdgeTests(unittest.TestCase):
    def test_elapsed_uses_measured_transition_count(self):
        self.assertEqual(280896%65536,18752)
        self.assertEqual(edges.calculate(588,52729,48127,54),11472)
        self.assertEqual(edges.calculate(589,52729,48127,54),30224)
        self.assertRaises(ValueError,edges.calculate,0,0,0,0)

    def test_only_key_width_changes(self):
        for hold in (42,50):
            clock=0
            down=[]
            lengths=[]
            for event in widths.script(hold).split(" ",1)[1].split(","):
                if event[0]=="W":clock+=int(event[1:])
                if event[0]=="+":down.append((clock-100,event[1:]))
                if event[0]=="-":lengths.append(clock-100-down[-1][0])
            self.assertEqual(down,[(0,"A"),(1500,"A"),(2166,"PLUS"),(9800,"A")])
            self.assertEqual(lengths,[hold]*4)
        self.assertRaises(ValueError,widths.script,48)

    def test_release_measurement_keeps_intervals(self):
        held=dict(vb=30,held=1,consistent=True)
        released=dict(vb=32,held=0,consistent=True)
        self.assertIsNone(widths.bounds(None,1,[held,released]))
        self.assertFalse(widths.bounds(29,1,[held,released])["exact"])
        self.assertFalse(widths.bounds(29,1,[held])["exact"])
        self.assertTrue(widths.bounds(29,1,[held,dict(held,vb=31),released])["exact"])
        self.assertIsNone(widths.bounds(29,1,[dict(held,consistent=False),released]))

    def test_controller_is_offline_unless_run_is_explicit(self):
        with patch("sys.argv",["width"]),patch.object(widths,"execute") as live,patch("builtins.print") as show:
            widths.main()
            plans=json.loads(show.call_args.args[0])
            self.assertEqual([r["hold_ms"] for r in plans],[42,50,50,42])
            live.assert_not_called()

    def test_plans_are_saved_first_and_skip_does_not_enter_keyboard(self):
        with TemporaryDirectory() as tmp,patch.object(widths,"WidthTrial") as maker, \
             patch.object(widths.switch_home,"relaunch") as relaunch, \
             patch.object(widths,"output_path",return_value=Path(tmp)/"width.jsonl"):
            def check_frozen(t):
                rows=(Path(tmp)/"width.plans.ndjson").read_text().splitlines()
                self.assertEqual(len(rows),2)
            relaunch.side_effect=check_frozen
            maker.return_value.title_press.return_value=0
            class Link:read_calls=0
            dest=widths.execute(rounds=2,connector=lambda:nullcontext(Link()),report=lambda msg:None)
            self.assertEqual([json.loads(l)["status"] for l in dest.read_text(encoding="utf8").splitlines()],
                             ["偏行","偏行"])
            maker.return_value.to_name.assert_not_called()


    def test_only_no_reading_slots_are_retried(self):
        from experiments import switch_width_report as reports
        with TemporaryDirectory() as tmp:
            p=Path(tmp)/"width-control.jsonl"
            plan=widths.initial_plans(4)
            p.with_suffix(".plans.ndjson").write_text("\n".join(json.dumps(r) for r in plan))
            result=[dict(r,status=s) for r,s in zip(plan,("节拍不同","偏行","对照读数","停止"))]
            result[2]["tid"]="00000"
            p.write_text("\n".join(json.dumps(r) for r in result))
            self.assertEqual(widths.missing(p),plan[:2])
            result[0]["tid"]="12345"
            p.write_text("\n".join(json.dumps(r) for r in result))
            self.assertEqual(widths.missing(p),plan[1:2])
            result[1]["hold_ms"]=42
            p.write_text("\n".join(json.dumps(r) for r in result))
            self.assertRaises(ValueError,widths.missing,p)
            self.assertRaises(ValueError,reports.audit,result[1],plan[1],2)

    def test_incomplete_pulse_has_no_verified_duration(self):
        from experiments import switch_width_report as reports
        self.assertEqual(reports.label_interval(None),"未知")
        self.assertEqual(reports.label_interval(dict(width=dict(min_frames=2,max_frames=3,exact=False))),"2–3")
        self.assertEqual(reports.label_interval(dict(width=dict(min_frames=2,max_frames=2,exact=True))),"2")
        self.assertEqual(reports.label_interval(dict(width=dict(min_frames=3,max_frames=None,exact=False))),"≥3")


    def test_new_probes_can_distinguish_a_transient_tick(self):
        from types import SimpleNamespace
        from unittest.mock import MagicMock
        trial=MagicMock()
        def point(vb,song,beat,ch=12):
            return dict(sound=dict(step=118,beat_origin=beat,song=song,pcm_origin=5,c15_origin=ch),
                        vb=vb,scheduled=vb+12,consistent=True)
        seq=[point(10+i,song,value) for i,(song,value) in enumerate(zip(
             widths.switch_phase.INTRO_MUSIC,(273450,299130,326610)))]
        seq.extend([point(19,0x086CFEB4,338274),point(20,0x086CFEB4,338392,13)])
        def make_read():
            row=point(20+len(seq),0x086CFEB4,338274)
            row.pop("scheduled")
            seq.append(row)
            return SimpleNamespace(ptr=widths.cold.soft.PROMPT,s=SimpleNamespace(word=model.SEED),held=False),0
        trial.timeline=seq
        trial.sample_at.side_effect=make_read
        self.assertIsNone(widths.signature(seq))
        self.assertEqual(widths.recheck(trial),(338274,5,12,273450,299130,326610))
        self.assertEqual(trial.sample_at.call_count,2)
        self.assertIsNone(widths.switch_phase.before_name(seq))

    def test_missing_probe_is_not_a_false_mismatch_or_a_vote(self):
        from experiments import switch_width_report as report
        def mark(song,beat):
            return dict(scheduled=8,vb=6,consistent=True,sound=dict(song=song,
                        step=118,beat_origin=beat,pcm_origin=5,c15_origin=12))
        seq=[mark(song,v) for song,v in zip(widths.switch_phase.INTRO_MUSIC,(273450,299130,326610))]
        seq+=[mark(0x086CFEB4,338274),mark(0x086CFEB4,338274)]
        probe=dict(mark(0x086CFEB4,338274),scheduled=None,phase_probe=True)
        missing=dict(probe,sound=None)
        self.assertEqual(widths.signature(seq+[probe,missing])[0],338274)
        bad=dict(probe,sound=dict(probe["sound"],beat_origin=338392))
        self.assertIsNone(widths.signature(seq+[bad,missing]))
        self.assertEqual(report.reason(dict(status="节拍不同",timeline=seq+[probe,missing])),"追加声音快照缺失")
        self.assertEqual(report.reason(dict(status="节拍不同",timeline=seq+[bad])),"相邻计数不一致")

    def test_compact_release_read_does_not_retry_inconsistent_frame(self):
        import struct
        from unittest.mock import MagicMock
        trial=object.__new__(widths.WidthTrial)
        trial.link=MagicMock()
        trial.pause=MagicMock()
        trial.clock=1000
        trial.timeline=[dict(vb=131,held=1,consistent=True,inferred=True)]
        trial.edges={}
        trial.link.read.side_effect=[struct.pack("<I4xHH2xHI",132,0,0,40,133),
                                     struct.pack("<I4xHH2xHI",133,0,0,40,133)]
        with patch.object(widths.cold.Cold,"once",return_value=130),patch.object(widths.time,"perf_counter",return_value=0):
            widths.WidthTrial.once(trial,0,"进取名",1)
        self.assertEqual(trial.link.read.call_count,2)
        self.assertFalse(trial.timeline[1]["consistent"])
        self.assertEqual(trial.edges["进取名"]["width"],dict(min_frames=2,max_frames=3,exact=False))


class DiagnosticTests(unittest.TestCase):
    def setUp(self):
        self.a=dict(player="A",gender="male",seed=model.SEED,watch=True,adjust=3.5,
                    f1=2673,f2=588,tid="11171",beat=338274,down=None,signature=(1,2,3,4,5,6))

    def test_earliest_reading_is_frozen_and_actors_stay_separate(self):
        a=self.a
        later=dict(a,tid="11172",signature=(1,2,3,8,9,6))
        pairs=list(diag.chronological([a,later,dict(a,watch=False),dict(a,player="B"),dict(a,gender="female"),a]))
        self.assertEqual(pairs,[(a,later),(a,a)])
        byname={v["test"]:v for v in diag.compare(pairs)}
        self.assertEqual(byname["BGM"]["different"],1)
        self.assertEqual(byname["六项声音"]["accepted"],1)
        self.assertEqual(byname["BGM+入场"]["missing"],2)

    def test_ambiguous_grid_cell_never_used(self):
        a=self.a
        cells=list(diag.grid([a,dict(a,tid="11172"),dict(a,f1=2681,f2=580,tid="62556")]))
        self.assertEqual(len(cells),2)
        self.assertTrue(cells[0]["ambiguous"])
        self.assertIsNone(cells[0]["exit_proxy"])
        self.assertEqual(cells[1]["reference"],2681)

    def test_snapshot_does_not_use_confirmation_readings(self):
        s=dict(frame=5380,beat_origin=338274,pcm_origin=5,c15_origin=12,dma=7,period=7,song=123)
        e=dict(scheduled=5393,vb=5380,command="ok",sound=s,consistent=True)
        tail=dict(e,command=None,sound=dict(s,beat_origin=0))
        entry,end=diag.snapshots([e,tail],2673,588)
        self.assertEqual(entry[0],338274)
        self.assertIsNone(end)
