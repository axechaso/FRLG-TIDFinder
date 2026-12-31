# 火叶 TID 自动化测试版 · 独立实现资料

交给 [auto-poke-rng](https://github.com/XiaoyuBook/auto-poke-rng) 从头实现。这个目录只提供规格、数据、观测和验收用例。没有测试台源码、构建文件、可执行文件或可导入的宏。只取本目录即可。数据截至 2026-12-31。

**先解决启动和选人，再测命中率。** 日版叶绿最新两次“未确认标题”的末帧都在 Switch 用户选择页，实际焦点都在第二格。日志中“已按 A”无法证明选人成功。请先用 [启动故障样本](hardware/README.md) 验证这个分支。

| 要做的工作 | 资料 | 首个可复核结果 |
|---|---|---|
| 定义可直接跑的中文版 | [交付要求与验收](ACCEPTANCE.md) | 四个版本均能自动连续跑，未命中自动重开，命中保留现场 |
| 对齐计时和换页 | [按键与设备](vectors/README.md) · [12 组输入](vectors/bench.tsv) · [逐键时间](vectors/planned.tsv) | 同名 Alaxe，美版换页 1 次，日版 2 次，额外次数均为 0 |
| 实现搜索、预测、反查 | [数值表和算例](models/README.md) · [四版本回算](vectors/3gen.tsv) | 用日版叶绿 2116 / 2433 得到预测 00015 |
| 识别位置和读卡 | [32 个区域、识别特征和对照分数](vision/README.md) | 日版 00115 保留前导零，目标 00015 判未中 |
| 对比历史结果 | [批次与误差](hardware/README.md) · [15 组概览](hardware/series.tsv) | 区分启动失败、漏按、偏帧、帧内残差与识别错误 |
| 核对完整性 | [SHA-256 清单](SHA256SUMS) | 清单覆盖本目录除清单自身外的每个文件 |

## 适用范围

- Switch 1、Switch 2，各自支持火红美版、叶绿美版、火红日版、叶绿日版。基线为已有存档、快速文字、MONO、HELP、60 FPS。游戏内以新游戏开始，不写存档。重开会丢失未保存进度。
- 优先用手柄板和采集卡，兼容 CH552、CH32。无需桌面 NX 或主机插件参与正常执行。插件只用于有条件时的独立诊断。不同设备、语言和执行器分别校准。
- 资料包含旧伊机控、NX 原宏实跑与本地测试台三类结果。美版火红有较多历史数据。NS2 美版叶绿有旧样本。日版叶绿有中断后续跑读卡和启动失败样本。日版火红只提供离线样例。四版本均未完成统一条件实机验收。
- 所有 TSV 为 UTF-8、制表符分隔，首行为字段名。TID 按五位十进制文本导入，种子按四位十六进制文本导入。数值模型内的 TID 和种子用十进制整数。NA、空字段和 null 表示未测或不适用。严格区分 00000 和缺失值。表内旧批号只用于关联，不是本机文件路径。

## 来源与边界

实机数据为本地实验整理。去掉了账号截图、设备实例信息、绝对路径、原始内存和原始日志。已有事件、分数和数值表可以用于独立复算，原图识别和实机效率需重新测量。第三方软件请按作者许可从原出处取得。

- [协测讨论 #17](https://github.com/XiaoyuBook/auto-poke-rng/issues/17)、[逐帧模型 #133](https://github.com/XiaoyuBook/auto-poke-rng/issues/133)、[换 Seed 实测 #3](https://github.com/axechaso/FRLG-TIDFinder/issues/3)。
- [3genTidSearch 与 NX 的作者说明](https://dokudenpa.hatenablog.jp/entry/FRLGID)、[原作者发布目录](https://drive.google.com/drive/folders/1ysRYDh8c1qgIgbx9VgdQ8c9hI76hmpj0)。本次复算的 3genTidSearch 文件 SHA-256 为 F9864751DC572884305C1B4D3492530E7D7F9C6964E92FAB046CE2E1C16DAF29。只提供观测结果与对照，不包含原软件及其内部资源。
- [NX Macro Controller](https://blog.bzl-web.com/entry/2090/11/11/000000) 2.13、奈都的 [v1.18](https://drive.google.com/file/d/1iMMdv5ssMeBWRusV_7ZYPHdzpXwGfNcH/view) 和 [v1.19](https://drive.google.com/file/d/13rBDRNExPSEua6WtZRMijOOP21ph9dvr/view) 仅作历史对照。未附载入文件、程序、界面、宏及其素材。
- [Xenon-Hacks/XORnado](https://github.com/Xenon-Hacks/XORnado) v1.0.1 标题数据沿用 [MIT 许可](models/title/LICENSE)。本目录不改变原项目或第三方材料的许可。
