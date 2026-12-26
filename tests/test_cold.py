from contextlib import nullcontext
import json
import struct
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock,patch

from experiments import switch_cold as c, switch_home
from switch_usb import Sample, StopTest


def table(folder):
    path=Path(folder)/"fr_eng_nx.bin"
    blob=bytearray((120).to_bytes(4,"little"))
    for i in range(120):blob.extend((23100+i*16).to_bytes(2,"little"))
    for mode in (b"mono_h_a",b"stereo_h_a"):
        blob.extend(mode+b"\0"+(120).to_bytes(4,"little"))
        for i in range(120):
            val=0x10000 if i==8 else (0x2CEE if i==106 and mode==b"mono_h_a" else i)
            blob.extend(val.to_bytes(3,"little"))
    path.write_bytes(blob)
    return path


class ColdStart(TestCase):
    def test_wrong_music_origin_skips_without_scoring(self):
        prior={("previous",1):(0x2cee,106,2673,588,False,46,338274,5,12,273450,299130,326610,11171)}
        with TemporaryDirectory() as d,patch("switch_usb.DATA",Path(d)), \
                patch("experiments.switch_home.relaunch"),patch.object(c,"Cold") as cls, \
                patch.object(c.switch_phase,"history",return_value=prior):
            t=cls.return_value
            t.sample_at.return_value=(SimpleNamespace(ptr=c.soft.MENU),0)
            t.title_press.return_value=0x2cee
            def name(*args,**kwargs):
                pt=dict(vb=3862,scheduled=3872,task="08133C5D",
                        sound=dict(song=0x086CFEB4,step=118,beat_origin=338392,pcm_origin=5,c15_origin=12))
                t.on_prompt(46,[pt,pt])
                self.fail("should have skipped at the prompt")
            t.to_name.side_effect=name
            self.assertFalse(c.run(0x2CEE,path=table(d),auto=True,name=True,target=11171,f2=588,
                                   match_phase=True,report=lambda s:None,
                                   connector=lambda:nullcontext(SimpleNamespace(read_calls=0))))
            data=json.loads(next(Path(d).glob("*.jsonl")).read_text())
            self.assertTrue(data['skipped_phase'])
            self.assertNotIn("tid",data)
            self.assertNotIn("prediction_hit",data)
    def test_new_cell_prediction_is_a_real_holdout_and_searchable(self):
        ref=c.SeedRow(106,25134,0x2cee)
        def sample(x,y,v,adj=4):return ref.seed,106,x,y,v,adj
        points=[sample(2673,587,65000),sample(2673,588,2222),sample(2681,579,65400)]
        expected=sample(2681,580,2622)
        self.assertEqual(c.lookup(points,2622),(expected,"cross"))
        self.assertEqual(list(c.projected(points)),[expected])
        self.assertEqual(c.forecast(points,ref,2681,580,4)["estimate"],"02622")
        self.assertIsNone(c.forecast(points,ref,2681,580,3)["estimate"])
        self.assertIsNone(c.forecast(points[:2]+[sample(2674,586,123)],ref,2674,587,4)["estimate"])
        points.append(sample(2681,580,1948))
        plan=c.forecast(points,ref,2681,580,4)
        self.assertEqual((plan["estimate"],plan["cross_estimate"]),("01948","02622"))
        self.assertEqual(list(c.projected(points)),[])
        self.assertEqual(c.lookup(points,1948)[1],"history")

    def test_sound_state_is_only_used_on_same_frame(self):
        from experiments.switch_instrument import phase_sample
        raw=bytearray(73)
        struct.pack_into("<II",raw,0,0x34567,0x68736D53)
        raw[8:16]=bytes((5,50,5,12,4,1,9,7))
        struct.pack_into("<IIB3xI",raw,20,0x086CFEB4,63,10,24604)
        struct.pack_into("<4H",raw,48,118,256,118,118)
        raw[56:69]=bytes([188,150,0,0,0,164,0,0,0,6,0,0,0])
        struct.pack_into("<I",raw,69,34145)
        self.assertEqual(phase_sample(34145,raw)["beat_origin"],338392)
        self.assertIsNone(phase_sample(34144,raw))
        raw[57]=30
        self.assertIsNone(phase_sample(34145,raw))

    def test_same_seed_distinct_rows_and_offsets(self):
        one=c.SeedRow(106,25134,0x2CEE)
        two=c.SeedRow(141,25720,0x2CEE)
        self.assertEqual(c.choose_row([one,two],141),two)
        with self.assertRaises(StopTest):c.choose_row([one,two],108)
        items=[(one.seed,106,2673,587,15,4),(one.seed,106,2673,587,44,3)]
        def predict(row,adj):
            return c.forecast(items,row,2673,587,adj)["estimate"]
        self.assertEqual(predict(one,4),"00015")
        self.assertEqual(predict(one,3),"00044")
        self.assertIsNone(predict(two,4))
        items.append((one.seed,106,2673,587,88,4))
        self.assertIsNone(predict(one,4))
        items.append(items[-1])
        self.assertEqual(predict(one,4),"00088")

    def test_plan_precedes_control_and_excludes_current_attempts(self):
        raw={("prior",1):(0x2CEE,106,2673,587,15,4)}
        with TemporaryDirectory() as d,patch("switch_usb.DATA",Path(d)), \
                patch("experiments.switch_home.relaunch") as reset, \
                patch.object(c,"history",return_value=raw) as records,patch.object(c,"Cold") as cls:
            t=cls.return_value
            t.sample_at.return_value=(SimpleNamespace(ptr=c.soft.MENU),0)
            t.title_press.return_value=0x2CEE
            t.to_name.return_value=dict(tid="00050",keyboard_reads=0,planned_base=2721)
            def plan_before_buttons(_):
                saved=next(Path(d).glob("*.plans.ndjson")).read_text().splitlines()
                self.assertEqual(len(saved),reset.call_count)
                self.assertEqual(json.loads(saved[-1])["estimate"],"00015")
                self.assertNotIn("tid",json.loads(saved[-1]))
            reset.side_effect=plan_before_buttons
            self.assertFalse(c.run(0x2CEE,path=table(d),auto=True,attempts=2,name=True,target=19,
                                   report=lambda s:None, connector=lambda:nullcontext(SimpleNamespace(read_calls=0))))
            records.assert_called_once()
            events=[json.loads(line) for line in next(Path(d).glob("*.jsonl")).read_text().splitlines()]
            self.assertEqual([(v["estimate"],v["prediction_hit"]) for v in events],[("00015",False)]*2)

    def test_already_confirmed_does_not_count_as_new_prediction(self):
        with TemporaryDirectory() as d,patch("switch_usb.DATA",Path(d)), \
                patch("experiments.switch_home.relaunch") as reset,patch.object(c,"Cold") as cls:
            t=cls.return_value
            t.sample_at.return_value=(SimpleNamespace(ptr=c.soft.KEYBOARD,s=SimpleNamespace(stage="名字确认")),0)
            t.confirm_result.return_value=58797
            self.assertTrue(c.run(0x2CEE,path=table(d),auto=True,attempts=3,name=True,target=58797,
                                  report=lambda s:None,connector=lambda:nullcontext(SimpleNamespace(read_calls=0))))
            reset.assert_not_called()
            t.title_press.assert_not_called()
            event=json.loads(next(Path(d).glob("*.jsonl")).read_text())
            self.assertTrue(event["already_at_target"])
            self.assertNotIn("prediction_hit",event)
            self.assertEqual(c.history(Path(d),None),{})

    def test_table_and_settings(self):
        with TemporaryDirectory() as d:
            path=table(d)
            self.assertEqual(len(c.read_nx(path)["mono_h_a"]),119)
            self.assertEqual(c.find_seed(path,0x2CEE),[c.SeedRow(106,24796,0x2CEE)])
            self.assertEqual(c.seed_number("0x2cee"),0x2CEE)
            with self.assertRaises(ValueError):c.seed_number("12345")
            with self.assertRaises(ValueError):c.find_seed(path,106)
            path.write_bytes(path.read_bytes()[:-1])
            with self.assertRaises(ValueError):c.read_nx(path)

    def test_blink_is_checked(self):
        raw=bytearray(96)
        raw[:4]=(0x0807C399).to_bytes(4,"little")
        raw[8]=3
        raw[80:84]=(0x0807CB65).to_bytes(4,"little")
        raw[88:94]=bytes([15,0,1,0,30,0])
        frame=c.soft.Frame(Sample(1725,0,raw),0,0)
        self.assertEqual(c.blink_count(frame),75)
        raw[88]=32
        self.assertIsNone(c.blink_count(frame))
        raw[88]=1
        raw[80]=0
        self.assertIsNone(c.blink_count(frame))

    def test_refuse_wrong_seed_before_buttons(self):
        link=Mock()
        trial=c.Cold(link)
        with self.assertRaises(StopTest):trial.to_name(c.SeedRow(106,25134,0x2CEE),0)
        with self.assertRaises(ValueError):c.pulse_train(50,400)
        self.assertEqual(c.pulse_train(4,1000).count("+A"),4)
        link._request.assert_not_called()

    def test_no_unbound_relaunch(self):
        with TemporaryDirectory() as d,patch.object(switch_home,"DEVICE",Path(d)/"unused.json"):
            t=Mock()
            with self.assertRaises(StopTest):switch_home.relaunch(t)
            t.link._request.assert_not_called()
        self.assertTrue(switch_home.similar([0x112233],[0x112233]))
        self.assertFalse(switch_home.similar([0x112233],[0x772233]))

    def test_next_attempt_changes_offset_only_after_miss(self):
        with TemporaryDirectory() as d,patch("switch_usb.DATA",Path(d)), \
                patch("experiments.switch_home.relaunch"),patch.object(c,"Cold") as cls:
            t=cls.return_value
            t.sample_at.return_value=(SimpleNamespace(ptr=c.soft.MENU),0)
            t.title_press.side_effect=[107,0x2CEE]
            t.to_name.return_value=dict(tid="58797",keyboard_reads=0,planned_base=2721,planned_f1=2673,planned_f2=587)
            link=SimpleNamespace(read_calls=0)
            self.assertTrue(c.run(0x2CEE,path=table(d),auto=True,attempts=3,adjust=4,name=True,target=58797,
                                  report=lambda m:None, connector=lambda:nullcontext(link)))
            self.assertEqual([k.args[1] for k in t.title_press.call_args_list],[4,3])
            t.to_name.assert_called_once()
            raw=c.history(Path(d),profile=None)
            self.assertEqual(list(raw.values()),[(0x2CEE,106,2673,587,58797)])
            pack=Path(d)/"history.json"
            self.assertEqual(c.save_history(pack,Path(d)),1)
            self.assertEqual(c.history(Path(d),pack),raw)

