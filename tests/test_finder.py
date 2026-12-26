import csv
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import patch

from emulator import GAMES, active_tid, naming_phase, read_rom, timer_origin, trainer_id
from experiments.phase_validation import record, validation_groups
from finder import MIN_F2, PHASE_TICKS, Profile, delta, id16, neighbors, write_json


class TimingTests(unittest.TestCase):
    def test_active_record_only(self):
        state = bytearray(0x61000)
        for loc in (0x45500, 0x4553c):
            state[loc:loc+6] = b"\x01" + b"\xff" * 5
        struct.pack_into("<I", state, 0x19000 + 0x504c, 0x0202453c)
        struct.pack_into("<H", state, 0x4553c + 10, 31415)
        self.assertEqual(active_tid(state, False), 31415)
        with self.assertRaises(RuntimeError):
            active_tid(state, True)

    def test_modular_distance_and_bounds(self):
        self.assertEqual(delta(65535, 0), -1)
        self.assertEqual(delta(0, 65535), 1)
        for value in [-1, 65536, 1.5]:
            with self.assertRaises(ValueError):
                id16(value)

    def test_timer_registers(self):
        state = bytearray(0x61000)
        state[0x506] = 0x80
        struct.pack_into("<I", state, 12, 1_000_003)
        struct.pack_into("<i", state, 0x218, -7200)
        struct.pack_into("<H", state, 0x504, 32)
        self.assertEqual(timer_origin(state), (1_000_003 - 7200 - 32) % 65536)
        with self.assertRaises(RuntimeError):
            trainer_id(state)
        state[0x506] = 0
        struct.pack_into("<H", state, 0x41000, 65535)
        self.assertEqual(trainer_id(state), 65535)
        with self.assertRaises(RuntimeError):
            timer_origin(state)

    def test_index_matches_brute_force(self):
        p = Profile("fr", 10, [65532, 0, 12, 8], [65532, 12, 33, 65533, 2, 0, 0, 9])
        p.remember(11, 182, 23)
        p.remember(12, 182, 65535)
        for target in [0, 1, 11, 23, 65535, 65487]:
            for radius in [0, 1, 12, 128]:
                result = p.search(target, radius)
                expected = [p.at(a, b) for a in range(10, 14) for b in range(180, 188)
                            if p.contains(a, b) and abs(delta(p.at(a, b).value, target)) <= radius]
                self.assertCountEqual(expected, result)
                self.assertEqual(len(result), len(set(r.pair for r in result)))

    def test_phase_measurement(self):
        s = bytearray(0x61000)
        for english, v, offset, check in [(False, 0, 0x914, 0x77e), (True, 2, 0xa20, 0x802)]:
            struct.pack_into("<H", s, 0x41000 + offset, v)
            with self.assertRaises(RuntimeError):
                naming_phase(s, english)
            struct.pack_into("<H", s, 0x41000 + check, v + 1)
            self.assertEqual(naming_phase(s, english), 4 + v)
        with self.assertRaises(ValueError):
            Profile("fr", 10, [12], [234], phases=[4, 5])

    def test_phase_index_wrap_and_exact_match(self):
        p = Profile("fr", 100, [0, 2, 65535, 35], [3, 1, 65535, 65530, 1701, 63840, 12, 55] * 3,
                    phases=[5, 5, 4, 4])
        p.remember(101, 180, 0)
        rows = [p.at(a, b) for a in range(100, 104) for b in range(180, 204) if p.contains(a, b)]
        self.assertEqual({r.adjustment for r in rows}, {-PHASE_TICKS, 0, PHASE_TICKS})
        for r in rows:
            if r.f1 == p.first:
                self.assertEqual(r.adjustment, 0)
        for target in {0, 1, 65535, *(r.value for r in rows)}:
            for radius in (0, 8, 128):
                self.assertCountEqual(p.search(target, radius),
                                      [r for r in rows if abs(delta(r.value, target)) <= radius])

    def test_independent_measurements(self):
        groups = list(validation_groups())
        self.assertEqual([p.key for p, _ in groups], list(GAMES))
        for p, saved in groups:
            self.assertEqual(len(saved), 288)
            self.assertEqual(len({r[1] for r in saved}), 36)
            self.assertEqual(len({tuple(r[1:3]) for r in saved}), len(saved))
            self.assertTrue({a for a, _ in p.known}.isdisjoint(r[1] for r in saved))
            self.assertEqual(saved, [record(p, *r[1:4]) for r in saved])
            self.assertLess(sum(abs(r[-1]) for r in saved), sum(abs(r[-2]) for r in saved))

    def test_filtering_and_invalid_ranges(self):
        p = Profile.load("fr", cached=False)
        self.assertTrue(p.contains(p.first, p.max_f2))
        self.assertFalse(p.contains(p.first + 1, p.max_f2))
        self.assertEqual(len(p.search(0, 0, (2093, 2093), (587, 587))), 1)
        self.assertEqual(p.search(3, 0, (2093, 2093), (587, 587)), [])
        with self.assertRaises(ValueError):
            p.search(0, f2_range=(400, 200))
        with self.assertRaises(ValueError):
            p.search(0, radius=-1)

    def test_cold_samples_and_coverage(self):
        for k in GAMES:
            p = Profile.load(k, cached=False)
            self.assertEqual(len(p.starts), 1550)
            self.assertEqual(len(p.stops), 3450)
            for a, b in p.cold:
                row = p.at(a, b)
                self.assertTrue(row.cold)
                self.assertIn(row, p.search(row.actual, 0))
                self.assertNotIn(row, p.plan([row], row.actual))
            for target in [0, 12345, 65535]:
                self.assertEqual(p.search(target)[0].actual, target)
            for target in [33456, 54321, 65534]:
                self.assertTrue(p.search(target, 0))

    def test_neighbor_lookup_and_limits(self):
        p = Profile.load("fr", cached=False)
        window = neighbors(p, 2564, 242, 2)
        self.assertEqual(len(window), 25)
        self.assertEqual([r.pair for r in window if r.actual == 41139], [(2564, 243)])
        self.assertEqual(p.at(2564, 242).actual, 31415)
        self.assertEqual(len(neighbors(p, p.first, MIN_F2, 1)), 4)
        with self.assertRaises(ValueError):
            neighbors(p, 1, 5, 1)

    def test_observation_persistence_and_game_isolation(self):
        with tempfile.TemporaryDirectory() as folder, patch("finder.HOME", Path(folder)):
            p = Profile.load("fr")
            r = p.plan(p.search(8888), 8888)[0]
            p.remember(*r.pair, 0, cold=True)
            p.save()
            cached = Profile.load("fr").at(*r.pair)
            self.assertEqual(cached.actual, 0)
            self.assertTrue(cached.cold)
            self.assertNotIn(r.pair, Profile.load("lg").cold)
            with self.assertRaises(ValueError):
                p.remember(*r.pair, 123)
            write_json(p.cache, [[-1, 0, 42, True], [1], None])
            self.assertNotIn(r.pair, Profile.load("fr").cold)

    def test_wrong_rom_is_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "bad.gba"
            p.write_bytes(b"bad")
            with self.assertRaises(ValueError):
                read_rom(p, "fr")


class DesktopTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from desktop import QApplication, STYLE
        cls.owns_app = QApplication.instance() is None
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setStyle("Fusion")
        cls.app.setStyleSheet(STYLE)

    @classmethod
    def tearDownClass(cls):
        if cls.owns_app:
            import gc
            gc.collect()
            cls.app.shutdown()

    def setUp(self):
        from desktop import Window, Qt
        self.w = Window()
        self.w.setAttribute(Qt.WA_DontShowOnScreen)
        self.w.show()
        self.app.processEvents()

    def tearDown(self):
        import shiboken6
        self.w.close()
        shiboken6.delete(self.w)
        del self.w

    def test_input_and_switching(self):
        w = self.w
        for i in range(3):
            w.game.setCurrentIndex(i)
            self.assertEqual(w.selected().actual, 0)
            self.assertTrue(w.selected().cold)
            self.assertEqual(len(w.time_model.items), 8)
            self.assertEqual(int(w.time_model.items[3][0]), 972 + w.selected().f1)
            self.assertEqual(int(w.time_model.items[6][0]), 972 + sum(w.selected().pair))
        w.tid.setText("65536")
        self.assertFalse(w.search())
        w.tid.setText("000000")
        self.assertFalse(w.search())

    def test_usb_page(self):
        from switch_usb import StopTest
        w = self.w
        w.tabs.setCurrentIndex(w.usb_index)
        self.app.processEvents()
        self.assertFalse(w.game.isVisible())
        self.assertTrue(w.usb_check.isVisible())
        self.assertIsNone(w.usb_worker)
        w.usb_tid.setText("66666")
        w.usb_run.click()
        self.assertIsNone(w.usb_worker)
        with patch("switch_usb.work", side_effect=StopTest("没有设备")):
            w.usb_check.click()
            self.assertTrue(w.usb_worker.wait(2000))
            self.app.processEvents()
            self.assertIsNone(w.usb_worker)
        self.assertIn("没有设备", w.usb_log.toPlainText())
        w.usb_kind.setCurrentIndex(1)
        self.assertFalse(w.quick_panel.isVisible())
        self.assertTrue(w.soft_panel.isVisible())
        self.assertEqual(w.usb_model.headers[3:5], ["F1", "F2"])
        w.usb_tid.setText("520")
        w.usb_cases.setCurrentIndex(1)
        with patch("desktop.switch_soft.run",return_value=True) as soft:
            w.usb_run.click()
            self.assertTrue(w.usb_worker.wait(2000))
            self.app.processEvents()
            self.assertEqual(soft.call_args.args, (["0","1","1","0"],520))
            self.assertIn("00520", w.usb_summary.text())
        w.usb_kind.setCurrentIndex(0)
        w.tabs.setCurrentIndex(0)
        self.assertTrue(w.game.isVisible())

    def test_hardware_lookup_and_execution(self):
        import switch_finder as hw
        w=self.w
        w.tabs.setCurrentIndex(w.usb_index)
        w.usb_kind.setCurrentIndex(2)
        book=hw.HardwareBook()
        route=hw.Route(1081,2673,587,(180,))
        book.add(route,56818)
        def fake(**kwargs):
            kwargs["notify"](dict(round=1,target="56818",estimate="56818",tid="56818",f1=2673,
                                  f2=587,select=[180],matched=True,hit=True))
            return True
        with patch("desktop.switch_finder.HardwareBook.load",return_value=book), \
                patch("desktop.switch_finder.follow",side_effect=fake) as cmd:
            w.usb_tid.setText("00520")
            w.usb_lookup.click()
            w.find_probe.setChecked(False)
            w.usb_run.click()
            self.assertIsNone(w.usb_worker)
            cmd.assert_not_called()
            self.assertEqual(w.find_list.count(),2)
            w.find_list.activated.emit(1)
            self.assertEqual(w.usb_tid.text(),"56818")
            self.assertEqual(w.usb_model.items[0][1],"56818")
            w.usb_run.click()
            self.assertTrue(w.usb_worker.wait(2000))
            self.app.processEvents()
            self.assertEqual(cmd.call_args.kwargs["first"].route,route)
            self.assertEqual(w.usb_model.items[0][-1],"命中")
            self.assertIn("命中",w.usb_summary.text())
            w.usb_record(dict(round=2,target="56818",estimate="56818",tid="56818",f1=2673,
                              f2=587,select=[180,231],requested_select=[180,230],matched=False,hit=True))
            self.assertEqual(w.usb_model.items[-1][-2: ],("180 230→180 231","命中 · 偏帧"))
        w.usb_kind.setCurrentIndex(0)
        w.tabs.setCurrentIndex(0)

    def test_menu_switch_clears_hardware_selection(self):
        from switch_finder import HardwareBook,Route
        w=self.w
        w.tabs.setCurrentIndex(w.usb_index)
        w.usb_kind.setCurrentIndex(2)
        books={key:HardwareBook(key) for key in ("ordinary","empty")}
        books["ordinary"].add(Route(1081,2673,587),58790)
        books["empty"].add(Route(1081,2673,587),2340)
        with patch("desktop.switch_finder.HardwareBook.load",side_effect=lambda menu:books[menu]):
            w.usb_tid.setText("58790")
            w.usb_lookup.click()
            self.assertEqual(w.hardware_plan(58790)["menu"],"ordinary")
            w.find_probe.setChecked(True)
            w.usb_menu.setCurrentIndex(1)
            self.assertFalse(w.find_rows)
            self.assertFalse(w.find_probe.isChecked())
            self.assertEqual(w.find_list.findData(58790),-1)
            w.usb_tid.setText("02340")
            w.usb_lookup.click()
            self.assertEqual(w.hardware_plan(2340)["menu"],"empty")
            w.usb_preview.click()
            self.assertEqual(w.calibration_route(),Route(1081,2673,587))
            self.assertEqual(w.usb_model.items[0][1],"02340")
            self.assertFalse(w.cal_mode.model().item(w.cal_mode.findData("frame0")).isEnabled())
            w.usb_kind.setCurrentIndex(2)
            w.usb_menu.setCurrentIndex(0)
        w.tabs.setCurrentIndex(0)

    def test_factor_preview_does_not_connect_or_reuse_target(self):
        w=self.w
        w.tabs.setCurrentIndex(w.usb_index)
        w.usb_tid.setText("99999")
        with patch("desktop.switch_factors.run",return_value=True) as ctl, \
                patch("desktop.switch_home.DEVICE") as device, patch.object(w,"factor_history"):
            device.is_file.return_value=True
            w.usb_kind.setCurrentIndex(5)
            self.assertFalse(w.usb_tid.isVisible())
            self.assertFalse(w.usb_watch.isVisible())
            self.assertEqual([r[-1] for r in w.usb_model.items],["0","4","4","0"])
            w.factor_kind.setCurrentIndex(w.factor_kind.findData("select"))
            self.assertEqual([r[4] for r in w.usb_model.items],["0","1","1","0"])
            self.assertFalse(w.factor_resume.isChecked())
            w.cold_path=Path("fr_eng_nx.bin")
            ctl.assert_not_called()
            w.usb_run.click()
            self.assertTrue(w.usb_worker.wait(2000))
            self.app.processEvents()
            self.assertEqual(ctl.call_args.kwargs["factor"],"select")
            self.assertNotIn("target",ctl.call_args.kwargs)
        w.usb_kind.setCurrentIndex(4)
        self.assertTrue(w.usb_tid.isVisible())
        w.tabs.setCurrentIndex(0)

    def test_cold_reverse_then_run_keeps_watch_separate(self):
        from experiments.switch_cold import SeedRow
        w=self.w
        w.tabs.setCurrentIndex(w.usb_index)
        self.assertEqual(w.usb_kind.currentIndex(),4)
        w.cold_path=Path("fr_eng_nx.bin")
        w.cold_auto.setChecked(False)
        w.usb_tid.setText("58797")
        def history(*,watch,with_adjust):
            return {"run": (0x2CEE,106,2673,587,61229 if watch else 58797,3 if watch else 4)}
        def fake(**kwargs):
            kwargs["notify"](dict(round=1,mode="cold_switch",index=106,adjust=4,target=58797,
                                   seed=0x2CEE,seed_hit=True,target_seed=0x2CEE,reads=30,tid="58797"))
            return True
        with patch("desktop.switch_cold.find_seed",return_value=[SeedRow(106,25134,0x2CEE)]), \
                patch("desktop.switch_cold.history",side_effect=history), \
                patch("desktop.switch_cold.run",side_effect=fake) as cmd:
            w.cold_reverse()
            self.assertEqual(w.cold_seed.text(),"2CEE")
            self.assertEqual(w.cold_action.currentIndex(),1)
            self.assertEqual(w.usb_model.items[0][5],"58797")
            w.cold_watch.setChecked(True)
            self.assertEqual(w.usb_model.items[0][5],"61229")
            w.usb_tid.setText("61229")
            w.cold_reverse()
            self.assertEqual(w.cold_adjust.value(),3)
            self.assertIn("历史预测 61229",w.usb_log.toPlainText())
            w.cold_watch.setChecked(False)
            w.usb_tid.setText("58797")
            w.cold_reverse()
            self.assertEqual(w.cold_adjust.value(),4)
            cmd.assert_not_called()
            w.usb_run.click()
            self.assertTrue(w.usb_worker.wait(2000))
            self.app.processEvents()
            plan=cmd.call_args.kwargs
            self.assertEqual((plan["seed"],plan["target"],plan["attempts"]),(0x2CEE,58797,1))
            self.assertEqual(plan["index"],106)
            self.assertFalse(plan["watch"])
            self.assertEqual(w.usb_model.items[0][-2:],("58797","30"))
        w.tabs.setCurrentIndex(0)

    def test_sequence_is_displayed_without_faked_frames(self):
        w=self.w
        w.tabs.setCurrentIndex(w.usb_index)
        w.usb_kind.setCurrentIndex(3)
        w.cal_mode.setCurrentIndex(w.cal_mode.findData("sequence"))
        self.assertEqual(w.cal_rounds.maximum(),12)
        self.assertIn("静默",w.usb_log.toPlainText())
        w.cal_rounds.setValue(4)
        def fake(**kwargs):
            kwargs["notify"](dict(mode="keyboard_script",round=1,actual=None,reads=0,
                                   quiet=True,tid="02413",initial_seed=0x2BA0))
            return True
        with patch("desktop.switch_sequence.run",side_effect=fake) as cmd:
            w.usb_tid.setText("02413")
            w.usb_run.click()
            self.assertTrue(w.usb_worker.wait(2000))
            self.app.processEvents()
            self.assertEqual(cmd.call_args.kwargs["arms"],"sqqs")
            self.assertEqual(w.usb_model.items[0][-2:],("—","—"))
        w.cal_rounds.setValue(1)
        w.cal_mode.setCurrentIndex(0)
        w.usb_kind.setCurrentIndex(2)
        w.tabs.setCurrentIndex(0)

    def test_switch_clock_preview_and_control(self):
        from switch_finder import HardwareBook,Route
        w=self.w
        w.tabs.setCurrentIndex(w.usb_index)
        book=HardwareBook()
        for x,b,taps,tid in ((2673,587,(),58792),(2673,587,(180,),56818),
                             (2673,588,(),11341),(2675,586,(),39050)):
            book.add(Route(1081,x,b,taps),tid)
        def complete(**kwargs):
            kwargs["notify"](dict(round=1,estimate=18991,tid="18984",seed_menu=[550,14459,0],
                             f1=2675,f2=585,matched=True,prediction_error=-7))
            return False
        with patch("desktop.switch_finder.HardwareBook.load",return_value=book), \
                patch("desktop.switch_calibrate.collect",side_effect=complete) as fn:
            w.usb_tid.setText("18991")
            w.usb_kind.setCurrentIndex(3)
            w.cal_mode.setCurrentIndex(0)
            w.cal_f1.setValue(2675)
            w.cal_f2.setValue(585)
            w.cal_show.click()
            self.assertEqual(w.usb_model.items[0][1],"18991")
            self.assertEqual(w.usb_model.highlight,set())
            fn.assert_not_called()
            w.usb_run.click()
            self.assertTrue(w.usb_worker.wait(2000))
            self.app.processEvents()
            self.assertEqual(fn.call_args.kwargs["fixed"],Route(1081,2675,585))
            self.assertEqual(w.usb_model.items[0][-2:],("387B","-7"))
            w.cal_mode.setCurrentIndex(2)
            self.assertIn("18991",w.usb_summary.text())
            w.cal_mode.setCurrentIndex(0)
        w.usb_kind.setCurrentIndex(2)
        w.tabs.setCurrentIndex(0)

    def test_export_and_nearby(self):
        w = self.w
        w.tid.setText("31415")
        w.search()
        self.assertEqual(w.selected().pair, (2564, 242))
        w.open_near()
        w.observed.setText("41139")
        w.near_search()
        self.assertIn("F2 +1", w.near_hint.text())
        w.use_near()
        self.assertEqual(w.selected().actual, 41139)
        w.only.setChecked(True)
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "test.csv"
            with patch("desktop.QFileDialog.getSaveFileName", return_value=(str(p), "")):
                w.export_tid.click()
                with p.open(encoding="utf-8-sig") as f:
                    rows = list(csv.DictReader(f))
                self.assertEqual(len(rows), 1)
                self.assertEqual(rows[0]["实测 TID"], "41139")
                self.assertEqual(int(rows[0]["8 帧修正（周期）"]), w.selected().adjustment)
                w.export_near.click()
                with p.open(encoding="utf-8-sig") as f:
                    rows = list(csv.DictReader(f))
                self.assertEqual(len(rows), 25)
                self.assertEqual(rows[0]["Δ F2"], "+1")


if __name__ == "__main__":
    unittest.main()
