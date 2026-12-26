"""Replay only the two archived hardware diagnostics, no upload or controller."""
import json
import unittest
from experiments import timer_ns_sound_report as report
from experiments.timer_ns_sound import audio_copy
from experiments.timer_ns_sound_pair import split


class SoundWindow(unittest.TestCase):
    def test_only_one_valid_record_no_invented_delta(self):
        r,d=report.summary(report.ARCHIVE)
        self.assertEqual(len(r),2)
        self.assertEqual(d,{})
        self.assertEqual((r[0]["tid"],r[0]["failed"]),(11171,[]))
        self.assertEqual((r[1]["seed"],r[1]["status"]),("E475","wrong_seed"))
        self.assertNotIn("read",r[1])

    def test_counter_wrap_and_unchanged_boundaries(self):
        plan=json.loads(report.PLAN.read_text(encoding="utf8"))
        a=json.loads((report.ARCHIVE/"trial-1.json").read_text(encoding="utf8"))
        measured=split(a,plan)
        self.assertEqual(measured["window"],(8592-34258)&65535)
        self.assertEqual(measured["tail"],11171-8592)
        self.assertEqual(measured["before"],7020)
        self.assertEqual((measured["start"],measured["read"]),(54426,49469))
        a["matched"]=False
        self.assertIn("context",split(a,plan)["failed"])

    def test_no_unrecognized_audio_change(self):
        with self.assertRaises(ValueError):
            audio_copy(bytes(0x800))

    def test_four_byte_local_copy(self):
        stub=bytearray(0x800)
        stub[0x788]=stub[0x792]=8
        stub[0x789]=stub[0x793]=112
        stub[0x7cc]=6
        stub[0x7cf]=4
        new=audio_copy(stub)
        self.assertEqual([i for i,x in enumerate(new) if stub[i]!=x],[0x789,0x793,0x7cc,0x7cd])
        self.assertEqual(stub[0x789],112)
