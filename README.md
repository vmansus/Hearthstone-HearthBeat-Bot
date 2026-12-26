# HearthBeat Bot

Hearthstone 自动对战助手：读取炉石盒子推荐，提供后台操作、卡组战绩和段位统计。HearthBeat 将 Hearthstone 与 heartbeat、beat 的含义结合。Windows x64，当前为实验性预发布版本。

**Use it at your own risk.** 自动化可能触及游戏或平台规则，并带来账号处罚、误操作、掉分、客户端崩溃及数据丢失等风险；本项目不保证可用性或账号安全。请自行了解并遵守适用规则，自行承担使用后果。项目与 Blizzard、网易及炉石盒子没有官方隶属或合作关系。

## 下载和使用

在 [Releases](https://github.com/vmansus/Hearthstone-HearthBeat-Bot/releases) 下载最新的 `HearthBeat-Bot-版本号.exe`，无需另装 Python、DLL 或 OCR 模型。预发布包尚未签名，也未完成多台全新电脑验证。

1. 关闭旧控制程序，打开炉石传说和网易炉石盒子，并开启盒子推荐。
2. 运行 EXE，在“客户端与定时”确认炉石路径、卡组名称和模式。同名卡组选择首先匹配的一套。
3. 在“自动对战”选择盒子通讯直读或 OCR，保存配置后点击开始。建议先用休闲模式验证。
4. “本局后停止”等待结算后停止；“立即停止”请求停止当前自动任务。关闭主窗口会清理所属后台任务，保留游戏。

“自然操作”中的表情可配置每局上限（1–50 次，默认 5 次）、最短发送间隔（5–600 秒，默认 30 秒），与查看手牌等闲置动作频率分开。可单独开启“回应对手表情”，选择跟随对手或固定表情，设置 1–15 秒回应延迟（默认 3 秒）。主动与回应共用上限和间隔，仍受游戏自身冷却限制；只在对手回合安全空闲时发送，过期回应跳过，不打断我方出牌。开局/结束表情仍单独配置。关闭自然操作总开关后不额外请求界面快照或发送输入。

RC8 起可在“程序更新”检查和后台下载新版，或勾选“自动下载，并在本局结束后切换新版”后保存配置。默认只检查和提示，不自动安装；可配置是否接收测试版。更新器验证 GitHub 资产 SHA-256 和构建清单，完成展开及独立桌面界面自检后，等待旧 Worker 正常退出，再切换控制窗口并恢复原客户端。保存后的配置和历史战绩保留；手动停止、定时已截止或原客户端已退出时，不自动续局。RC10 起按文件 SHA-256 比较，仅通过 HTTP Range 下载变化文件的压缩内容；未变化的运行库和 OCR 模型从当前版本复制复用，不重复下载。新版本在独立目录准备，不改动运行中的文件。索引、范围响应、文件校验或新版自检失败时，自动回退整包更新；整包也失败时继续使用旧版。界面日志会报告实际下载与本地复用的文件数和字节数。RC6 等没有内置更新器的旧版本，需要先手动升级一次；RC8/RC9 的旧更新器首次升到 RC10 仍会下载一次整包，之后使用真正的文件增量更新；原启动文件保留的整包桥接入口会跟随增量安装的新版本。

不需要 GitHub 令牌。匿名 API 限流或连接失败时，更新检查改用官方 Release 订阅源及发布清单；该备用通道读取 RC8 起提供的文件大小与 SHA-256，仍限制下载来源和大小并验证文件。

仅支持构筑：标准排位、狂野排位和休闲；不提供酒馆战棋运行入口。操作绑定配置的客户端路径及 PID，设计为后台输入。实际兼容性仍取决于客户端、盒子版本与 Windows 环境。

个人配置位于 `%LOCALAPPDATA%/EmberArk/ui_config.json`，战绩为同目录的 `statistics.sqlite3`，日志在 `logs/`。`EmberArk` 是保留旧数据的内部目录名。模型随 EXE 附带，资源展开至该目录的 `packages/<版本-哈希>/`。源码和默认发行包不包含开发者的配置、账号、日志或固定用户目录。

## 单 EXE 发行方式

RC16 起，采集器遇到明确的 Frida 辅助文件替换冲突时，只将系统临时目录内对应的缓存改名保留一次，再重新连接，不结束游戏、盒子或已有辅助进程。同一缓存已有 `.hearthbeat-recovery` 备份时不会再次恢复，也不自动删除备份。连接失败按 1、2、4、8、16 秒退避，连续六次失败后暂停重试；磁盘空间不足或缓存无法恢复时立即暂停，避免持续生成临时文件。运行日志会显示失败原因、重试间隔或暂停后的处理提示。环境修复后重新启动自动任务即可重试；暂停的是采集连接重试，不会主动关闭当前游戏。备份可能包含仍在使用的辅助文件，清理前应先结束相关任务。

最终用户只需一个 `HearthBeat-Bot-版本号.exe`。首次运行会自动展开内置依赖和 OCR 模型，配置与战绩保存在用户数据目录。它仍需要本机已安装炉石传说，并在盒子中开启推荐功能。不会自动开始对局。

官方发行物只由 GitHub Actions 构建。开发分支先提交 PR，通过提交规范、Windows 测试和完整 EXE 构建后，人工 Squash 合并 `main`；随后自动重建并发布对应版本的 Release。Actions → **CI and Release** → **Run workflow** 可单独生成验证过的构建产物，不会发布。规则及构建说明见 [docs/RELEASING.md](docs/RELEASING.md)。

## 源码开发

要求 Windows、Python 3.12。先安装依赖并显式下载卡牌元数据：

```powershell
py -3.12 -m venv .venv
.venv/Scripts/python.exe -m pip install -r requirements-dev.txt
.venv/Scripts/python.exe tools/fetch_cards.py
.venv/Scripts/python.exe -X utf8 -m unittest discover -s tests
.venv/Scripts/python.exe tools/verify_source_release.py
```

源码单元测试不连接游戏；需要编译产物的完整性检查单独启用。依赖已进行忽略现有安装的解析检查；这不等于在全新电脑上完成安装和实战验证。CI 配置随源码提供。

## 本地开发检查（不作为官方发行物）

要求 .NET SDK。组件默认使用本项目仅供编译的接口声明，不需要本机游戏目录；这些参考 DLL 不会放进发行包。ABI 检查保证所用声明与记录的客户端接口一致，客户端更新后的实际兼容性仍需验证。

```powershell
./tools/build_emberark.ps1
$env:EMBERARK_VERIFY_NATIVE = '1'
.venv/Scripts/python.exe -X utf8 -m unittest tests.test_packaged_native_references
```

默认构建隔离客户端输入需要的本项目组件。`-NativeDir` 仅用于自行提供旧 MESSAGE 组件的兼容场景；单 EXE 发布候选包不携带这些外部 DLL。运行时需自行启动盒子并开启推荐功能。

输出 `dist-emberark/EmberArk/EmberArk.exe`。程序绑定指定安装路径和客户端 PID，配置对战模式、卡组及推荐来源后启动。起止时间相同表示全天。统计与运行日志保存在 `%LOCALAPPDATA%/EmberArk`。

## 验证边界

当前支持范围与未验证项见 [docs/support-status.md](docs/support-status.md)。最近的地标恢复和续局超时修复仅有回归测试，仍需对应实战验证。源码中保留部分历史实验模块，不代表它们属于支持功能。自动操作可能因客户端、盒子接口变化或动画状态而暂不可执行。

协议记录解析、事件状态归约与卡牌名称索引已按新接口实现；实体类、快照投影和自动化协调器仍在逐步重构。这份源码预览不代表全部模块已完成替换。

## 源码导出

```powershell
.venv/Scripts/python.exe tools/export_source.py opensource/HearthBeat-Bot-source.zip
```

导出使用显式清单，不包含个人配置、日志、数据库、模型缓存、游戏程序集及外部二进制。测试夹具随源码提供；`cards.json` 由使用者在设置阶段下载。构建会自动扫描个人路径、密钥模式、编译缓存和发行内容；检查详情见 [docs/PUBLICATION.md](docs/PUBLICATION.md)。这些检查不能证明软件零缺陷或百分之百没有风险。

开发约定见 [CONTRIBUTING.md](CONTRIBUTING.md)，安全报告见 [SECURITY.md](SECURITY.md)，依赖边界见 [docs/dependency-provenance.md](docs/dependency-provenance.md)。已有代码来源见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)，许可文本见 [LICENSE](LICENSE)。

