"""Offline probes and a strictly read-only fake console."""
import json
import struct
import unittest
from unittest.mock import patch
from pathlib import Path

from experiments import timer_mailbox as box
from experiments.timer_first_console import Offline
from switch_usb import GAMES, StopTest, TRAINER

FILE = Path(__file__).resolve().parents[1] / "experiments/timer_data/timer1_overlay.json"
CASES = json.loads(FILE.read_text(encoding="utf8"))["cases"]
RAW = bytes.fromhex(CASES["A1"]["raw"])


class Reader:
    """Deliberately has no controller API."""
    def __init__(self, second=RAW, gender=0):
        self.packets = [RAW, second]
        self.vb = 4250
        self.gender = gender

    def title(self):
        return box.EN_FR

    def version(self):
        return "2.42"

    def read(self, *parts):
        game = GAMES[box.EN_FR]
        self.vb += 2
        if parts == ((game.vb, 4), (TRAINER, 2), (game.task, 96)):
            t = bytearray(96)
            struct.pack_into("<I", t, 0, box.KEYBOARD)
            t[4:10] = bytes.fromhex("010201010000")
            t[80:92] = bytes.fromhex("690d1308 01fe0000 0000c4ff")
            return struct.pack("<IH", self.vb, 11395) + t
        if parts == ((game.rng + 12, 4),):
            return struct.pack("<I", 0x02021000)
        if parts == ((TRAINER + 0x1000, 9),):
            return b"\xbb\xff" + bytes(6) + bytes([self.gender])
        if parts == ((0x1227e00, 128), (TRAINER, 2), (game.vb, 4)):
            return self.packets.pop(0) + struct.pack("<HI", 11395, self.vb)
        raise AssertionError(parts)


class TimerPacketTests(unittest.TestCase):
    def test_four_fixed_inputs(self):
        self.assertEqual(len(CASES), 4)
        for case in CASES.values():
            result = box.decode(bytes.fromhex(case["raw"]))
            self.assertFalse(result["issues"])
            self.assertEqual(result["interval"], case["read_cycle"] - case["entry_cycle"])
            self.assertEqual(result["tid"], case["tid"])
            self.assertEqual(result["tm0_check"], case["tid"])
            self.assertEqual(result["start_phase"], 53592)
            self.assertLess(case["stock_stop"], case["probe_stop"])

    def test_tm0_is_independent_of_public_id(self):
        packet = bytearray(RAW)
        packet[64+12] ^= 1
        bad = box.decode(packet)
        self.assertTrue(bad["issues"])
        self.assertEqual(bad["tm0_check"], 11395)
        self.assertEqual(bad["tid"], 11394)

    def test_edges_reject_corruption(self):
        for pos in (4, 12, 16, 18, 52, 54, 56, 60, 64+30, 64+32, 64+34, 64+36, 64+40, 64+44, 64+60):
            packet = bytearray(RAW)
            packet[pos] ^= 1
            self.assertTrue(box.decode(packet)["issues"], pos)
        for payload in (RAW[:-1], bytes(128), RAW[:64] + bytes(64)):
            with self.assertRaises(ValueError):
                box.decode(payload)

    def test_cross_frame_counter_wrap(self):
        packet = bytearray(RAW)
        for offset in (4, 60, 68, 124):
            struct.pack_into("<I", packet, offset, (0xffffff00 + (588 if offset >= 64 else 0)) & 0xffffffff)
        self.assertFalse(box.decode(packet)["issues"])

    def test_competing_sampling_and_wrong_actor(self):
        for reader in (Reader(bytes(128)), Reader(gender=1)):
            with self.assertRaises(StopTest):
                box.collect(reader)

    def test_read_only_no_controller(self):
        reader = Reader()
        result = box.collect(reader)
        self.assertEqual(result["word"], 11395)
        self.assertFalse(result["trace"]["issues"])
        self.assertFalse(reader.packets)
        self.assertFalse(box.replay(result)["issues"])
        wrapper = dict(packet=result, completed=True, matched=True)
        self.assertFalse(box.replay(wrapper)["issues"])
        wrapper["matched"] = False
        self.assertTrue(box.replay(wrapper)["issues"])
        result["fingerprint"] = "wrong"
        with self.assertRaises(ValueError):
            box.replay(result)

    def test_unverified_audio_keeps_only_relative_reference(self):
        raw = bytearray(RAW)
        raw[64+32] ^= 1
        result = box.decode(raw)
        self.assertTrue(result["issues"])
        self.assertNotIn("start_phase", result)
        self.assertEqual(result["cycles_to_line1_mod"], {"start": 32425, "read": 37158})

    def test_readout_delays_do_not_drive_the_audio_estimate(self):
        raw = bytearray(RAW)
        raw[54] ^= 1
        raw[64+54] ^= 1
        result = box.decode(raw)
        self.assertIn("CPU lags differ from mGBA", result["issues"])
        self.assertEqual((result["start_phase"], result["read_phase"]), (53592, 48859))

    def test_program_contains_no_keyboard_reads(self):
        trial = Offline(Reader())
        trial.link.read_calls = 0
        trial.plan = {"program": "frozen"}
        with patch.object(trial, "issue") as issue, patch.object(trial, "pause"):
            trial.play_name(1, 5394, 0x2cee, 588, True, [], "A")
            self.assertEqual(issue.call_count, 1)
            self.assertEqual(issue.call_args.args[0], "frozen")
            self.assertEqual(trial.link.read_calls, 0)


if __name__ == "__main__":
    unittest.main()
