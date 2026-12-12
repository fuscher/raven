# RAVEN 渡鸦

面向《Hunt: Showdown 1896》的非官方 Windows 桌面资料助手原型。

## 本地运行

在仓库根目录执行以下 PowerShell 命令。原型使用 Python 3.12 和 PySide6。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m raven
```

- 点击「打开速查窗」，或按 **Ctrl+Alt+F9** 切换置顶小窗。
- 主窗口详情默认显示中文，可用「中文 / English」切换。英文简介从离线缓存读取。右下角可打开 Wiki 英文原文、中文节译来源、贡献者及许可。「设置 → 常规」可切换速查窗置顶或在启动时打开速查窗。开关自动保存。
- 「设置 → 快捷键」中点击输入框，按下新组合后点击「应用」。支持 F1–F11 或 Ctrl / Alt 搭配字母、数字，可加 Shift。「恢复默认」直接尝试恢复 Ctrl+Alt+F9。组合已占用时保留原快捷键。
- 两个窗口的自定义标题栏均可拖动，双击可最大化或还原。使用右上角的窗口按钮或右下角的缩放手柄调整窗口。速查窗关闭后可重新打开。
- 在「资料」中按板块筛选，或搜索中文名、英文名、别名。主窗口左侧选条目，右侧读详情，速查窗用左右箭头翻页。两个窗口的收藏同步。
- 主窗口的「地图」默认显示「静水河湾」原创据点示意。点击「缓存 Wiki 地图」后，程序才从 Wiki 下载静水河湾底图与 169 个标记（14 组），保存在本机并切换为互动底图；再次点击可更新。图注由 RAVEN 重新设计，可按组显示或隐藏。可按中文名、英文名搜索，点击标记或搜索结果定位并查看简介。拖动平移，用滚轮或加减按钮缩放。「全图」恢复总览。可切换到原创地图「灰湾湿地」。
- 选择「添加标记」，点击图上的位置并输入名称。选中个人标记后可重命名或删除。标记按地图独立保存，旧标记仍属于「灰湾湿地」。速查小窗切到「标记」，可同步查看当前地图的个人标记；底图已缓存时还会显示据点和个人标记。
- 静水河湾据点资料根据 [Hunt Wiki 第 9797 版](https://huntshowdown.wiki.gg/wiki/Maps/Stillwater_Bayou?oldid=9797#Compounds) 整理。Wiki 底图与标记数据来自 [Map:Stillwater_Bayou](https://huntshowdown.wiki.gg/wiki/Map:Stillwater_Bayou)。底图与标记不随程序分发，仅在你点击缓存后写入缓存目录下的 `maps/`（默认 `RAVEN/wiki/maps/`）；图注、标记图形和原创示意图均为 RAVEN 自制。
- 拖动或调整窗口大小后正常退出。下次启动时打开小窗即可查看恢复的位置和大小。
- 收藏、个人标记和窗口位置保存在 Windows 用户配置目录下的 `RAVEN/preferences.json`。

原型用于桌面试用。在线对局中的同屏使用范围以 Crytek 的书面确认为准。

## 离线资料和来源

[内置中文目录](raven/data/catalog.json) 包含 5 个首领、2 个野外目标、11 种怪物（含活动怪物）、87 项特质（65 项猎人、12 项活动、10 项历史）、7 项基础机制、24 项工具、40 项消耗品和 16 张塔罗牌。部分名称采用中文意译，可用英文原名查找。地图与游戏模式不再收录于目录，地图见「地图」标签。资料分类按用途归为武器、弹药、装备、目标、特质和基础机制六组，武器、装备等组内可再选细分类型；默认显示全部分类，再次点击当前分类即可取消筛选。

工具和消耗品覆盖 2026-12-12 核对时 [工具目录](https://huntshowdown.wiki.gg/wiki/Tools#List_of_Tools) 和 [消耗品目录](https://huntshowdown.wiki.gg/wiki/Consumables#List_of_Consumables)，含 2 项已移除工具及 10 项旧活动消耗品。塔罗牌单独归入「塔罗牌」筛选，不再重复出现在「消耗品」中。「设置 → 离线资料」分别更新工具、非塔罗牌消耗品和塔罗牌。

特质覆盖 2026-12-12 核对时 [Hunt Wiki 特质目录](https://huntshowdown.wiki.gg/wiki/Traits#List_of_Traits) 的 65 项现行、12 项活动限定、10 项已移除条目。主窗口和速查窗均可按「猎人特质」「活动特质」「历史特质」筛选。三个板块的英文简介可以分别更新。特质详情显示 Wiki 上的 64×64 特质图标；首次点击「点击获取全部特质图标」后，程序按最多 4 张并行、逐张获取全部 87 项特质的图标并缓存到本地，完成后离线显示，标题栏下方会显示进度和失败数量。Blazeborne 与 Fire Eater 共用同一张 Wiki 图标。

塔罗牌覆盖 2026-12-12 核对时 [Hunt Wiki 消耗品目录](https://huntshowdown.wiki.gg/wiki/Consumables#Tarot_Cards) 列出的全部卡牌。中文资料包含效果和使用限制。英文简介可在「设置 → 离线资料」按「塔罗牌」板块更新。详情中的牌面预览首次显示「点击获取全部塔罗牌牌面」，点击后一次缓存全部 16 张 240 像素宽缩略图，保存到缓存目录下的 `images/`（默认 `RAVEN/wiki/images/`），之后离线显示；已缓存其中一张时再次点击也会补齐其余牌面。缓存期间显示进度和失败数量，「Wiki 牌面」链接可打开原始文件页及版权说明。牌面版权归 Crytek 所有，程序不随安装包分发图片，仅在用户点击时按需缓存，且不会在后台预取。

[武器与弹药目录](raven/data/arsenal.json) 包含 152 项武器及变体与 43 项弹药，覆盖 2026-12-12 核对时的 [Hunt Wiki 武器目录及变体子页](https://huntshowdown.wiki.gg/wiki/Weapons#List_of_Weapons) 和 [弹药目录](https://huntshowdown.wiki.gg/wiki/Ammo)。可在主窗口和速查窗筛选全部「武器」，也可分别选「步枪」「手枪」「霰弹枪」「弓弩」「组合武器」「近战武器」「特殊武器」或「弹药」。武器说明记录游戏内类型、栏位和主要变体区别，弹药来源链接跳到对应 Wiki 小节。

首次启动即可离线查中文。应用默认在后台按板块请求 Wiki 英文简介，写入缓存目录（默认用户配置目录下的 `RAVEN/wiki/`）；牌面与特质图标只在用户点击时获取，保存在同目录的 `images/` 下；互动地图底图与标记只在点击「缓存 Wiki 地图」时获取，保存在同目录的 `maps/` 下。之后启动只补缺失或损坏的板块。「设置 → 离线资料」可关闭自动补齐、查看本地更新时间，勾选一个或多个板块后点击「更新所选」。同页的「缓存目录」显示当前路径，可通过「选择目录…」更换存储位置；更换后各类缓存立即从新目录读取，已有文件不会自动移动，「恢复默认」回到 `RAVEN/wiki/`。缓存任务进行时不允许切换目录。更新失败保留原缓存。只向 Wiki 发送固定目录中的页面名，不上传查询、收藏或标记。

条目取自 [Hunt: Showdown 1896 Wiki](https://huntshowdown.wiki.gg/)，由 RAVEN 节译、整理或提取开头段落，按 [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/) 共享。塔罗牌牌面与特质图标版权归 Crytek 所有（Wiki 文件页标注 IN COPYRIGHT），不属于上述 CC BY-SA 内容。互动地图的底图 `Map Stillwater Bayou Blank.png` 同样版权归 Crytek 所有（Wiki 文件页标注 IN COPYRIGHT），标记数据取自 Wiki 互动地图；这些图片都不随安装包分发、不在后台预取，只有用户点击牌面、特质图标或「缓存 Wiki 地图」后才下载到缓存目录的 `images/` 或 `maps/`。图注、标记图形与本地原创示意图均由 RAVEN 绘制。每条详情附原始版本、编辑历史和许可链接。中文按目录中的修订号人工维护，英文缓存独立更新。新增条目需要更新目录。

在「设置 → 中文资料」搜索条目，点击「编辑所选」，填写中文简介、可选的补充说明和本次翻译参考的 Wiki 修订号。保存后两个窗口即时刷新。内置中文目录和英文缓存分别维护，更新英文缓存不会覆盖个人修改。

同页的「导出备份」将手动修改的中文资料及各条 Wiki 修订号保存为 JSON。「导入备份」按条目合并。选中冲突行可对比两份译文，勾选要覆盖的条目后确认导入。未勾选的冲突保留本地译文，新增条目一并导入。当前目录无法识别的条目会跳过。备份范围仅限手动翻译。

屠夫卡片由 RAVEN 根据 Hunt: Showdown 1896 Wiki 的 [Targets/Butcher 第 9386 版](https://huntshowdown.wiki.gg/wiki/Targets/Butcher?oldid=9386) 中文节译、重排。贡献者为 Benracer、NasaPeepo（[编辑历史](https://huntshowdown.wiki.gg/wiki/Targets/Butcher?action=history)）。原文及本卡改编内容按 [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/) 分发。

2026-12-12 通过 [MediaWiki API](https://huntshowdown.wiki.gg/api.php?action=query&format=json&formatversion=2&prop=revisions&rvprop=ids%7Ccontent&rvslots=main&titles=Targets%2FButcher) 核对。详情位于 `query.pages[].revisions[0].slots.main.content`。离线测试命令为 `.\.venv\Scripts\python.exe -m unittest discover -s tests -v`。
