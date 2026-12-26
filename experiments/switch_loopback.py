"""Use actual mGBA state behind simulated sys-botbase USB endpoints. No Switch is opened."""
from __future__ import annotations

import argparse
import csv
from pathlib import Path
import struct
import tempfile
from unittest.mock import patch

from emulator import Emulator, A, START
from finder import HOME, read_json
from switch_usb import GAMES, TRAINER, Link, Plan, Session

TITLES = dict(zip(("fr", "lg", "us"), GAMES))
KEYS = {"PLUS": START, "A": A, "B": 1, "MINUS": 4}


class Adapter:
    def __init__(self, em, game):
        self.em = em
        self.key = game
        self.title = TITLES[game]
        self.g = GAMES[self.title]
        self.base = 0x19000 + (0x5000 if game == "us" else 0x5040)
        self.expected = None
        self.pending = b""
        self.frames = 0
        self.buttons = []

    def advance(self, frames, key=0):
        self.em.step(frames, key)
        self.frames += frames

    def read_region(self, state, addr, count):
        # Map the second fixed clock candidate to the real gMain counter.
        if addr == self.g.vb:
            return bytes(count)
        if TRAINER <= addr < TRAINER + 0x20000:
            start = 0x41000 + addr - TRAINER
        else:
            start = self.base + addr - self.g.rng
            assert 0x19000 <= start <= 0x21000 - count
        return state[start:start+count]

    def write(self, data, timeout):
        if self.expected is None:
            assert len(data) == 4 and not self.pending
            self.expected = int.from_bytes(data, "little")
        else:
            assert len(data) + 2 == self.expected and data.endswith(b"\r\n")
            self.expected = None
            cmd, *params = data.decode().split()
            if cmd == "getTitleID":
                value = struct.pack("<Q", self.title)
            elif cmd == "getVersion":
                value = b"simulated"
            elif cmd in ("peek", "peekMulti"):
                state = self.em.state()
                assert (cmd == "peek") == (len(params) == 2)
                value = b"".join(self.read_region(state,int(addr,0),int(size,0))
                                 for addr,size in zip(params[::2],params[1::2],strict=True))
            elif cmd == "click":
                self.buttons.append(params[0])
                self.advance(3, KEYS[params[0]])
                self.advance(1)
                value = None
            elif cmd == "detachController":
                self.buttons.append("detach")
                value = None
            else:
                raise AssertionError(cmd)
            if value is not None:
                self.pending = struct.pack("<I",len(value)) + value
        return len(data)

    def read(self, size, timeout):
        assert self.pending
        count = min(size, 13)
        chunk, self.pending = self.pending[:count], self.pending[count:]
        return chunk


class Replay(Session):
    def pause(self, seconds=0):
        super().pause(0)
        if seconds > 0:
            self.link.out.advance(max(1, round(seconds * 60)))


def check(game, selects=0, rounds=2, target=64123):
    path = read_json(HOME / "games.json", {})[game]
    with Emulator(game, path) as em, tempfile.TemporaryDirectory() as d:
        em.boot()
        em.step(453)
        em.begin_name()
        em.step(55)
        io = Adapter(em,game)
        records = []
        file = Path(d) / "test.csv"
        with Link(io, io) as link, patch("switch_usb.time.perf_counter", lambda: io.frames / 60):
            runner = Replay(link, report=lambda s: print(s, flush=True), notify=records.append)
            result = runner.run(Plan(target, rounds, 40, 1, selects), file)
        with file.open(encoding="utf-8-sig") as stream:
            data = list(csv.DictReader(stream))
        assert len(data) == len(records) and (result or len(records)==rounds)
        assert io.buttons.count("B") == len(records)-1
        assert io.buttons.count("MINUS") == len(records)*selects
        assert io.buttons[-1] == "detach"
        assert int(data[-1]["observed"]) == int.from_bytes(em.state()[0x41000:0x41002], "little")
        assert result == (int(data[-1]["observed"]) == target)
        print(game, io.buttons, [r.observed for r in records], "passed", flush=True)
        return records


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("game", choices=TITLES)
    p.add_argument("--select", type=int, default=0)
    p.add_argument("--tid", type=int, default=64123)
    args = p.parse_args()
    check(args.game, args.select, target=args.tid)
