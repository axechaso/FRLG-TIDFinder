"""Read-only, headless mGBA measurements. No .sav or system BIOS is opened."""
from __future__ import annotations

import ctypes as ct
import hashlib
from pathlib import Path
import struct
from threading import Lock
import zipfile


ROOT = Path(__file__).resolve().parent
DLL = ROOT / "engine" / "mgba_libretro.dll"
CORE_HASH = "6cebe2319a5c21ab0ef6591a467dc29e1fac3328503d5c32865df49779d304a4"
CORE_BUILD = "0.11-199-0756cfb"
_CORE_LOCK = Lock()
A, START = 1 << 8, 1 << 3
GAMES = {
    "fr": ("火红 · 日版 1.0", "04139887b6cd8f53269aca098295b006ddba6cfe"),
    "lg": ("叶绿 · 日版 1.0", "5946f1b59e8d71cc61249661464d864185c92a5f"),
    "us": ("火红 · 美版 1.1", "dd5945db9b930750cb39d00c84da8571feebf417"),
}


def read_rom(path, game):
    """Only accept the exact revision the frame table was built for."""
    p = Path(path)
    size = 16 * 1024 * 1024
    if not p.is_file():
        raise ValueError("请为这个版本选择本地 .gba 或 .zip 文件。")
    if p.suffix.lower() == ".zip":
        with zipfile.ZipFile(p) as z:
            for item in z.infolist():
                if item.file_size == size and item.filename.lower().endswith(".gba"):
                    data = z.read(item)
                    if hashlib.sha1(data).hexdigest() == GAMES[game][1]:
                        return data
    elif p.stat().st_size == size:
        data = p.read_bytes()
        if hashlib.sha1(data).hexdigest() == GAMES[game][1]:
            return data
    raise ValueError(f"游戏文件和{GAMES[game][0]}的校验值不符。请切换版本或重新选文件。")


class _Game(ct.Structure):
    _fields_ = [("path", ct.c_char_p), ("data", ct.c_char_p),
                ("size", ct.c_size_t), ("meta", ct.c_char_p)]


class _Info(ct.Structure):
    _fields_ = [("name", ct.c_char_p), ("version", ct.c_char_p),
                ("extensions", ct.c_char_p), ("fullpath", ct.c_bool), ("extract", ct.c_bool)]


def u16(s, offset):
    return struct.unpack_from("<H", s, offset)[0]


def u32(s, offset):
    return struct.unpack_from("<I", s, offset)[0]


def timer_origin(s):
    # mGBA serializes Timer 1's last update relative to the current cycle.
    # Subtract its counter at that update, even if an overflow has occurred.
    if s[0x506] != 0x80 or u16(s, 0x214):
        raise RuntimeError("取名计时器没有按预期启动。")
    return (u32(s, 0x0C) + u32(s, 0x218) - u16(s, 0x504)) & 0xffff


def trainer_id(s):
    # gTrainerId in EWRAM at 0x02020000 in the three supported revisions.
    if s[0x506]:
        raise RuntimeError("尚未退出取名画面，不能读取 TID。")
    return u16(s, 0x41000)


def naming_phase(s, english):
    """Identify the 8-frame delay at F1 + 131 on this exact naming route."""
    value = u16(s, 0x41000 + (0xA20 if english else 0x914))
    check = u16(s, 0x41000 + (0x802 if english else 0x77E))
    if check != value + 1 or value not in ((1, 2) if english else (0, 1)):
        raise RuntimeError("取名时的计数值异常，请核对版本和按键路线。")
    return 4 + value


def active_tid(s, english, player=None, gender="male"):
    # mGBA state layout: IWRAM starts at 0x19000 and EWRAM at 0x21000.
    # Locate the current SaveBlock2 via gSaveBlock2Ptr. Old copies in EWRAM
    # can have the same player name, particularly for the public ID 00000.
    pointer = u32(s, 0x19000 + (0x500C if english else 0x504C))
    if not 0x02024000 <= pointer < 0x02025200 or pointer % 4:
        raise RuntimeError("新档位置无效，本次未通过复验。")
    base = 0x21000 + pointer - 0x02000000
    name = b"\xbb" + b"\xff" * 7 if english else b"\x01" + b"\xff" * 5 + b"\0\0"
    if player is not None or gender!="male":
        if not english:raise ValueError("自定义名字和性别目前只支持英文火红。")
        from experiments.switch_name import encode,gender_byte
        name=encode(player if player is not None else "A").ljust(8,b"\xff")
        expected=name+bytes((gender_byte(gender),0))
    else:expected=name+b"\0\0"
    if s[base:base+10] != expected:
        raise RuntimeError("新档主角和取名路线不一致。")
    return u16(s, base + 10)


