# 组件和研究资料

USB 接口使用 [PyUSB 1.3.1](https://github.com/pyusb/pyusb) 和本机已有的 USB 驱动。PyUSB 许可见 licenses/PyUSB.txt。游戏标题、帧和取名读数参考 [Real96/FRLGSwitchSeedFarmer](https://github.com/Real96/FRLGSwitchSeedFarmer)。命令协议参考 [USB-Botbase 2.42](https://github.com/Koi-3088/usb-botbase/tree/v2.42) 及 [sys-botbase-cpp](https://github.com/PokemonAutomation/sys-botbase-cpp)。Windows 包不附带主机插件或 USB 驱动。

程序使用 [mGBA 的 Libretro 核心](https://github.com/libretro/mgba/tree/0756cfb071bf1031b60777cfa02efa360a015c32)，由 mGBA 和 Libretro 贡献者提供。引擎目录中的 Windows x64 DLL 取自 [Libretro Buildbot](https://buildbot.libretro.com/nightly/windows/x86_64/latest/mgba_libretro.dll.zip)，未改动。对应源代码见上述提交，MPL 2.0 文本见 licenses/MPL-2.0.txt。构建标识 0.11-199-0756cfb，DLL SHA-256 为 6cebe2319a5c21ab0ef6591a467dc29e1fac3328503d5c32865df49779d304a4。

Windows 界面使用 [Qt 和 PySide6](https://www.qt.io/qt-for-python) 6.12.0 的独立动态库。许可文本见 licenses/LGPL-3.0-only.txt 与 licenses/GPL-3.0-only.txt。可从 [Qt 源码仓库](https://code.qt.io/cgit/) 获取对应模块的源码。用户可替换兼容的 Qt 动态库，并可为调试这些库的修改进行逆向工程。Python 许可文本见 licenses/Python.txt。可执行文件使用 [PyInstaller](https://pyinstaller.org/en/stable/license.html) 打包。

计时表来自本机模拟器测量。参考了 [ぼんじり的绿宝石 ID 调查记录](https://blog.bzl-web.com/entry/2020/12/06/000000)、[火叶计时与开档流程](https://dokudenpa.hatenablog.jp/entry/FRLGID)、[pret 的火叶取名流程](https://github.com/pret/pokefirered/blob/master/src/naming_screen.c)、[计时和中断逻辑](https://github.com/pret/pokefirered/blob/master/src/main.c)及 [mGBA 状态布局](https://github.com/mgba-emu/mgba/blob/0756cfb071bf1031b60777cfa02efa360a015c32/include/mgba/internal/gba/serialize.h)。这些链接是研究和组件出处。工具不附带 ROM、存档或游戏图像。
