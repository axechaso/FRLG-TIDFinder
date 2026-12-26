from unittest import TestCase
from unittest.mock import patch, Mock
from threading import Event
from tempfile import TemporaryDirectory
from pathlib import Path
import json

from experiments.switch_soft import Frame, MENU, on_menu, on_target, Trial, run, KEYBOARD, EN_FR, count_deviations
from switch_usb import Sample, StopTest


class SoftResetTests(TestCase):
    def test_other_inputs_include_absolute_start(self):
        frames=[*range(241,1082,60), *range(1129,2210,24),3754,3844,3884,4341]
        trace=[("A",180,180,None)]+[("A",f-1,f-1,f) for f in frames]
        self.assertEqual(len(trace),66)
        trace.insert(-1,("SELECT",3933,3933,3934))
        self.assertEqual(count_deviations(trace),0)
        trace[15]=("A",1080,1080,1082)
        self.assertEqual(count_deviations(trace),1)
        trace[-1]=("A",4340,4340,None)
        self.assertEqual(count_deviations(trace),2)

    def test_all_observed_inputs_required(self):
        self.assertTrue(on_target("1",2673,587,90,130,[180]))
        self.assertTrue(on_target("1b",2673,587,90,130,[181]))
        self.assertTrue(on_target("0",2673,587,90,130,[]))
        for row in [(2674,587,90,130,[180]),(2673,588,90,130,[180]),
                    (2673,587,91,130,[180]),(2673,587,90,131,[180]),
                    (2673,587,90,130,[181]),(2673,587,90,130,[])]:
            self.assertFalse(on_target("1",*row))

    def test_require_valid_menu(self):
        for ptr,typ,cur,ok in [(MENU,1,1,True),(MENU,1,0,False),(MENU,0,1,False),
                               (MENU,2,1,False),(KEYBOARD,1,1,False)]:
            raw=ptr.to_bytes(4,"little")+bytes(4)+bytes((typ,0,cur,0))
            self.assertEqual(on_menu(Frame(Sample(1,0,raw),0,0),1),ok)

    def test_reset_guard_and_stop(self):
        link=Mock()
        s=Trial(link)
        with patch.object(s,"guard"), patch.object(s,"frame",return_value=Frame(Sample(92,0,bytes(96)),0,0)):
            with self.assertRaises(StopTest): s.reset()
        link._request.assert_not_called()
        cancel=Event()
        cancel.set()
        with self.assertRaises(StopTest): Trial(link,stop=cancel).reset()
        link._request.assert_not_called()

    def test_resume_only_releases_stale_l_in_confirm(self):
        from types import SimpleNamespace
        def frame(mask,word=500):
            return SimpleNamespace(held=mask,ptr=KEYBOARD,s=SimpleNamespace(stage="名字确认",word=word))
        for sequence,expected in (([frame(1)],0),([frame(0x200),frame(1)],0),
                                  ([frame(0x200)]*3,1),([frame(0x200)]*2+[frame(0,501)],1)):
            t=Trial(Mock())
            t.title=EN_FR
            t.plugin="2.42"
            with patch.object(t,"guard"),patch.object(t,"frame",side_effect=sequence), \
                 patch.object(t,"pause"),patch.object(t,"confirm_result",return_value=500):
                with self.assertRaises(StopTest):
                    t.reset()
            self.assertEqual(t.link._request.call_count,expected)
            if expected:t.link._request.assert_called_once_with("release L")

    def test_case_validation(self):
        for bad in ([],["1"]*25,["press"],["4"]):
            with self.assertRaises(ValueError): run(bad)

    def test_target_stops_prior_to_next_reset_and_logs(self):
        def fake_calibrate(s,automatic):
            s.plugin="2.42"
            s.title=EN_FR
            s.game=Mock(vb=45)
            s.clock=45
            return Sample(123,0,bytes(96))
        row=dict(tid="00520",case="0",matched=True,select=[],trace=[])
        with TemporaryDirectory() as tmp,patch("switch_usb.DATA",Path(tmp)), \
                patch.object(Trial,"calibrate",fake_calibrate),patch.object(Trial,"play",return_value=row) as play:
            self.assertTrue(run(["0","1"],520,connector=lambda:MockContext(),report=lambda _:None))
            play.assert_called_once_with("0")
            entry=json.loads(next(Path(tmp).glob("*.jsonl")).read_text(encoding="utf8"))
            self.assertEqual(entry["tid"],"00520")
            self.assertIn("00520",next(Path(tmp).glob("*.csv")).read_text(encoding="utf-8-sig"))

class MockContext:
    def __enter__(self): return Mock()
    def __exit__(self,*a): pass