class Emulator:
    """Libretro has one global core per process. Use one instance at a time."""
    def __init__(self, game, path, *, render=False):
        self.game = game
        self.english = game == "us"
        self.rom = read_rom(path, game)
        self.render = render

    def _start(self):
        if hashlib.sha256(DLL.read_bytes()).hexdigest() != CORE_HASH:
            raise RuntimeError("mGBA 核心校验失败，请恢复随工具提供的版本。")
        d = self.dll = ct.CDLL(str(DLL))
        info = _Info()
        d.retro_get_system_info(ct.byref(info))
        if info.version.decode() != CORE_BUILD or info.fullpath:
            raise RuntimeError("此核心与计时表不兼容。")
        self.callbacks = []
        self.keys = 0

        def hook(name, fn, result, *args):
            cb = ct.CFUNCTYPE(result, *args)(fn)
            self.callbacks.append(cb)
            getattr(d, "retro_set_" + name)(cb)

        ptr, ui, size = ct.c_void_p, ct.c_uint, ct.c_size_t
        hook("environment", self._env, ct.c_bool, ui, ptr)
        hook("video_refresh", lambda *_: None, None, ptr, ui, ui, size)
        hook("audio_sample", lambda *_: None, None, ct.c_int16, ct.c_int16)
        hook("audio_sample_batch", lambda _, n: n, size, ptr, size)
        hook("input_poll", lambda: None, None)
        hook("input_state", lambda p, d, i, b: int(b < 16 and bool(self.keys & (1 << b))),
             ct.c_int16, ui, ui, ui, ui)
        d.retro_init()
        self.loaded = False
        d.retro_load_game.restype = ct.c_bool
        d.retro_serialize_size.restype = size
        d.retro_serialize.argtypes = d.retro_unserialize.argtypes = [ptr, size]
        d.retro_serialize.restype = d.retro_unserialize.restype = ct.c_bool
        self.run = d.retro_run
        self.run.restype = None
        try:
            self._load()
        except Exception:
            self.close()
            raise

    def _load(self):
        spec = _Game(b"memory.gba", self.rom, len(self.rom), None)
        self.loaded = self.dll.retro_load_game(ct.byref(spec))
        if not self.loaded:
            raise RuntimeError("mGBA 无法载入游戏。")
        self.size = self.dll.retro_serialize_size()
        if not 0x61000 <= self.size <= 0x100000:
            raise RuntimeError("核心存档布局不兼容。")
        self.buf = ct.create_string_buffer(self.size)
        self.keys = 0

    def _env(self, command, data):
        if command == 15 and not self.render:  # GET_VARIABLE, skip video only
            var = ct.cast(data, ct.POINTER(ct.c_char_p))
            if var[0] == b"mgba_frameskip":
                var[1] = b"10000"
                return True
        return command == 10  # SET_PIXEL_FORMAT

    def __enter__(self):
        if not _CORE_LOCK.acquire(blocking=False):
            raise RuntimeError("模拟器正在验证另一条路线。")
        try:
            self._start()
        except BaseException:
            _CORE_LOCK.release()
            raise
        return self

    def __exit__(self, *exc):
        try:
            self.close()
        finally:
            _CORE_LOCK.release()

    def close(self):
        if self.loaded:
            self.dll.retro_unload_game()
            self.loaded = False
        self.dll.retro_deinit()
        self.callbacks.clear()

    def step(self, frames=1, key=0):
        if frames < 0:
            raise ValueError("按键间隔过短。")
        self.keys = key
        for _ in range(frames):
            self.run()

    def pulses(self, count):
        for _ in range(count):
            self.step(key=A)
            self.step(9)

    def state(self):
        if not self.dll.retro_serialize(self.buf, self.size):
            raise RuntimeError("无法读取模拟器状态。")
        s = self.buf.raw
        if u32(s, 0) != 0x0100000B or s[0x1C:0x20] != self.rom[0xAC:0xB0]:
            raise RuntimeError("模拟器版本或游戏标识不匹配。")
        return s

    def restore(self, s):
        if len(s) != self.size or not self.dll.retro_unserialize(s, self.size):
            raise RuntimeError("无法恢复内存快照。")

    def boot(self,gender="male"):
        # Presses use zero-based frame indices. The last intro page is frame 972.
        self.step(180)
        for _ in range(13):
            self.step(key=A)
            self.step(59)
        self.step(12)
        if gender=="male":
            self.pulses(216 if self.english else 158)
        elif gender=="female" and self.english:
            self.pulses(197)
            if u32(self.state(),0x1E090)!=0x0813001D:
                raise RuntimeError("未到达英文火红的性别菜单。")
            self.step(1,1<<5)
            self.step(9)
            self.pulses(18)
        else:raise ValueError("该版本尚不支持指定性别。")
        self.step(60)
        return 2220 if self.english else 1640

    def begin_name(self):
        self.step(key=A)
        self.step(34)
        return timer_origin(self.state())

    def type_name(self):
        self.step(55)
        self.step(key=A)
        self.step(39)
        self.step(key=START)

    def confirm_name(self):
        self.step(key=A)
        self.step(24)
        return trainer_id(self.state())

    def evaluate(self, f2):
        origin = self.begin_name()
        self.type_name()
        self.step(f2 - 131)
        return self.confirm_name(), origin

    def finish(self, tid, stop=lambda: False, *, player=None, gender="male"):
        """Only inspect the public ID in the new player record after naming."""
        # Keep the remaining dialogue path identical for all TIDs.
        count = 88 if self.english else 68
        self.pulses(count)
        if stop():
            return None
        self.step(1100 - 25 - count * 10)
        self.pulses(85 if self.english else 57)
        self.step(260)
        final = active_tid(self.state(), self.english, player, gender)
        if final != tid:
            raise RuntimeError(f"新档 TID {final:05d} 与取名结果 {tid:05d} 不一致。")
        return final
