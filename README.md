<p align="center">
  <img src="docs/screenshots/raven.png" width="112" alt="RAVEN 渡鸦标识">
</p>

<h1 align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="raven/assets/raven-logo.png">
    <img src="docs/screenshots/wordmark.png" width="244" alt="RAVEN 渡鸦">
  </picture>
</h1>

<p align="center">
  《猎杀：对决 1896》非官方桌面助手，支持离线查资料、对比弹药伤害、标记地图与叠加游戏图注。<br>
  Windows 10 / 11 · 64 位 · 0.1.0b2
</p>

<p align="center">
  <a href="https://github.com/fuscher/raven/releases"><strong>下载发行版</strong></a> ·
  <a href="#快速开始">快速开始</a> ·
  <a href="docs/guide.md">使用指南</a> ·
  <a href="docs/release.md">构建与发布</a> ·
  <a href="https://github.com/fuscher/raven/issues">反馈问题</a>
</p>

![在资料库中搜索 Mosin，查看短柄型步枪的躯干伤害曲线与各弹种的距离数据](docs/screenshots/falloff.png)

## 主要功能

- **离线资料库**：收录武器、弹药、装备、目标、特质、基础机制与塔罗牌中文资料，支持中英文搜索、筛选和收藏。
- **伤害数据**：武器参数表、弹种切换与 0–100 米躯干伤害衰减曲线。
- **互动地图**：静水河口、劳森三角洲、德萨莱和玛门峡谷四张地图，可缓存底图、开关图层并保存个人标记。
- **悬浮图层**：在游戏画面上叠加地图图注，支持编辑、锁定、临时标点与实验性同键识别。

## 快速开始

1. **下载 Hunt 版。** 在 [Releases](https://github.com/fuscher/raven/releases) 下载最新的 Windows 64 位便携包（ZIP）。Qt 源码包仅供开发者使用，运行程序无需下载。
2. **解压运行。** 发行包未签名，Windows 可能提示未知发布者或 SmartScreen 警告。请先核对发布页列出的 SHA-256，可在 PowerShell 中运行 `Get-FileHash .\RAVEN-*.zip -Algorithm SHA256`；再将 ZIP 完整解压到独立文件夹，运行其中的 `RAVEN.exe`。无需安装 Python。若提示缺少 VCRUNTIME140 或 MSVCP140，请按随包[启动帮助](packaging/启动帮助.txt)安装或更新[微软官方 VC++ v14 x64 运行库](https://aka.ms/vc14/vc_redist.x64.exe)。
3. **启用游戏内悬浮图注。** 打开「设置 → 快捷键 → 地图悬浮层」，把「显示 / 隐藏」改为游戏实际使用的地图快捷键（默认 `Tab`，常见如 `M`）；该键需为单键，并确认「地图识别 → 后台自动识别游戏地图」已勾选。缓存目标地图后，在游戏内按此键即可显示对应图注。

中文资料随程序提供，首次启动即可离线查询。默认会在后台补齐 Wiki 英文简介（只请求固定页面名，不上传查询、收藏或个人标记），可在「设置 → 离线资料」关闭。牌面、图标、目标与武器图像以及 Wiki 地图底图不随包分发，需在界面中手动点击缓存。

## 界面预览

以下为当前版本实际界面，点击可查看原图。

| [武器参数](docs/screenshots/library.png) | [快捷键设置](docs/screenshots/settings.png) |
| :---: | :---: |
| [![中英文名称、伤害、射速和初速](docs/screenshots/library.png)](docs/screenshots/library.png) | [![地图悬浮层、临时标记快捷键与地图识别选项](docs/screenshots/settings.png)](docs/screenshots/settings.png) |

## 地图与快捷键

在「地图」选择静水河口、劳森三角洲、德萨莱或玛门峡谷，点击「缓存地图」。每张地图只需单独缓存一次，之后可离线搜索据点、开关撤离点/补给点等图层，或用「添加标记」保存自己的路线点位。

可用以下默认快捷键操作悬浮图层与临时标点，均可在「设置 → 快捷键」重新绑定。

| 默认快捷键 | 操作 |
| --- | --- |
| `Tab` | 显示或隐藏当前地图的悬浮图层 |
| `Ctrl+Shift+F10` | 进入编辑模式，调整位置和覆盖范围 |
| `Mouse X2` | 在光标处添加临时编号标点 |
| `Mouse X1` | 移除光标附近最近的临时标点 |
| `J` | 清空当前地图的临时标点 |

**临时标点**仅在悬浮层显示时可用，按地图分别保留，退出程序后清除。临时标点不会自动保存，也不会自动转为个人标记；需要下次继续使用的点位，请到「地图」页用「添加标记」另存为**个人标记**。

> [!NOTE]
> 默认显示快捷键为 `Tab`，与游戏内地图键一致时可直接触发实验性[同键识别](docs/guide.md#同键识别与诊断)；也可改为 `M` 等单键，改为组合键或 F 键则退回手动显示。识别开启后，渡鸦会在游戏位于前台且鼠标与游戏位于同一屏幕时采样屏幕局部，不保存或上传采样画面。在线使用前请确认游戏方规则，项目尚未确认实机兼容性或获得游戏方许可。

## 更新与个人数据

- **旧单文件版迁移**　退出旧版后将 Hunt ZIP 完整解压到新的独立文件夹，运行新目录的 `RAVEN.exe`。设置和缓存继续使用。请勿覆盖旧目录或删除其中的个人文件。
- **更新**　在「设置 → 常规 → 关于」检查更新。0.1.0b2 起的猎杀便携版仅更新清单内的程序文件。详见[更新与回滚](docs/guide.md#检查更新与自动更新)。
- **备份**：收藏、个人标记、手动译文、窗口状态和各项设置保存在 `%LOCALAPPDATA%\RAVEN\preferences.json`。卸载或重装前请先备份该文件；默认缓存位于同目录的 `wiki\`，如改过缓存目录请一并管理。「设置 → 中文资料」中的导出功能仅备份手动修改的译文。
- **清理**：在「设置 → 离线资料」管理下载缓存。「设置 → 常规 → 关于 → 卸载渡鸦…」可选择清理离线缓存和个人设置；目录版不会删除程序文件夹，退出后请自行移除。清理前请先备份个人文件。

## 从源码运行

在 Windows 上安装 Python 3.12（已验证版本为 3.12.10；`pyproject.toml` 要求 3.12 及以上），然后执行：

```powershell
git clone https://github.com/fuscher/raven.git
cd raven
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m raven
```

运行离线测试用 `.\.venv\Scripts\python.exe -m unittest discover -s tests -v`。打包命令和更新清单见[构建与发布](docs/release.md)。

## 资料来源与许可

代码采用 [Apache-2.0](LICENSE)。[Hunt Wiki](https://huntshowdown.wiki.gg/) 文字及节译按 [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/) 共享，另有标注的内容除外。游戏图片和底图按需缓存。

[资料署名](ATTRIBUTION.md) · [逐条来源](licenses/Wiki-Sources.txt) · [第三方开源许可](THIRD_PARTY_NOTICES.md)
