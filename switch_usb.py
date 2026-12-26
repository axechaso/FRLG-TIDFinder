"""FRLG desktop companion to USB-Botbase. USB only, no arbitrary console commands."""
from __future__ import annotations

import argparse
import csv
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
import os
import statistics
import struct
import sys
import threading
import time

DATA = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "FRLG-TIDFinder" / "Switch"
TRAINER = 0x1208000
MASK = 0xFFFFFFFF


class StopTest(Exception):
    """Stop without advancing the current dialogue."""


@dataclass(frozen=True)
class Game:
    name: str
    vb: int
    rng: int
    jp: bool

    @property
    def task(self):
        return self.rng + 0x90

    @property
    def char(self):
        return "あ" if self.jp else "A"


# Heap-relative fields from Real96/FRLGSwitchSeedFarmer & GRASS.
# Other languages are deliberately not enabled until their keyboard is tested.
GAMES = {
    0x01006FA0233F8000: Game("火红 · 日版", 0xBD68B304, 0xBD68D230, True),
    0x0100F1E0233FA000: Game("叶绿 · 日版", 0xBD68B304, 0xBD68D230, True),
    0x0100554023408000: Game("火红 · 英文版", 0xBD68B3A4, 0xBD68D2D0, False),
    0x010034D02340E000: Game("叶绿 · 英文版", 0xBD68B3A4, 0xBD68D2D0, False),
}


def elapsed(now, base):
    return (now - base) & MASK


USB_MUTEX = r"Local\FRLG-TIDFinder-Switch-USB"


@contextmanager
def exclusive_usb():
    """Prevent two local TIDFinder processes from interleaving USB packets."""
    if os.name!="nt":
        yield
        return
    import ctypes as ct
    kernel=ct.WinDLL("kernel32",use_last_error=True)
    create=kernel.CreateMutexW
    create.argtypes=(ct.c_void_p,ct.c_int,ct.c_wchar_p)
    create.restype=ct.c_void_p
    kernel.CloseHandle.argtypes=(ct.c_void_p,)
    ct.set_last_error(0)
    handle=create(None,0,USB_MUTEX)
    error=ct.get_last_error()
    if not handle:
        raise StopTest("无法创建 USB 连接锁。")
    try:
        if error==183:
            raise StopTest("另一个 TIDFinder 正在使用 Switch USB。请先停止当前测试。")
        yield
    finally:
        kernel.CloseHandle(handle)


@contextmanager
def get_usb():
    with exclusive_usb():
        with open_device() as link:
            yield link


def open_device():
    import usb.core
    import usb.util
    import usb.backend.libusb0
    import usb.backend.libusb1

    # Prefer the installed libusbK/libusb0 bridge on Windows. No driver changes.
    factories = [usb.backend.libusb0, usb.backend.libusb1]
    if os.name != "nt":
        factories.reverse()
    available = False
    for factory in factories:
        # Frozen apps replace ctypes.util.find_library on Windows. Select an
        # installed system DLL explicitly to keep drivers out of the bundle.
        system = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32"
        dll = system / ("libusb0.dll" if factory == usb.backend.libusb0 else "libusb-1.0.dll")
        if os.name == "nt" and dll.is_file():
            backend = factory.get_backend(find_library=lambda name: str(dll))
        else:
            backend = factory.get_backend()
        if not backend:
            continue
        available = True
        devices = list(usb.core.find(find_all=True, backend=backend, idVendor=0x057E, idProduct=0x3000))
        if len(devices) > 1:
            raise StopTest("检测到多台 Switch。请只保留本次测试的主机。")
        if not devices:
            continue
        dev = devices[0]
        try:
            try:
                cfg = dev.get_active_configuration()
            except usb.core.USBError:
                dev.set_configuration()
                cfg = dev.get_active_configuration()
            iface = cfg[0, 0]
            def endpoint(direction):
                return usb.util.find_descriptor(
                    iface, custom_match=lambda e: usb.util.endpoint_direction(e.bEndpointAddress) == direction
                    and usb.util.endpoint_type(e.bmAttributes) == usb.util.ENDPOINT_TYPE_BULK)
            out, inp = endpoint(usb.util.ENDPOINT_OUT), endpoint(usb.util.ENDPOINT_IN)
            if out is None or inp is None:
                raise StopTest("USB 接口与 Botbase 不符。请先退出文件传输模式。")
            return Link(out, inp, lambda: usb.util.dispose_resources(dev))
        except Exception:
            usb.util.dispose_resources(dev)
            raise
    if not available:
        raise StopTest("未找到可用的 libusb 驱动。请检查原 SeedFarmer 的 USB 环境。")
    raise StopTest("未发现 Switch USB 设备。检查数据线、插件 USB 模式和连接占用。")


