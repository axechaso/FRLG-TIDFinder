import csv
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
import struct

from switch_usb import GAMES, Link, Plan, Sample, Session, StopTest, as_id, elapsed, work


class Pipe:
    def __init__(self, reply=b""):
        self.written = []
        self.reply = reply

    def write(self, b, timeout):
        self.written.append(b)
        return len(b)

    def read(self, n, timeout):
        b, self.reply = self.reply[:min(n, 3)], self.reply[min(n, 3):]
        return b


def packet(data):
    return struct.pack("<I", len(data)) + data


def state(stage="取名键盘", word=0, vb=100):
    t = bytearray(96)
    t[:14] = bytes.fromhex("d1ec0908 01fe0201 01000000 0000")
    t[44:48] = bytes.fromhex("0102ff03")
    t[84:88] = bytes.fromhex("01000102")
    if stage == "名字确认":
        t[4:10] = bytes.fromhex("010201010000")
        t[80:92] = bytes.fromhex("690d1308 01fe0000 0000c4ff")
    if stage == "结束列":
        t[12] = 2
    if stage == "其他画面":
        t[:4] = bytes(4)
    return Sample(vb, word, t)


class USBTests(TestCase):
    @patch("switch_usb.USB_MUTEX", rf"Local\FRLG-Test-{os.getpid()}")
    def test_exclusive_usb(self):
        from switch_usb import exclusive_usb
        with exclusive_usb():
            if os.name=="nt":
                with self.assertRaises(StopTest), exclusive_usb():
                    self.fail("exclusive lock was not enforced")
        with exclusive_usb():
            pass

    def test_id_bounds(self):
        self.assertEqual(as_id("00520"), 520)
        self.assertEqual(as_id("00000"), 0)
        self.assertEqual(elapsed(1, 0xfffffffe), 3)
        for value in ("", "000000", "-1", "65536", "1e3", "Ａ"):
            with self.assertRaises(ValueError):
                as_id(value)
        for args in ((1,0), (1,1,14), (1,1,30,-1), (1,1,30,0,7), (1,120,90,60), (1,1,39,0,1)):
            with self.assertRaises(ValueError):
                Plan(*args)

    def test_real96_usb_framing(self):
        title = next(iter(GAMES))
        pipe = Pipe(packet(struct.pack("<Q",title)) + packet(b"3.33\r\n") + packet(b"\x08\0\x21\0"))
        with Link(pipe, pipe) as link:
            self.assertEqual(link.title(), title)
            self.assertEqual(link.version(), "3.33")
            self.assertEqual(link.read((0x1208000,2),(0xBD68B304,2)), b"\x08\0\x21\0")
            link.click("PLUS")
            with self.assertRaises(ValueError):
                link.click("HOME")
        cmds = [b"getTitleID\r\n", b"getVersion\r\n", b"peekMulti 0x1208000 0x2 0xBD68B304 0x2\r\n",
                b"click PLUS\r\n", b"detachController\r\n"]
        self.assertEqual(pipe.written[1::2], cmds)
        self.assertEqual(pipe.written[::2], [struct.pack("<I",len(s)+2) for s in cmds])

    def test_malformed_and_short_replies(self):
        for bad in (b"", b"\x00"*4, b"\xff"*4, packet(b"0\n"), struct.pack("<I",8)+b"xyz"):
            pipe = Pipe(bad)
            link = Link(pipe, pipe)
            with self.assertRaises(StopTest):
                link.title()
            with self.assertRaises(StopTest):
                link.click("A")
            self.assertEqual(pipe.written[1::2], [b"getTitleID\r\n"])

    def test_only_supported_games(self):
        pipe = Pipe(packet(bytes(8)))
        with self.assertRaises(StopTest):
            work("run",plan=Plan(1),connector=lambda:Link(pipe,pipe),report=lambda s:None)
        self.assertEqual(pipe.written[1::2],[b"getTitleID\r\n"])

    def test_runtime_poll_setting_restored_even_on_stop(self):
        for seconds, changed in [(0.053, True), (0.002, False)]:
            pipe = Pipe()
            with self.assertRaises(StopTest), Link(pipe,pipe) as link:
                s = Session(link,report=lambda v: None)
                s.plugin = "2.42"
                with patch.object(s,"guard"), patch.object(s,"pause"), \
                        patch("switch_usb.time.perf_counter",side_effect=[0,seconds]*3):
                    s.tune_polling()
                raise StopTest("cancel")
            cmds = ([b"configure mainLoopSleepTime 0\r\n", b"configure mainLoopSleepTime 50\r\n"]
                    if changed else [])
            self.assertEqual(pipe.written[1::2],cmds)

    def test_resume_preserves_hit_and_requires_opt_in(self):
        s = Session(Link(Pipe(),Pipe()),report=lambda v:None)
        with patch.object(s,"calibrate",return_value=state("名字确认",520)), \
                patch.object(s,"confirm_result",return_value=520), patch.object(s,"press") as send:
            with self.assertRaises(StopTest):
                s.run(Plan(1))
            self.assertTrue(s.run(Plan(520,resume=True)))
            send.assert_not_called()

    def test_never_discard_changed_confirmation(self):
        s = Session(Link(Pipe(),Pipe()))
        with patch.object(s,"guard"), patch.object(s,"sample",return_value=state("名字确认",520)), \
                self.assertRaises(StopTest):
            s.press("B","名字确认",state().pointer,word=123)
        self.assertFalse(s.link.control)

    def test_screen_detection(self):
        for name in ("取名键盘","结束列","名字确认","其他画面"):
            self.assertEqual(state(name).stage,name)
        self.assertEqual(Sample(25,0,bytes(96)).stage, "其他画面")
        t = bytearray(state("结束列").tasks)
        t[5] = 3
        t[8] = 0
        self.assertEqual(Sample(25,0,t).stage, "切换键盘")

    def test_cancel_before_input(self):
        pipe = Pipe()
        s = Session(Link(pipe,pipe))
        s.stop.set()
        with self.assertRaises(StopTest):
            s.run(Plan(520))
        self.assertEqual(pipe.written,[])

    def test_wrong_keyboard_and_wrong_game(self):
        game = next(iter(GAMES))
        for actual in (game,0):
            pipe = Pipe(packet(struct.pack("<Q",actual)))
            s = Session(Link(pipe,pipe))
            s.title, s.identified = game, True
            with patch.object(s, "sample", return_value=state("其他画面")), self.assertRaises(StopTest):
                s.press("A","取名键盘",state().pointer)
            self.assertNotIn(b"click A\r\n", pipe.written)

    def test_identical_tid_uses_transition_and_name(self):
        title = next(iter(GAMES))
        for name, valid in [(b"\x01\xff", True), (b"\xbb\xff", False)]:
            pipe = Pipe(packet(struct.pack("<Q",title))+packet(struct.pack("<I",0x02024550))+packet(name))
            s = Session(Link(pipe,pipe))
            s.title, s.game, s.identified = title, GAMES[title], True
            with patch.object(s, "sample", side_effect=[state("名字确认",0,105),state("名字确认",0,109)]):
                if valid:
                    self.assertEqual(s.confirm_result(state().pointer),0)
                else:
                    with self.assertRaises(StopTest):
                        s.confirm_result(state().pointer)

    def test_no_false_hit_on_stale_word(self):
        title = next(iter(GAMES))
        pipe = Pipe(packet(struct.pack("<Q",title)))
        s = Session(Link(pipe,pipe))
        s.title, s.game, s.identified = title, GAMES[title], True
        with patch.object(s, "sample", side_effect=[state("名字确认",520,105),state("名字确认",998,109)]):
            with self.assertRaises(StopTest):
                s.confirm_result(state().pointer)

    def test_success_terminates_early(self):
        pipe = Pipe(packet(struct.pack("<I",243)))
        s = Session(Link(pipe,pipe), report=lambda m:None)
        s.title = next(iter(GAMES))
        s.game, s.clock = GAMES[s.title], GAMES[s.title].vb
        with TemporaryDirectory() as tmp, patch.object(s, "calibrate", return_value=state()), \
                patch.object(s, "press", side_effect=[160,200,240]) as send, \
                patch.object(s, "confirm_result", return_value=520):
            path = Path(tmp)/"test.csv"
            self.assertTrue(s.run(Plan(520,100), path))
            self.assertEqual([args[0][0] for args in send.call_args_list],["A","PLUS","A"])
            with path.open(encoding="utf-8-sig") as f:
                records = list(csv.DictReader(f))
            self.assertEqual(len(records),1)
            self.assertEqual(records[0]["observed"],"00520")
            self.assertEqual(records[0]["wait_observed"],"40")
