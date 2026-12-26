"""Tests only the stored snapshots and a virtual command queue, never the console."""
import json
import unittest
import hashlib
from unittest.mock import patch, MagicMock
from copy import deepcopy
from experiments.timer_ns_evidence import OUT, settings, clocks, score, FROZEN, ARCHIVE, rows
from experiments.timer_mailbox import replay
from experiments.timer_ns_pair import Pair

CAL = OUT/"ns_phase_setup"/"timer1-once-20261226-212610-356168.json"


class NsPair(unittest.TestCase):
    def setUp(self):
        self.plan=settings()
        self.raw=json.loads(CAL.read_text(encoding="utf8"))
        self.packet=self.raw["packet"]

    def test_clock_calibration_separate_from_validation(self):
        c=clocks(self.packet,self.plan["calibration"])
        self.assertEqual(c["clock_flags"],"")
        self.assertEqual((c["start_phase"],c["read_phase"]),(54426,50311))
        self.assertEqual(c["tm0_check"],58797)
        self.assertEqual(c["n"],587)
        self.assertFalse(self.raw["matched"])

    def test_fixed_series(self):
        self.assertEqual("".join(a["arm"] for a in self.plan["inputs"]),"ABBA")
        trial=Pair(MagicMock(read_calls=0))
        for arm in self.plan["inputs"]:
            trial.arm=arm
            later=int(arm["arm"]=="B")
            self.assertEqual(arm["forecast"],11171+(28754-11395)*later)
            self.assertEqual(arm["down_ms"],[0,1500,2162,9794+17*later])
            with patch.object(trial,"issue") as issue,patch.object(trial,"pause"):
                self.assertFalse(trial.play_name(0,5393,0x2cee,arm["f2"],True,[]))
                issue.assert_called_once()
                command=issue.call_args.args[0]
                self.assertEqual(command,arm["program"])
                self.assertEqual(command.count("W50,"),4)
                self.assertIn("W"+str(7582+17*later)+",",command)
        self.assertEqual(trial.link.read_calls,0)

    def test_changed_tid_cannot_change_audio_estimate(self):
        raw=bytearray.fromhex(self.packet["raw"])
        raw[76]^=1
        self.packet["word"]^=1  # change both public-ID copies to test the independent clock
        self.packet.update(raw=raw.hex(),fingerprint=hashlib.sha256(raw).hexdigest())
        c=clocks(self.packet,self.plan["calibration"])
        self.assertEqual(c["tm0_check"],58797)
        self.assertNotEqual(c["tid"],58797)
        self.assertIn("duration",c["clock_flags"])

    def test_plan_cannot_be_reassigned(self):
        report=dict(arm=deepcopy(self.plan["inputs"][0]),plan_hash=FROZEN,status="intro_miss",completed=False)
        self.assertEqual(score(report,self.plan,1)["status"],"intro_miss")
        with self.assertRaises(ValueError):score(report,self.plan,2)
        report["arm"]["forecast"]+=1
        with self.assertRaises(ValueError):score(report,self.plan,1)

    def test_mismatched_story_excluded_even_when_clock_checks(self):
        trial=self.raw
        trial.update(status="captured",arm=self.plan["inputs"][0],plan_hash=FROZEN)
        r=score(trial,self.plan,1)
        self.assertIn("story",r["gates_failed"])
        self.assertIn("VB",r["gates_failed"])
        self.assertFalse(r["qualified"])

    def test_preserved_four_trials(self):
        trials=list(rows(ARCHIVE))
        self.assertEqual([r.get("score",r["status"]) for r in trials],
                         ["replay","intro_miss","miss","replay"])
        a,_,b,a2=trials
        self.assertEqual((a["start_phase"],b["start_phase"],a2["start_phase"]),(54426,)*3)
        self.assertEqual(b["read_phase"]-a["read_phase"],-1434)
        self.assertEqual(b["residual"],-41)
        for i in (1,3,4):
            saved=json.loads((ARCHIVE/f"trial-{i}.json").read_text(encoding="utf8"))
            trace=replay(saved)
            self.assertFalse(trace["issues"])
            self.assertEqual(trace["profile"],"Switch")
            self.assertEqual(trace["tm0_check"],trials[i-1]["tid"])
            self.assertGreater(saved["before_relaunch"][0]["vb"],saved["timeline"][0]["vb"])

    def test_torn_records_do_not_pass(self):
        raw=bytearray.fromhex(self.packet["raw"])
        raw[68]^=1
        self.packet.update(raw=raw.hex(),fingerprint=hashlib.sha256(raw).hexdigest())
        c=clocks(self.packet,self.plan["calibration"])
        self.assertIn("read_invalid",c["clock_flags"])
        self.assertNotIn("start_phase",c)
