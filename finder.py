"""FRLG ID search. All frame intervals are in GBA video frames."""
from __future__ import annotations

from bisect import bisect_left, bisect_right
from dataclasses import dataclass, field
import json
import os
from pathlib import Path

from emulator import CORE_BUILD, GAMES, ROOT, Emulator

HOME = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "FRLG-TIDFinder"
FPS = 16777216 / 280896
MASK = 65535
MIN_F2 = 180
ROUTE = 1
PERIOD = 8
PHASE_TICKS = 1700


def read_json(path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(f".{os.getpid()}.tmp")
    temp.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")) + "\n",
                    encoding="utf-8")
    temp.replace(path)


def id16(value):
    if not isinstance(value, int) or not 0 <= value <= MASK:
        raise ValueError("ID 必须在 00000 到 65535 之间。")
    return value


def delta(value, target):
    return ((value - target + 32768) & MASK) - 32768


@dataclass(frozen=True)
class Row:
    f1: int
    f2: int
    predicted: int
    actual: int | None = None
    cold: bool = False
    adjustment: int = 0

    @property
    def value(self):
        return self.actual if self.actual is not None else self.predicted

    @property
    def pair(self):
        return self.f1, self.f2

    @property
    def label(self):
        if self.cold:
            return "冷启动复验"
        return "模拟器实测" if self.actual is not None else "待验证"


