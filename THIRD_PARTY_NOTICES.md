# 第三方来源

## HSLegendArriver

来源：https://github.com/piratedota/HSLegendArriver

对照基线：`1d970b99a9fb1dbd1055cc1c73628658ac9165dd`。

本项目仍包含其实体模型、策略、自动化协调及兼容输入相关代码和修改。协议记录解析、事件状态归约与卡牌名称索引已改为新的模块实现，仍通过兼容接口接入。以下为该版本的完整 MIT 许可，保留上游原有的版权占位行。

```text
Copyright <YEAR> <COPYRIGHT HOLDER>

Permission is hereby granted, free of charge, to any person
obtaining a copy of this software and associated documentation
files (the "Software"), to deal in the Software without
restriction, including without limitation the rights to use,
copy, modify, merge, publish, distribute, sublicense, and/or
sell copies of the Software, and to permit persons to whom the
Software is furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be
included in all copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND,
EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF
MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT.
IN NO EVENT SHALL THE AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY
CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT,
TORT OR OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION WITH THE
SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE.
```

## Hearthstone-Script 原生输入依赖

来源：https://github.com/xjw580/Hearthstone-Script

本地 MESSAGE 适配器加载用户提供的原生组件。公开源码导出不包含 `csystem.dll`、`hs.dll`、`interception.dll`、`inject-util.exe` 或其安装包。不得将“不包含源码”误解为无需核对二进制依赖的分发许可；在许可与发布条件核实完成前，不将这些文件放入公开发行物。

本适配器不启用原生组件中的反作弊相关接口。

## 卡牌与游戏数据

`cards.json` 使用 HearthstoneJSON 元数据（https://hearthstonejson.com/）。游戏名称、卡牌文本、图片与其他资产归各自权利人所有。公开源码导出默认不包含卡牌图片和本地游戏资产。

## Python 依赖

第三方 Python 包遵循各自许可，依赖清单见 `requirements.txt`。二进制包中 `third-party-licenses/` 包含从已安装分发中收集的许可文本与版本清单，Python 运行时附带其许可文本。该清单不改变第三方许可，也不承诺对所有用途的法律适用性。

- PaddleOCR / PaddlePaddle：Apache-2.0；随包提供 OCR 权重与依赖许可文本。来源：https://github.com/PaddlePaddle/PaddleOCR 和 https://github.com/PaddlePaddle/Paddle 。
- Frida：wxWindows Library Licence 3.1；原文及二进制使用例外随包保留。来源：https://github.com/frida/frida/blob/main/COPYING 。未修改其二进制依赖。
- PyInstaller：GPL 与构建程序分发例外，部分文件 Apache-2.0；具体见 https://pyinstaller.org/en/stable/license.html 。构建工具的例外不替代其他依赖的许可。

## 项目标志

`assets/hearthbeat.svg` 及由其几何数据生成的 PNG/ICO 为本项目原创炉火/心跳图形，随项目 MIT 许可发布。它们不是炉石传说官方标志。

## Local AI (v0.5.0)

The optional simulator process uses [HearthMagician](https://github.com/RitianLuo/HearthMagician/tree/f3bb11d8887804ed30da43cd916811cb3b21f1dc), derived from HearthPilot, and FasterStone. The simulator and linked adapter are distributed under GNU AGPL v3. See the packaged HearthMagician-LICENSE, NOTICE, fasterstone-NOTICE and fasterstone-LICENSES. The desktop communicates with this separate process over standard input/output.

The v0.5.0 changes add a public-state adapter, local inference protocol, action validation and end-turn reconsideration. Corresponding source and build steps are in the release source archive, including tools/NativeDecision.cs, tools/stage_native_engine.py and tools/provision_ai.py. The [ema1301 checkpoint](https://github.com/RitianLuo/HearthMagician/releases/tag/ladder-37.2.2) is verified separately. Python, PyTorch, NumPy and their dependencies retain their own licenses in the local_ai directory.