class Link:
    """sys-botbase-cpp's default backwards-compatible binary USB framing."""

    def __init__(self, out, inp, dispose=lambda: None):
        self.out = out
        self.inp = inp
        self.dispose = dispose
        self.control = False
        self.broken = False
        self.restore_poll = False
        self.read_calls = 0

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        try:
            if self.control and not self.broken:
                self._request("detachController")
            if self.restore_poll and not self.broken:
                self._request("configure mainLoopSleepTime 50")
        finally:
            self.dispose()

    def fast_poll(self):
        # The same runtime-only option used by Real96's SeedFarmer.
        self._request("configure mainLoopSleepTime 0")
        self.restore_poll = True

    def _read(self, count, deadline):
        data = bytearray()
        while len(data) < count:
            remaining = int(1000 * (deadline - time.monotonic()))
            if remaining <= 0:
                raise StopTest("USB 响应超时，请检查插件是否正常运行。")
            chunk = self.inp.read(count - len(data), timeout=remaining)
            if not chunk or len(chunk) > count - len(data):
                raise StopTest("USB 响应不完整，已停止。")
            data.extend(chunk)
        return bytes(data)

    def _request(self, command, expected=0, *, limit=0):
        if self.broken:
            raise StopTest("USB 连接已失效，请重新连接。")
        try:
            data = (command + "\r\n").encode("ascii")
            for packet in (struct.pack("<I", len(data) + 2), data):
                if self.out.write(packet, timeout=900) != len(packet):
                    raise StopTest("USB 短写，命令状态未确认，停止且不重发。")
            if not (expected or limit):
                return b""
            deadline = time.monotonic() + 1.6
            length, = struct.unpack("<I", self._read(4, deadline))
            if not 0 < length <= (expected or limit) or (expected and length != expected):
                raise StopTest(f"USB 返回 {length} 字节，协议不匹配。请使用插件默认兼容模式。")
            return self._read(length, deadline)
        except OSError as exc:
            self.broken = True
            raise StopTest("USB 通信超时或已断开。已停止，没有重发按键。请检查数据线和插件后重新检测。") from exc
        except Exception:
            self.broken = True
            raise

    def title(self):
        return int.from_bytes(self._request("getTitleID", 8), "little")

    def version(self):
        raw = self._request("getVersion", limit=80)
        return raw.decode("ascii", errors="replace").strip("\0\r\n ")

    def read(self, *parts):
        self.read_calls += 1
        cmd = "peek" if len(parts) == 1 else "peekMulti"
        for address, size in parts:
            cmd += f" 0x{address:X} 0x{size:X}"
        return self._request(cmd, sum(size for _, size in parts))

    def click(self, button):
        if button not in ("A", "PLUS", "MINUS", "B"):
            raise ValueError("当前测试不支持该按键。")
        self.control = True
        self._request("click " + button)


def as_id(text):
    val = str(text).strip()
    if not (val.isascii() and val.isdecimal() and len(val) <= 5 and int(val) <= 65535):
        raise ValueError("目标 TID 应在 00000 到 65535 之间。")
    return int(val)


@dataclass(frozen=True)
class Plan:
    target: int
    rounds: int = 1
    wait: int = 40
    step: int = 1
    selects: int = 0
    resume: bool = False

    def __post_init__(self):
        if type(self.resume) is not bool or any(type(n) is not int for n in (self.target, self.rounds, self.wait, self.step, self.selects)):
            raise ValueError("测试参数应为整数。")
        as_id(self.target)
        if not 1 <= self.rounds <= 10000:
            raise ValueError("轮数需在 1 到 10000 之间。")
        if not 15 <= self.wait <= 3600 or not 0 <= self.step <= 120:
            raise ValueError("确认等待需为 15–3600 帧，步长为 0–120 帧。")
        if not 0 <= self.selects <= 6:
            raise ValueError("SELECT 次数需在 0 到 6 之间。")
        if self.selects and self.wait < 40:
            raise ValueError("切换键盘需要时间，使用 SELECT 时请至少等待 40 帧。")
        if self.wait + self.step * (self.rounds - 1) > 3600:
            raise ValueError("末轮等待超过 3600 帧。请减小步长或设为 0。")