@dataclass
class Profile:
    key: str
    first: int
    starts: list[int]
    stops: list[int]
    known: dict = field(default_factory=dict)
    cold: set = field(default_factory=set)
    phases: list[int] = field(default_factory=list)

    def __post_init__(self):
        if self.phases and (len(self.phases) != len(self.starts)
                            or any(type(v) is not int or not 0 <= v < PERIOD for v in self.phases)):
            raise ValueError("取名相位表与起点不匹配。")
        # Remove the anchor's periodic delay before indexing. The target
        # row's own delay is then applied exactly once in at() and search().
        self.index = sorted(((x - self.delay(0, MIN_F2 + j)) & MASK, j)
                            for j, x in enumerate(self.stops))
        self.last = self.first + len(self.starts) - 1
        self.max_f2 = MIN_F2 + len(self.stops) - 1
        self.cache = HOME / f"{self.key}-v{ROUTE}-{GAMES[self.key][1][:8]}.json"
        self.observations = {}

    @classmethod
    def load(cls, game, *, cached=True):
        data = read_json(ROOT / "profiles" / (game + ".json"), {})
        if (data.get("game"), data.get("sha1"), data.get("version"), data.get("route")) != (
                game, GAMES[game][1], CORE_BUILD, ROUTE):
            raise ValueError("计时表损坏或版本不一致。")
        if not isinstance(data.get("phases"), list) or not data["phases"]:
            raise ValueError("计时表缺少取名相位，请使用与程序配套的计时表。")
        obj = cls(game, data["first"], data["starts"], data["stops"], phases=data["phases"])
        # The reference row is direct, since every stop was measured at first.
        obj.known = {(obj.first, MIN_F2 + j): (v - obj.starts[0]) & MASK
                     for j, v in enumerate(obj.stops)}
        for a, b, t in data.get("verified", []):
            obj.remember(a, b, t, store=False)
        for a, b, t in data.get("cold", []):
            obj.remember(a, b, t, cold=True, store=False)
        if cached:
            records = read_json(obj.cache, [])
            if isinstance(records, list):
                for rec in records:
                    try:
                        a, b, t, cold = rec
                        if type(cold) is not bool:
                            continue
                        obj.remember(a, b, t, cold)
                    except (TypeError, IndexError, ValueError):
                        continue
        return obj

    def remember(self, a, b, t, cold=False, *, store=True):
        if not self.contains(a, b):
            raise ValueError("超出采样范围。")
        pair = a, b
        if pair in self.known and self.known[pair] != t:
            raise ValueError(f"F1={a} F2={b} 的两次实测值不一致，已保留原记录。")
        self.known[pair] = id16(t)
        if cold:
            self.cold.add(pair)
        if store:
            self.observations[pair] = [a, b, t, pair in self.cold]

    def save(self):
        if self.observations:
            write_json(self.cache, list(self.observations.values()))

    def contains(self, f1, f2):
        return (self.first <= f1 <= self.last and MIN_F2 <= f2
                and f1 - self.first + f2 <= self.max_f2)

    def delay(self, i, f2):
        return PHASE_TICKS if self.phases and f2 % PERIOD == self.phases[i] else 0

    def at(self, f1, f2):
        if not self.contains(f1, f2):
            raise ValueError("这一组帧超出计时表。")
        i = f1 - self.first
        j = i + f2 - MIN_F2
        adjustment = self.delay(i, f2) - self.delay(0, i + f2)
        estimate = (self.stops[j] - self.starts[i] + adjustment) & MASK
        return Row(f1, f2, estimate, self.known.get((f1, f2)), (f1, f2) in self.cold, adjustment)

    def _stop_indices(self, center, radius):
        low, high = (center - radius) & MASK, (center + radius) & MASK
        spans = [(low, high)] if low <= high else [(low, MASK), (0, high)]
        for x, y in spans:
            left = bisect_left(self.index, (x,))
            right = bisect_right(self.index, (y, len(self.stops)))
            for _, j in self.index[left:right]:
                yield j

    def search(self, target, radius=8, f1_range=None, f2_range=None):
        id16(target)
        if not 0 <= radius <= 128:
            raise ValueError("候选容差应在 0 到 128 之间。")
        lo1, hi1 = f1_range or (self.first, self.last)
        lo2, hi2 = f2_range or (MIN_F2, self.max_f2)
        if lo1 > hi1 or lo2 > hi2:
            raise ValueError("帧范围起点不能大于终点。")
        rows = [self.at(a, b) for (a, b), t in self.known.items()
                if lo1 <= a <= hi1 and lo2 <= b <= hi2 and abs(delta(t, target)) <= radius]
        delays = (0, PHASE_TICKS) if self.phases else (0,)
        for a in range(max(lo1, self.first), min(hi1, self.last) + 1):
            i = a - self.first
            for delay in delays:
                center = (self.starts[i] + target - delay) & MASK
                for j in self._stop_indices(center, radius):
                    b = MIN_F2 + j - i
                    if (max(MIN_F2, lo2) <= b <= hi2 and self.delay(i, b) == delay
                            and (a, b) not in self.known):
                        rows.append(self.at(a, b))
        return sorted(rows, key=lambda r: (
            0 if r.actual == target else 1, not r.cold, abs(delta(r.value, target)),
            r.actual is None, r.f1 + r.f2, r.f1))

    def plan(self, rows, target):
        # On the calibration samples the residual is smaller when both
        # rows have the same delay. Keep the other candidates available.
        def priority(r):
            return (r.adjustment != 0, r.f2 // 360, abs(delta(r.predicted, target)), r.f2)
        return sorted((r for r in rows if r.actual is None), key=priority)


def verify_batch(profile, path, rows, target, stop):
    """Branch only in RAM. Reuse the waiting screen within small sorted batches."""
    match = None
    with Emulator(profile.key, path) as em:
        if em.boot() != profile.first:
            raise RuntimeError("冷启动路径与计时表不一致。")
        base = em.state()
        for index in range(0, len(rows), 16):
            em.restore(base)
            pos = profile.first
            for r in sorted(rows[index:index + 16], key=lambda row: row.f1):
                if stop():
                    return
                em.step(r.f1 - pos)
                pos = r.f1
                before = em.state()
                value, origin = em.evaluate(r.f2)
                if origin != profile.starts[pos - profile.first]:
                    raise RuntimeError("取名起点不匹配，已停止本轮验证。")
                if value == target:
                    match = r, value
                    break
                yield r, value
                em.restore(before)
            if match:
                break
    # Release mGBA before the consumer starts an independent cold replay.
    if match:
        yield match


def replay(profile, path, f1, f2, stop=lambda: False):
    """Replay from reset without loading a state and verify the final save-block ID."""
    if not profile.contains(f1, f2):
        raise ValueError("复验帧超出范围。")
    with Emulator(profile.key, path, render=True) as em:
        start = em.boot()
        if start != profile.first:
            raise RuntimeError("冷启动路径与计时表不一致。")
        if stop():
            return None
        em.step(f1 - start)
        tid, origin = em.evaluate(f2)
        if origin != profile.starts[f1 - start]:
            raise RuntimeError("复验的起始时钟与计时表不符。")
        return em.finish(tid, stop)


def neighbors(profile, f1, f2, radius):
    if not profile.contains(f1, f2):
        raise ValueError("中心帧超出计时表，请检查 F1 和 F2 的总和。")
    if not 0 <= radius <= 8:
        raise ValueError("邻帧半径必须在 0 到 8 之间。")
    return [profile.at(a, b)
            for a in range(f1-radius, f1+radius+1)
            for b in range(f2-radius, f2+radius+1) if profile.contains(a, b)]


def measure_window(profile, path, rows, stop):
    """Branch on entry once per F1, then replay only the last fade for each F2."""
    from itertools import groupby
    rows = sorted(rows, key=lambda r: r.pair)
    with Emulator(profile.key, path) as em:
        origin = em.boot()
        if origin != profile.first:
            raise RuntimeError("冷启动路径与计时表不一致。")
        cursor = origin
        for a, group in groupby(rows, key=lambda r: r.f1):
            if stop():
                return
            em.step(a - cursor)
            cursor = a
            before = em.state()
            if em.begin_name() != profile.starts[a - origin]:
                raise RuntimeError("取名起点不匹配。")
            em.type_name()
            f = 131
            for r in group:
                if stop():
                    return
                em.step(r.f2 - f)
                f = r.f2
                ready = em.state()
                value = em.confirm_name()
                yield r, value
                em.restore(ready)
            em.restore(before)
