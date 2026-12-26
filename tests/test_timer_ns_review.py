"""Archived-only review tests."""
import unittest
from experiments.timer_ns_review import signed, segment_rows, closure, title_rows, title_counts, TITLE_TABLE


class Review(unittest.TestCase):
    def test_signed_wrap(self):
        self.assertEqual([signed(i) for i in (65536-41, 1-65535, 65535-1)],[-41,2,-2])

    def test_timing_identity_and_missing_data(self):
        s=segment_rows()
        self.assertEqual((s[1]["window"],s[1]["tail"]),(39870,2579))
        self.assertIsNone(s[-1]["window"])
        r=closure(s)
        self.assertEqual((r["start_residual"],r["read_residual"],r["tid_residual"]),(0,-41,-41))
        self.assertEqual(list(r["segment_residuals"].values()),[None,None,None])
        s[-1]["forecast"]=s[-1]["tid"]
        with self.assertRaises(ValueError):closure(s)

    @unittest.skipUnless(TITLE_TABLE.is_file(),"needs local Ten Lines English title table")
    def test_same_title_snapshot_can_have_two_outcomes(self):
        rows=list(title_rows())
        self.assertEqual(len(rows),8)
        self.assertEqual([r["row_delta"] for r in rows].count(-1),2)
        self.assertTrue(all(row["actual_edge"] is None for row in rows))
        self.assertIn({"2CEE":4,"E475":2},title_counts(rows).values())