@dataclass(frozen=True)
class Sample:
    vb: int
    word: int
    tasks: bytes
    verified: bool = False

    @property
    def pointer(self):
        return int.from_bytes(self.tasks[:4], "little")

    @property
    def stage(self):
        t = self.tasks
        if t[4:8]==bytes((1,254,255,0)):
            if self.pointer==0x08132BAD:return "操作说明"
            if self.pointer==0x080101E5:return "主菜单"
        # Check task structure and ordering rather than exact ROM addresses.
        if not (0x08080001 <= self.pointer < 0x080C0000 and self.pointer % 2):
            return "其他画面"
        if (t[4:14] == b"\x01\x03\x02\x01\0\0\0\0\x02\0"
                and t[44:52] == b"\x01\x02\xff\x03\0\0\0\0"
                and t[84:88] == b"\x01\0\x01\x02"):
            return "切换键盘"
        if (t[4:8] == b"\x01\xfe\x02\x01" and t[44:48] == b"\x01\x02\xff\x03"
                and t[84:88] == b"\x01\x00\x01\x02"):
            if t[8:12] != b"\x01\0\0\0":
                return "键盘过渡"
            if t[12:14] == b"\x00\x00":
                return "取名键盘"
            if t[12:14] == b"\x02\x00":
                return "结束列"
            return "其他光标"
        if (t[4:10] == b"\x01\x02\x01\x01\0\0" and t[84:88] == b"\x01\xfe\x00\x00"
                and 0x08110001 <= int.from_bytes(t[80:84], "little") < 0x08160000
                and t[90:92] == b"\xc4\xff"):
            return "名字确认"
        return "其他画面"


@dataclass(frozen=True)
class Record:
    attempt: int
    title: str
    game: str
    target: str
    observed: str
    hit: bool
    select_requested: int
    wait_requested: int
    first_a_before: int
    plus_before: int
    select_before: str
    select_seen: str
    confirm_before: int
    confirm_after: int
    wait_observed: int
    clock_offset: str
    plugin: str
    time_local: str


def output_path(prefix, suffix):
    DATA.mkdir(parents=True, exist_ok=True)
    return DATA / f"{prefix}-{datetime.now():%Y%m%d-%H%M%S-%f}{suffix}"


def u32(raw, offset=0):
    return struct.unpack_from("<I", raw, offset)[0]


