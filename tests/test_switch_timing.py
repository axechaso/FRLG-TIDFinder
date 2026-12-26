from contextlib import nullcontext
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock,patch
import json
import struct

from experiments.switch_calibrate import collect, contrast, next_axis
from experiments.switch_instrument import count_phase, Instrument, audio_fields
from switch_timing import ClockTable, middle, phase, delta, estimate_delay
from switch_finder import HardwareBook, Route, soft, StopTest


class TimingTests(TestCase):
    def test_sound_snapshot_is_optional_and_bounded(self):
        raw=bytearray(60)
        struct.pack_into("<II",raw,0,3728,0x68736D53)
        raw[8:16]=bytes([5,50,5,12,4,1,3,7])
        struct.pack_into("<IIB3xI",raw,20,0x086D26AC,0x3F,10,1987)
        struct.pack_into("<HHHHI",raw,48,118,256,118,50,3728)
        self.assertEqual(audio_fields(raw),dict(frame=3728,clock=1987,step=118,counter=50,period=7,dma=5,c15=3))
        for field in (4,10,12,15,23,28,52,56):
            broken=bytearray(raw)
            broken[field]=0
            self.assertIsNone(audio_fields(broken))
        self.assertIsNone(audio_fields(raw[1:]))
        x=Instrument(Mock())
        x.plugin="FRLG-USB 1.0"
        self.assertIsNone(x.sound_snapshot())
        x.link.read.assert_not_called()

    def test_quiet_period_returns_to_shared_frame_and_sampling(self):
        self.assertEqual([p.quiet for p in contrast("load",8)],[False,True,True,False,True,False,False,True])
        link=Mock(read_calls=40)
        trial=Instrument(link,report=lambda msg:None)
        trial.trace=[("START",3883,3882,3884)]
        trial.quiet=trial.load_study=True
        with patch.object(trial,"pause") as delay,patch.object(trial,"wait_until") as wait, \
                patch.object(trial,"sound_snapshot",return_value=None),patch.object(trial,"observe_keyboard") as heavy:
            trial.before_finish(3754,4341)
            heavy.assert_not_called()
            self.assertGreater(delay.call_args[0][0],5)
            wait.assert_called_once_with(4295)
            self.assertEqual(trial.idle_reads,0)
            self.assertIsNone(trial.audio_finish)
            trial.quiet=False
            trial.before_finish(3754,4341)
            heavy.assert_called_once_with(3754,4341)
        with self.assertRaises(StopTest):
            trial.quiet=True
            trial.before_finish(3754,3900)

    def test_frame0_trials_do_not_use_empty_profile(self):
        self.assertEqual([c.f0 for c in contrast("frame0",6)],[600,598,602,600,596,604])
        with self.assertRaises(ValueError):
            collect("frame0",1,menu="empty",connector=lambda:self.fail("should not open"))

    def test_script_is_fixed_and_has_no_followup_click(self):
        from experiments.switch_sequence import program
        script=program()
        pressed=[]
        when=0
        for token in script.split(" ")[1].split(","):
            if token.startswith("W"):when+=int(token[1:])
            elif token.startswith("+"):pressed.append((token,when))
        self.assertEqual(pressed,[("+A",0),("+A",1500),("+PLUS",2166),("+A",9783)])
        self.assertTrue(script.endswith(",-A"))
        self.assertIn(",W2781,+A,",program((1507,2177,5000)))
        for ms in ((1507,2177,2600),(1507,2177,"9828"),(1507,2177,9800,16000)):
            with self.assertRaises(ValueError):program(ms)

    def test_hardware_counter_boundary(self):
        rows=[[340,5,6],[341,4,5],[342,4,5],[343,2,3],[344,2,3],[345,1,1],[346,0,1]]
        self.assertEqual(count_phase(rows),3)
        self.assertEqual(count_phase([[n,(7-n)%8,(7-n)%8+1] for n in range(9)]
                                     +[[9,7,8]]),1)
        self.assertIsNone(count_phase(rows[:3]))
        self.assertIsNone(count_phase([[k,0,0] for k in range(20)]))
        self.assertEqual(phase((180,)),5)
        self.assertEqual(middle([65531,0,5]),0)

    def foundation(self):
        b=HardwareBook()
        b.add(Route(1081,2673,587),58792)
        b.add(Route(1081,2673,587,(180,)),56818)
        b.add(Route(1081,2673,588),11341)
        b.add(Route(1081,2675,586),39050)
        return b

    def test_forward_omits_same_cell(self):
        b=self.foundation()
        self.assertEqual(estimate_delay(b.records),1974)
        r=Route(1081,2675,585)
        pred=b.forward(r)
        self.assertEqual((pred.value,pred.paths),(18991,1))
        self.assertEqual(b.search(pred.value)[0].route,r)
        self.assertNotEqual(b.search(pred.value)[0].source,0)
        b.add(r,18984)
        self.assertEqual(b.forward(r),pred)
        self.assertEqual(b.search(18984)[0].source,0)
        self.assertIn((r,pred,18984,-7),list(b.timing.validation(b.records)))
        self.assertIsNone(b.forward(Route(1081,2676,585)))
        self.assertIsNone(b.forward(Route(1141,2675,585)))

    def test_no_counterfeit_crosses(self):
        b=self.foundation()
        self.assertEqual(next_axis(b,[]).kind,"axes")
        b.add(Route(1081,2673,588),41444)
        self.assertEqual(b.timing.skipped,1)
        self.assertIsNone(b.forward(Route(1081,2675,585)))
        self.assertIsNone(ClockTable({}).predict(2673,587))

    def test_empty_calibrates_its_own_keyboard_delay(self):
        b=HardwareBook("empty")
        a=next_axis(b,[]).route
        self.assertEqual(a,Route(1081,2673,590))
        b.add(a,60400)
        self.assertIsNone(b.timing.delay)
        pair=next_axis(b,[]).route
        self.assertEqual(pair,Route(1081,2673,590,(180,)))
        b.add(pair,58500)
        self.assertEqual(b.timing.delay,1900)
        self.assertEqual(b.timing.offset(587,()),0)
        self.assertEqual(b.timing.offset(590,()),1900)
        self.assertIsNone(ClockTable(b.records,zero=3).delay)

    def test_unseen_versus_transfer(self):
        b=HardwareBook()
        b.add(Route(1081,2673,587),58792)
        t=ClockTable(b.records,delay=1974)
        self.assertIsNone(t.predict(2673,587))
        self.assertIsNone(t.predict(2673,587,(180,),transfer=False))
        self.assertEqual(t.predict(2673,587,(180,)).value,56818)
        self.assertTrue(t.predict(2673,587,(180,)).transfer)

    def test_controls_are_not_gamesaves(self):
        s=Instrument(Mock())
        s.hold_finish=True
        s.dispatch("A","进取名 A")
        s.link._request.assert_called_with("clickSeq A")
        s.dispatch("A","结束 A")
        s.link._request.assert_called_with("clickSeq +A,W210,-A")
        self.assertEqual([p.long for p in contrast("hold",4)],[False,True,True,False])
        self.assertEqual([p.offset for p in contrast("seed",4)],[0,4,4,0])
        with self.assertRaises(ValueError):
            collect("axes",1,menu="unverified",connector=lambda:self.fail("should not open"))

    def test_wrong_menu_does_not_press(self):
        s=Instrument(Mock(),report=lambda m:None)
        x=SimpleNamespace(ptr=soft.MENU,s=SimpleNamespace(tasks=bytes(96)))
        with patch.object(s,"wait_until",return_value=x):
            with self.assertRaises(StopTest):s.choose_new_game()
        s.link._request.assert_not_called()

    def test_blind_plan_on_disk_before_buttons(self):
        b=self.foundation()
        captured=[]
        class Runner:
            title=soft.EN_FR
            plugin="2.42"
            game=SimpleNamespace(vb=50)
            clock=50
            def __init__(self,*a,**kwargs):pass
            def calibrate(self,automatic):return SimpleNamespace(stage="取名键盘")
            def execute(self,*a,**kwargs):
                path=next(Path(tmp).glob("*.plans.ndjson"))
                captured.append(json.loads(path.read_text(encoding="utf8")))
                raise StopTest("end")
        with TemporaryDirectory() as tmp,patch("switch_usb.DATA",Path(tmp)),patch.object(HardwareBook,"load",return_value=b):
            with self.assertRaises(StopTest):
                collect("blind",1,connector=nullcontext,runner=Runner,report=lambda m:None)
            self.assertEqual(captured[0]["estimate"],18991)
            self.assertFalse(captured[0]["point_previously_seen"])
            self.assertIn("error",next(Path(tmp).glob("*.jsonl")).read_text(encoding="utf8"))
