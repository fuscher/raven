# 构建与发布

[返回首页](../README.md) · [更新机制与回滚](guide.md#检查更新与自动更新)

以下命令均在仓库根目录执行。

## 本地运行

在仓库根目录执行以下 PowerShell 命令。原型使用 Python 3.12 和 PySide6。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m raven
```

## 构建发行包

仅发布《猎杀：对决》Windows x64 便携目录版，保留 _internal 中可替换的 Qt 动态库。默认源码入口和打包入口均为猎杀版。单文件构建仅供本地验证，未验证其替换库流程。

使用 CPython 3.12.10 和 requirements.txt 中的依赖。在仓库根目录执行以下命令。

```powershell
.\.venv\Scripts\python.exe -m pip install pyinstaller==6.22.3
.\scripts\build_release.ps1
```

脚本生成 Wiki 署名索引、核对依赖版本并校验 Qt 源码。首次构建会下载四份源码到 build/HuntSources，可预先放入同名文件离线构建。更新依赖时需同步复核许可证、源码散列和 Qt 第三方声明。仅更新资料索引可运行 `.\.venv\Scripts\python.exe scripts/prepare_licenses.py --index-only`。

### 猎杀版美术来源记录

2026-12-22，项目维护者确认，RAVEN 自身的渡鸦标志、应用图标、背景画和三套主题启动插画均由维护者此前借助 ChatGPT 生成。对应文件为 `raven/assets/` 中的 `raven-*.ico`、`raven-logo.png`、`bayou.png` 和 `intro-*.png`。该记录只说明制作来源，不涵盖玩家从 Wiki 缓存的游戏美术或地图底图，也不主张对生成结果享有排他权。建议保留生成对话和原始输出以备核对。

### 对外发布前

- 0.1.0b2 内置由维护者根据实际游玩与社区攻略整理的四张地图点位、武器参数和伤害曲线。Before The Hunt 是交叉核对参考，详见[资料署名](../ATTRIBUTION.md#自行整理的地图与武器数据)。原始数据文件和旧截图保存在本机忽略的 `local-data/b2-originals/`。
- 检查 [署名](../ATTRIBUTION.md) 和 [第三方许可](../THIRD_PARTY_NOTICES.md)。解压便携包后在副本中替换兼容库，验证能够启动。猎杀版使用 Windows 10/11 的系统 UCRT 和本机 VC++ v14 x64 运行库。构建脚本排除运行库 DLL 并检查 ZIP，勿从系统或开发环境拷回 DLL。请在装有兼容运行库的电脑和缺少运行库的干净系统上分别验证启动及[安装指引](../packaging/启动帮助.txt)。参见[微软再分发说明](https://learn.microsoft.com/en-us/cpp/windows/redistributing-visual-cpp-files)。
- 同一 Release 免费提供便携包、RAVEN-Qt-6.12.1-sources.zip 和脚本生成的 `RAVEN-0.1.0b2-Hunt-source.zip`，保持对应源码持续可下载。确认源码与实际二进制匹配，若使用自编译轮子须补齐修改和构建材料。
- 宣传优先使用无缓存界面、图表和本地示意图。游戏 Logo、图片及视频使用须核对 [Crytek 视频政策](https://www.crytek.com/video-policy) 和授权范围，不宣称官方认可或反作弊安全。

### 更新验收

在临时目录中用便携包验证后台准备、正常退出后隐藏自检、失败回滚和个人文件保留。核对游戏在前台时暂停下载。旧单文件版只引导到发布页，清单只在 hunt_portable 中提供包地址、大小和 SHA-256。

### 发布更新清单

构建脚本只在本地生成程序清单、ZIP、校验文件和根目录 `update.json`。它不会创建标签或推送仓库。

1. 核对 `raven/__init__.py` 和 `pyproject.toml` 版本一致，执行构建。程序清单只从干净的构建输出生成，禁止在用户安装目录生成。
2. 检查发行包、Qt 源码附件及 `dist/Hunt-SHA256SUMS.txt`。替换或重新压缩 ZIP 后须重新生成校验值和更新清单。
3. 获准发布时，先发布相应的源码和标签，附上 Windows ZIP、Qt 源码 ZIP、校验文件及迁移说明。确认公开附件可下载且哈希一致后，最后才将清单同步到 main。
4. 保持 schema 1 和 beta 渠道。新版从 `hunt_portable` 读取 URL、大小和 SHA-256。旧版只认识顶层 `download`，必须长期省略该字段，确保旧客户端仅打开发布页。发布日期在实际发布时填写。

旧单文件版和缺少程序清单的目录版一律手动迁移。禁止引导用户就地覆盖桌面、下载目录或自定义目录。