class Session:
    def __init__(self, link, *, stop=None, report=print, notify=None):
        self.link = link
        self.stop = stop if stop is not None else threading.Event()
        self.report = report
        self.notify = notify or (lambda r: None)
        self.identified = False
        self.plugin = ""
        self.clock = None

    def pause(self, seconds=0):
        # A short Event.wait can occupy a full Windows scheduler tick.
        # Python 3.11+ uses a high-resolution timer for time.sleep on Windows.
        # Check cancellation before and after each short, bounded delay.
        if self.stop.is_set():
            raise StopTest("已停止。没有发送后续按键。")
        if 0<seconds<=.035:
            time.sleep(seconds)
        elif seconds>0:
            self.stop.wait(seconds)
        if self.stop.is_set():
            raise StopTest("已停止。没有发送后续按键。")

    def identify(self):
        self.pause()
        title = self.link.title()
        if title not in GAMES:
            raise StopTest(f"当前标题 {title:016X} 不在日英版火红、叶绿列表内。未发送按键。")
        self.title = title
        self.game = GAMES[title]
        self.plugin = self.link.version()
        self.report(f"{self.game.name}   ·   {title:016X}   ·   插件 {self.plugin}")
        self.identified = True

    def guard(self):
        self.pause()
        if not self.identified or self.link.title() != self.title:
            raise StopTest("游戏已切换或关闭，停止操作。")

    def tune_polling(self):
        # The 2.42 USB loop normally sleeps for 50 ms after each command.
        # Detect that cadence before changing anything. Leave non-default
        # setups alone, in particular consoles already tuned by SeedFarmer.
        if self.plugin != "2.42" or self.link.restore_poll:
            return
        timings = []
        for _ in range(3):
            start = time.perf_counter()
            self.guard()
            timings.append((time.perf_counter() - start) * 1000)
        if statistics.median(timings)>38 and not 48 <= statistics.median(timings) <= 57:
            for _ in range(5):
                start = time.perf_counter()
                self.guard()
                timings.append((time.perf_counter()-start)*1000)
        if 48 <= statistics.median(timings) <= 60 and min(timings)>=39:
            self.link.fast_poll()
            self.report("检测到约 50 ms 的轮询间隔，临时启用快速轮询。正常断开时恢复到 50 ms。")
            self.pause(0.08)

    def calibrate(self, *, automatic=False):
        self.identify()
        if automatic:
            self.tune_polling()
        self.clock = None
        # Real96 VBlank first. Some builds expose the FRLG gMain counter
        # at the other fixed offset. Only select a counter observed ticking.
        vb = self.game.vb
        probes = ((vb, 4), (self.game.rng - 0x1EEC, 4))
        samples, rtt = [], []
        for i in range(12):
            self.pause(0.045 if i else 0)
            before = time.perf_counter()
            raw = self.link.read(*probes)
            after = time.perf_counter()
            samples.append(((before + after) / 2, u32(raw), u32(raw, 4)))
            rtt.append((after - before) * 1000)
        if automatic and self.plugin=="2.42" and max(rtt)>40 and not self.link.restore_poll:
            self.tune_polling()
            if self.link.restore_poll:
                return self.calibrate(automatic=True)
        for col, (address, _) in enumerate(probes, 1):
            diffs = [elapsed(y[col], x[col]) for x,y in zip(samples, samples[1:])]
            rate = sum(diffs) / (samples[-1][0] - samples[0][0])
            if 48 <= rate <= 72 and sum(v > 0 for v in diffs) >= 8:
                self.clock = address
                self.report(f"VBlank {rate:.2f} 帧/秒   ·   USB 往返中位数 {statistics.median(rtt):.2f} ms"
                            f"   ·   最大 {max(rtt):.2f} ms")
                break
        self.guard()
        if automatic:
            quick=[]
            for _ in range(5):
                before=time.perf_counter()
                self.link.read((vb,4))
                quick.append((time.perf_counter()-before)*1000)
            if statistics.median(quick)>14:
                raise StopTest("连续读帧过慢，未发按键。检查插件的 mainLoopSleepTime 和 USB 占用后重试。")
        if self.clock is None:
            raise StopTest("两处已知帧计数都未稳定递增。检查游戏是否在前台、版本和插件。未发送按键。")
        state = self.sample()
        self.report(f"当前 {state.stage}   ·   VBlank {state.vb}   ·   任务 {state.pointer:08X}"
                    f"   ·   计数位置 {self.clock:08X}")
        return state

    def sample(self):
        self.pause()
        if self.clock is None:
            raise StopTest("请先检测帧计数。")
        raw = self.link.read((self.clock, 4), (TRAINER, 2), (self.game.task, 96))
        if len(raw) != 102 or not any(raw):
            raise StopTest("游戏返回数据无效，已停止。")
        return Sample(u32(raw), int.from_bytes(raw[4:6], "little"), raw[6:])

    def wait_state(self, stage, timeout, *, pointer=None):
        deadline = time.monotonic() + timeout
        while True:
            s = self.sample()
            if s.stage == stage and (pointer is None or s.pointer == pointer):
                return s
            if time.monotonic() >= deadline:
                raise StopTest(f"等待「{stage}」超时，当前为「{s.stage}」。请检查画面，未继续按键。")
            self.pause(0.055)

    def wait_frames(self, base, goal):
        # Poll more frequently close to the requested VBlank. This tracks
        # a dispatch boundary, not the frame on which GBA accepts the input.
        deadline = time.monotonic() + goal / 45 + 2
        while True:
            self.pause()
            now = u32(self.link.read((self.clock, 4)))
            passed = elapsed(now, base)
            if passed > goal + 300 or time.monotonic() > deadline:
                raise StopTest("帧计数跳变或停滞，本轮已中止。")
            if passed >= goal - 2:
                return
            self.pause(min(0.12, max(0.001, (goal - passed - 2) / 65)))

    def press(self, btn, expected, pointer, *, timing=None, word=None):
        self.guard()
        if timing:
            self.wait_frames(*timing)
            self.guard()
        state = self.sample()
        if timing:
            base, delay = timing
            until = time.monotonic() + 1.0
            while elapsed(state.vb, base) < delay:
                if time.monotonic() > until:
                    raise StopTest("按键前帧计数停止，已中止。")
                self.pause(0.002)
                state = self.sample()
            if elapsed(state.vb, base) > delay + 30:
                raise StopTest("按键前帧计数跳变，已中止。")
        if state.stage != expected or state.pointer != pointer:
            raise StopTest(f"按 {btn} 前状态不符，当前为「{state.stage}」，已停。")
        if word is not None and word != state.word:
            raise StopTest("确认框里的 TID 已变化，未发送返回键。")
        self.pause()
        self.link.click(btn)
        return state.vb

    def confirm_result(self, pointer, *, expected_name="A", expected_gender=None):
        # Both state transition and new name in active SaveBlock2 required.
        # Do not treat a non-changing seed as proof of a failed attempt.
        s = self.wait_state("名字确认", 5, pointer=pointer)
        self.guard()
        self.pause(0.07)
        later = self.sample()
        if later.stage != s.stage or later.word != s.word or later.pointer != pointer:
            raise StopTest("确认画面或 TID 不稳定，未记录本轮。")
        if not 0 < elapsed(later.vb, s.vb) < 90:
            raise StopTest("核对 TID 时帧计数异常。")
        ptr = u32(self.link.read((self.game.rng + 12, 4)))
        if not 0x02020000 <= ptr <= 0x0203FFF0 or ptr & 3:
            raise StopTest("主角资料指针无效。请核对游戏版本。")
        self.confirmed_name=self.confirmed_gender=None
        if self.game.jp:
            if expected_name not in (None,"A"):
                raise ValueError("英文主角名只适用于英文火红。")
            expected=b"\x01\xff"
        elif expected_name is None:
            from experiments.switch_name import decode
            raw=self.link.read((TRAINER+ptr-0x02020000,9))
            try:detected=decode(raw[:8])
            except ValueError as exc:raise StopTest("当前主角名字段无效，已停止。") from exc
            if len(raw)!=9 or raw[8] not in (0,1):raise StopTest("当前主角性别字段无效，已停止。")
            expected=raw
        else:
            from experiments.switch_name import encode
            expected=encode(expected_name)
        actual=self.link.read((TRAINER+ptr-0x02020000,9 if expected_gender is not None else len(expected)))
        if actual[:len(expected)]!=expected:
            raise StopTest("当前主角名与计划不符，已停止。")
        if expected_gender is not None:
            from experiments.switch_name import gender_byte
            if actual[8]!=gender_byte(expected_gender):
                raise StopTest("当前主角性别与计划不符，已停止。")
        self.confirmed_name=self.game.char if self.game.jp else (detected if expected_name is None else expected_name)
        if len(actual)==9:self.confirmed_gender=("男","女")[actual[8]]
        return later.word

    def run(self, plan, path=None):
        if not isinstance(plan, Plan):
            raise ValueError("需要有效测试参数。")
        s = self.calibrate(automatic=True)
        if s.stage == "名字确认" and plan.resume:
            current = self.confirm_result(s.pointer)
            if current == plan.target:
                self.report(f"当前已命中 TID {current:05d}，保留确认框。未发送按键。")
                return True
            self.report(f"当前 TID {current:05d}，按 B 返回主角取名键盘。")
            self.press("B", "名字确认", s.pointer, timing=(s.vb, 280), word=current)
            s = self.wait_state("取名键盘", 6, pointer=s.pointer)
            self.pause(0.15)
        if s.stage != "取名键盘":
            raise StopTest("请停在主角取名的空白键盘，光标放在左上角。若停在上次的确认框，可启用从确认框继续。未发送按键。")
        pointer = s.pointer
        path = path or output_path("tid", ".csv")
        with Path(path).open("x", encoding="utf-8-sig", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=Record.__annotations__)
            writer.writeheader()
            f.flush()
            self.report(f"CSV  {path}")
            for i in range(plan.rounds):
                wait = plan.wait + i * plan.step
                self.report(f"第 {i+1}/{plan.rounds} 轮   ·   输入 {self.game.char}   ·   等待 {wait} 帧")
                a = self.press("A", "取名键盘", pointer)
                plus = self.press("PLUS", "取名键盘", pointer, timing=(a, 40))
                reference = plus
                selects, seen = [], []
                for _ in range(plan.selects):
                    reference = self.press("MINUS", "结束列", pointer, timing=(reference, 55))
                    selects.append(reference)
                    switched = self.wait_state("切换键盘", 0.7, pointer=pointer)
                    if not 0 < elapsed(switched.vb, reference) < 36:
                        raise StopTest("未能及时核对键盘切换，已停止。")
                    seen.append(switched.vb)
                if seen:
                    self.report(f"已观察到 {len(seen)} 次 SELECT 切换。")
                confirm = self.press("A", "结束列", pointer, timing=(reference, wait))
                after = u32(self.link.read((self.clock, 4)))
                if elapsed(after, confirm) > 120:
                    raise StopTest("确认按键期间帧计数异常。")
                value = self.confirm_result(pointer)
                hit = value == plan.target
                entry = Record(i+1, f"{self.title:016X}", self.game.name, f"{plan.target:05d}",
                               f"{value:05d}", hit, plan.selects, wait, a, plus,
                               " ".join(map(str, selects)), " ".join(map(str, seen)),
                               confirm, after, elapsed(confirm, reference),
                               f"{self.clock:08X}", self.plugin, datetime.now().isoformat(timespec="seconds"))
                writer.writerow(asdict(entry))
                f.flush()
                self.notify(entry)
                self.report(f"第 {i+1} 轮   ·   TID {value:05d}   ·   发送间隔 {entry.wait_observed} 帧")
                if hit or i+1 == plan.rounds:
                    self.report(("目标命中" if hit else "本批完成，未命中") + "。留在名字确认画面，请自行决定是否接受。")
                    return hit
                # Let the text and the Yes/No menu finish before pressing B.
                self.press("B", "名字确认", pointer, timing=(confirm, 280), word=value)
                self.wait_state("取名键盘", 6, pointer=pointer)
                self.pause(0.15)
        return False


