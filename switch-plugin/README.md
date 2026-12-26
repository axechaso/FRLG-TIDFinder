# FRLG-USB 1.0 测试版

单独编译的 Switch 主机端，供火叶 TIDFinder 通过 USB 使用。已完成 Windows 主机上的协议单测与 ARM64 交叉编译。**尚未在 Switch 上运行或验证拔插恢复。** Windows 端的实机记录来自原有的 2.42。

## 试用与还原

1. 先保留现有插件和设置。只复制本包中的 atmosphere 文件夹，目录 ID 是 `420000000000F1D0`。如果已有同名目录，请先停止安装并核对来源。包内没有开机启动标记。
2. 在 Hekate Toolbox 中先关掉原 sys-BotBase，停止其他使用 USB 数据接口的主机工具，再手动开启 FRLG-USB。两个插件不能同时使用同一 USB 接口。本模块只对 TIDFinder 的命令子集提供服务，需要用 SeedFarmer 时请切回原插件。
3. 用 TIDFinder 的“只读检测”核对版本显示为 FRLG-USB 1.0。先验证读数，再试单轮。连接中断后停止当前轮，重新识别并检查状态。先在只读观测时验证拔插、休眠和唤醒。若未识别，关闭 FRLG-USB 再打开旧插件。

## 设计

只使用 USB，不开网络服务，不访问 SD 卡，不提供游戏内存写入。识别日英火红、叶绿。只读 TID、游戏时钟和按键、取名任务及当前主角名的前两个字节。定义了 A、B、+、−、方向下和固定软复位组合，未实现通用脚本或截图命令。

使用 libnx 异步 USB API。空闲时允许等待新的命令。命令体和结果回传分段各自限时 900 ms，收发错误后丢弃当前包，松开手柄，重建 USB 接口。正常按键延续约 50 ms，软复位组合约 120 ms，空闲 5 秒自动解除虚拟手柄。每次读取后立即关闭调试句柄，不在等待 USB 时占用游戏。测试版无法处理所有底层驱动故障。

## 构建

使用 devkitA64 GCC 16.1、libnx 4.12.0、switch-tools 1.13.1 和 Python 3，设置 DEVKITPRO 后执行 `python build.py`。输出在 out/FRLG-USB-test.zip。使用 MSVC 的开发者终端运行下面的测试。第二组以模拟时钟和 USB 事件检查超时、断开、短传输、空闲时松键和恢复收包。libnx 许可附在 LICENSE-libnx.txt 中。

```powershell
cl /std:c17 /W4 /WX test_protocol.c
.\test_protocol.exe
cl /std:c17 /W4 /WX test_transfer.c
.\test_transfer.exe
```

参考 [libnx](https://github.com/switchbrew/libnx/tree/v4.12.0)、[USB-Botbase](https://github.com/Koi-3088/usb-botbase/tree/v2.42) 命令格式和 [Real96](https://github.com/Real96/FRLGSwitchSeedFarmer) 的游戏地址。