### Startup diagnostics (RC11+)

启动就绪检测使用独立的只读场景查询，不再要求完整的牌局、段位或对战选项数据。查询超时会重建连接并有限切换主线程订阅；不会绕过可操作状态检查或仅延长等待时间。界面区分查找进程、等待场景、读取失败和就绪确认。每次启动的异常类型、堆栈和最近场景保存到用户数据目录 `logs/startup-*.jsonl`，重复错误限频记录。直接运行内部发行版 EXE 也读取同一用户配置目录。

RC11 同时修复奖励关闭回调期间“下一张奖励已可见、展示标志却为 false”导致漏关后续奖励的情况。只处理结算或菜单中的唯一、稳定、非选择型奖励页；保留动画、观战和对局内输入保护。结算停滞与真实断线分别报告；未确认的点击不会冒充成功。自动回归验证不等同于新客户端上的完整实战保证。

### Fixed launch entry (RC12+)

首次运行下载的发行版后，会在 `%LOCALAPPDATA%/EmberArk/HearthBeat-Bot.exe` 建立一个独立的小启动器，并建立桌面与开始菜单的 **HearthBeat Bot** 快捷方式。以后使用这个固定入口即可；它不带版本号，会选择已经安装且校验通过的运行版本。安装完成后，可以删除下载目录里的发行包，不需要去 `packages` 版本缓存里找 EXE。

完整安装和程序内增量升级都会维护此入口；启动器本身随增量包提供，不必为了创建入口另下一个整包。普通更新不会重建用户已调整或删除的快捷方式；仅首次安装或点击“程序更新 → 修复启动入口”时创建。配置和战绩仍使用原用户数据目录。重复打开固定入口只唤回已有控制窗口，不启动第二个 Worker。入口被占用时保留原文件，不强杀进程。被替换的启动器与快捷方式在用户数据目录 `entry` 下保留备份。
