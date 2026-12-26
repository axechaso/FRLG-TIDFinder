from contextlib import nullcontext
from dataclasses import asdict
import json
from pathlib import Path
from struct import pack_into
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from experiments import switch_factors as f, switch_factor_report as report
from experiments import switch_factor_mgba as music, switch_factor_seed as title
from switch_usb import StopTest


def presses(arm):
    cmd,lead,observe,hold=arm.keyboard()
    t=-lead
    events=[]
    for item in cmd.removeprefix("clickSeq ").split(","):
        if item.startswith("W"):t+=int(item[1:])
        else:events.append((t,item))
    return events


class Design(TestCase):
    def test_only_one_plan_parameter_varies(self):
        for name in f.LABELS:
            plan=f.design(name)
            self.assertEqual("".join(k for k,a in plan),"ABBA")
            a,b,c,d=[a for k,a in plan]
            self.assertEqual(a,d)
            self.assertEqual(b,c)
            self.assertEqual([k for k in asdict(a) if getattr(a,k)!=getattr(b,k)],[name])
        with self.assertRaises(ValueError):f.design("combined")
        with self.assertRaises(ValueError):f.run("hold",attempts=13)

    def test_keyboard_schedules_and_preamble(self):
        base=presses(f.Condition())
        self.assertEqual(base,[(0,"+A"),(42,"-A"),(1500,"+A"),(1542,"-A"),
                               (2166,"+PLUS"),(2208,"-PLUS"),(9800,"+A"),(9842,"-A")])
        self.assertEqual(f.Condition().keyboard()[0],f.Condition(reads=4).keyboard()[0])
        self.assertEqual(presses(f.Condition(lead=0)),base)
        self.assertEqual(presses(f.Condition(hold=210)),base[:-1]+[(10010,"-A")])
        self.assertEqual(presses(f.Condition(select=1)),base[:-2]+[(3000,"+MINUS"),(3042,"-MINUS")]+base[-2:])
        self.assertEqual(presses(f.Condition(exit=587)),base[:-2]+[(9783,"+A"),(9825,"-A")])

    def test_pair_uses_preconditions_only_and_rejects_unrelated_pairs(self):
        a={k:1 for k in report.FIELDS}
        a.update({"组别":"A","位置":1,"状态":"完成","文件":"a","单项":"hold","设置":"42","轮次":1,"实测TID":"65534"})
        b={**a,"组别":"B","位置":2,"轮次":2,"实测TID":"00001"}
        self.assertEqual(report.pair_result(a,b)["前置一致时差值"],3)
        b["节拍基准"]=2
        self.assertIsNone(report.pair_result(a,b)["前置一致时差值"])
        b["节拍基准"]=None
        self.assertEqual(report.pair_result(a,b)["未捕获"],"节拍基准")
        b["文件"]="b"
        with self.assertRaises(ValueError):report.pair_result(a,b)

    def test_predeclared_order_pause_resume_and_log_validation(self):
        with TemporaryDirectory() as d,patch.object(f,"DATA",Path(d)),patch("switch_usb.DATA",Path(d)), \
                patch.object(f.cold,"find_seed",return_value=[f.cold.SeedRow(106,25134,0x2CEE)]), \
                patch.object(f.switch_home,"relaunch") as reset,patch.object(f,"Trial") as fake:
            folder=Path(d)
            link=SimpleNamespace(read_calls=0)
            def check_pre(t):
                lines=next(folder.glob("*.plans.ndjson")).read_text().splitlines()
                self.assertEqual(len(lines),reset.call_count+1)
                self.assertNotIn("tid",json.loads(lines[-1]))
                self.assertEqual(json.loads(lines[-1])["settings"],asdict(t.arm))
            reset.side_effect=check_pre
            t=fake.return_value
            t.title_press.side_effect=[0x7604,f.SEED,StopTest("中止"),f.SEED,f.SEED,f.SEED]
            def name(*args,**kwargs):
                t.timeline.append(dict(vb=5380,scheduled=5393,command=t.arm.keyboard()[0]))
                return dict(planned_f0=2240,planned_base=2721,keyboard_reads=t.arm.reads,
                            observations=[2242,2721],story_presses=46,tid="11171")
            t.to_name.side_effect=name
            options=dict(path=Path(d),attempts=6,connector=lambda:nullcontext(link),report=lambda s:None)
            with self.assertRaises(StopTest):f.run("reads",**options)
            with self.assertRaises(ValueError):f.run("select",resume=True,**options)
            self.assertTrue(f.run("reads",resume=True,**options))
            path=next(folder.glob("factor-*.jsonl"))
            rows=report.analyze(path)
            self.assertEqual([r["状态"] for r in rows],["偏行","完成","中止","完成","完成","完成"])
            self.assertEqual([r["组别"] for r in rows],list("AABBBA"))
            self.assertEqual([r["顺序"] for r in report.pairs(rows)],["AB","BA"])
            self.assertEqual(f.cold.history(folder,None),{})
            self.assertEqual(f.switch_phase.history(folder,None),{})
            pre=path.with_suffix(".plans.ndjson")
            data=pre.read_text().splitlines()
            data[-1]="{}"
            pre.write_text("\n".join(data)+"\n")
            self.assertEqual(report.analyze(path)[-1]["状态"],"计划不符")
            self.assertEqual(len(report.pairs(report.analyze(path))),1)

    def test_emulator_interventions_are_local_and_bounded(self):
        s=bytearray(music.PLAYER+60)
        pack_into("<I",s,music.PLAYER,music.SONG)
        pack_into("<I",s,music.PLAYER+52,0x68736D53)
        pack_into("<HH",s,music.PLAYER+32,118,118)
        t=music.lag(bytes(s))
        self.assertEqual([i for i,(a,b) in enumerate(zip(t,s)) if a!=b],[music.PLAYER+34])
        with self.assertRaises(ValueError):music.lag(t)
        state=bytearray(0x41004)
        pack_into("<ii",state,0x218,-10298,55238)
        pack_into("<H",state,0x506,128)
        original=bytes(state)
        self.assertEqual(title.phase(original,title.NATURAL),original)
        new=title.phase(original,0x2CEE)
        self.assertEqual(new[:0x218]+new[0x220:],original[:0x218]+original[0x220:])
        self.assertNotEqual(new,original)
        with self.assertRaises(ValueError):title.phase(bytes(len(state)),0x2CEE)