def work(mode, *, plan=None, stop=None, report=print, notify=None, connector=get_usb):
    report("正在连接 Switch USB…")
    with connector() as link:
        session = Session(link, stop=stop, report=report, notify=notify)
        if mode == "run":
            return session.run(plan)
        if mode == "test":
            state = session.calibrate()
            if state.stage == "名字确认":
                value = session.confirm_result(state.pointer,expected_name=None)
                if value != state.word:
                    raise StopTest("检测期间确认框读数发生变化，请重新检测。")
                state = Sample(state.vb, value, state.tasks, verified=True)
                gender=f"   ·   {session.confirmed_gender}主角" if session.confirmed_gender else ""
                report(f"主角名 {session.confirmed_name}{gender}   ·   当前 TID {value:05d}")
            report("只读检查完成。未发送手柄按键。")
            return state
        if mode != "watch":
            raise ValueError("未知操作。")
        session.calibrate()
        path = output_path("watch", ".csv")
        report(f"只读观测，按停止键结束  ·  {path}")
        with path.open("x", encoding="utf-8-sig", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(["host_ms","vblank","stage","task0","task2","word_hex","confirmed_tid"])
            begin = last_guard = time.monotonic()
            prev, last = None, -1
            while True:
                now = time.monotonic()
                if now - last_guard > 0.6:
                    session.guard()
                    last_guard = now
                s = session.sample()
                confirmed = f"{s.word:05d}" if (s.stage == "名字确认" and prev and prev.stage == s.stage
                                                  and s.word == prev.word and s.vb != prev.vb) else ""
                writer.writerow([round(1000*(now-begin),2),s.vb,s.stage,f"{s.pointer:08X}",
                                 f"{u32(s.tasks,80):08X}",f"{s.word:04X}",confirmed])
                if prev is None or s.stage != prev.stage or now-last >= 1:
                    report(f"VBlank {s.vb}   ·   {s.stage}" + (f"   ·   取名读数 {confirmed}" if confirmed else ""))
                    last = now
                    f.flush()
                prev = s
                session.pause(0.025)


def main():
    parser = argparse.ArgumentParser(description="火叶 · Switch USB 取名测试")
    parser.add_argument("mode", choices=("test", "watch", "run"))
    parser.add_argument("--tid", type=as_id)
    parser.add_argument("--rounds", type=int, default=1)
    parser.add_argument("--wait", type=int, default=40)
    parser.add_argument("--step", type=int, default=1)
    parser.add_argument("--select", type=int, default=0)
    parser.add_argument("--resume", action="store_true", help="允许从上次单字名确认框按 B 继续，已命中则停留")
    args = parser.parse_args()
    if args.mode == "run" and args.tid is None:
        parser.error("run 需指定 --tid")
    try:
        plan = Plan(args.tid, args.rounds, args.wait, args.step, args.select, args.resume) if args.mode == "run" else None
        result = work(args.mode, plan=plan, report=lambda msg: print(msg, flush=True))
        return 1 if result is False else 0
    except KeyboardInterrupt:
        print("已停止。")
        return 130
    except (StopTest, ValueError, OSError, ImportError) as e:
        print(str(e), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
