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
  Windows 10 / 11 · 64 位 · 0.2.0 Beta 1
</p>

<p align="center">
  <a href="https://github.com/fuscher/raven/releases/download/v0.2.0b1-hunt/RAVEN-0.2.0b1-Setup.exe"><strong>下载安装版 · Setup.exe</strong></a>
  &nbsp; · &nbsp;
  <a href="https://github.com/fuscher/raven/releases/download/v0.2.0b1-hunt/RAVEN-0.2.0b1-Portable.zip"><strong>下载便携版 · Portable.zip</strong></a>
</p>

<p align="center">
  <a href="https://github.com/fuscher/raven/releases/tag/v0.2.0b1-hunt">发行说明</a> ·
  <a href="#快速开始">快速开始</a> ·
  <a href="docs/guide.md">使用指南</a> ·
  <a href="docs/release.md">构建与发布</a> ·
  <a href="https://github.com/fuscher/raven/issues">反馈问题</a>
</p>

## 主要功能

- **离线资料库**：收录武器、弹药、装备、目标、特质、基础机制与塔罗牌中文资料，支持中英文搜索、筛选和收藏。
- **武器数据**：查看武器参数、切换弹种并对比 0–100 米躯干伤害曲线。
- **互动地图**：内置静水河口、劳森三角洲、德萨莱和玛门峡谷的标准图层及 20 个实测圣诞货箱点位，可缓存 Wiki 地图、开关图层并保存个人标记。
- **悬浮图层**：在游戏画面上叠加地图图注，支持编辑、锁定、临时标点与实验性同键识别。

## 快速开始

**两个版本任选一个即可**，均无需安装 Python。首次使用推荐安装版。

| 下载 | 使用方式 |
| --- | --- |
| **[安装版 · Setup.exe](https://github.com/fuscher/raven/releases/download/v0.2.0b1-hunt/RAVEN-0.2.0b1-Setup.exe)** · 31.2 MiB | 按向导安装，从开始菜单启动，可在 Windows 设置中卸载。 |
| **[便携版 · Portable.zip](https://github.com/fuscher/raven/releases/download/v0.2.0b1-hunt/RAVEN-0.2.0b1-Portable.zip)** · 33.1 MiB | 完整解压到新的可写文件夹，双击根目录的 `RAVEN.exe`。 |

**下载校验**　发行文件未签名，Windows 可能提示未知发布者。运行前，在下载目录打开 PowerShell，执行 `Get-FileHash .\RAVEN-* -Algorithm SHA256`，与 [SHA-256 校验清单](https://github.com/fuscher/raven/releases/download/v0.2.0b1-hunt/Hunt-SHA256SUMS.txt) 对照。若提示缺少 VCRUNTIME140 或 MSVCP140，请参阅[启动帮助](packaging/启动帮助.txt)。

**启用游戏内悬浮图注**　打开「设置 → 快捷键 → 地图悬浮层」，把「显示 / 隐藏」设为游戏实际使用的单键地图快捷键（默认 `Tab`，也可用 `M`），并确认已勾选「地图识别 → 后台自动识别游戏地图」。缓存目标地图后，在游戏内按此键即可显示对应图注。

中文资料随程序提供，首次启动即可离线查询。默认会在后台补齐 Wiki 英文简介（只请求固定页面名，不上传查询、收藏或个人标记），可在「设置 → 离线资料」关闭。牌面、图标、目标与武器图像以及 Wiki 地图底图不随包分发，需在界面中手动点击缓存。

## 界面预览

以下为当前版本实际界面，点击可查看原图。

| [武器资料](docs/screenshots/library.png) | [快捷键设置](docs/screenshots/settings.png) |
| :---: | :---: |
| [![离线武器资料、参数与搜索](docs/screenshots/library.png)](docs/screenshots/library.png) | [![地图悬浮层、临时标记快捷键与地图识别选项](docs/screenshots/settings.png)](docs/screenshots/settings.png) |

## 地图与快捷键

在「地图」选择静水河口、劳森三角洲、德萨莱或玛门峡谷，点击「缓存地图」。每张地图只需单独缓存一次，之后可离线搜索已缓存的 Wiki 点位、开关图层，或用「添加标记」保存自己的路线点位。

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

- **旧版本迁移**　退出旧版后运行安装包，或将 Portable ZIP 完整解压到新的独立文件夹，运行新目录的 `RAVEN.exe`。设置和缓存继续使用。请勿覆盖旧目录或删除其中的个人文件。
- **更新**　默认后台下载，正常退出后安装，下次打开即使用新版。可在「设置 → 常规 → 关于」改为仅提醒或手动检查。启动器保留上一个可用版本以便回滚。详见[更新与回滚](docs/guide.md#检查更新与自动更新)。
- **备份**：收藏、个人标记、手动译文、窗口状态和各项设置保存在 `%LOCALAPPDATA%\RAVEN\preferences.json`。卸载或重装前请先备份该文件；默认缓存位于同目录的 `wiki\`，如改过缓存目录请一并管理。「设置 → 中文资料」中的导出功能仅备份手动修改的译文。
- **清理**：在「设置 → 离线资料」管理下载缓存。「设置 → 常规 → 关于 → 卸载渡鸦…」可选择清理离线缓存和个人设置；安装版通过 Windows 设置卸载，便携版退出后可自行移除程序目录。清理前请先备份个人文件。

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
