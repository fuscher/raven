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

发布《猎杀：对决》Windows x64 安装版与便携版，保留 _internal 中可替换的 Qt 动态库。默认源码入口和打包入口均为猎杀版。单文件构建仅供本地验证，未验证其替换库流程。

使用 CPython 3.12.10、requirements.txt 中的依赖、Rust stable MSVC x64 工具链（含链接器和 Windows SDK）及 Inno Setup 7。可通过环境变量 `ISCC` 或参数 `-Iscc` 指定 ISCC.exe。首次编译需获取 Cargo.lock 锁定的依赖。在仓库根目录执行以下命令。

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
- 同一 Release 免费提供便携包、RAVEN-Qt-6.12.1-sources.zip 和脚本生成的 `RAVEN-0.2.0b1-Hunt-source.zip`，保持对应源码持续可下载。确认源码与实际二进制匹配，若使用自编译轮子须补齐修改和构建材料。
- 宣传优先使用无缓存界面、图表和本地示意图。游戏 Logo、图片及视频使用须核对 [Crytek 视频政策](https://www.crytek.com/video-policy) 和授权范围，不宣称官方认可或反作弊安全。

### 构建输出与验收

构建脚本执行 Rust 和 Python 测试，生成 PyInstaller 目录并校验资源。Rust 启动器来自 `native-launcher`，嵌入项目图标，依赖许可汇总到 `Rust-LICENSES.txt`。同一份版本目录用于以下三种产物。

| dist 产物后缀 | 用途 |
| --- | --- |
| -Setup.exe | Inno Setup 当前用户安装，默认位置为 `%LOCALAPPDATA%\Programs\RAVEN` |
| -Portable.zip | 完整解压后运行根目录启动器 |
| -Package.zip | 自动更新专用，仅包含 RAVEN 目录下的版本文件和清单 |

1. 在临时目录解压 Portable，运行 `.\RAVEN.exe --check` 核验文件并隐藏启动自检。正常启动、退出，验证离线可用。
2. 在干净系统上用普通向导运行安装包并加上 `/LOG=setup.log`。确认保存卸载信息后安装成功，日志中没有 `Expression error`。静默安装可能抑制错误弹窗，不能仅凭退出码验收。测试修复、开始菜单启动、覆盖和卸载，检查设置保留和自定义缓存路径。交互卸载应询问是否清理个人数据，静默卸载应仅执行 `--cleanup`。切勿指定现有便携版目录作为安装目录。
3. 用两个不同版本核验后台准备、游戏暂停、退出安装、重启更新、异常中断和 `--rollback`。确认旧版目录中的自有文件得到保留。启动器只更新版本包，自身升级通过完整发行包完成。

### 发布更新清单

1. 保持 `raven/__init__.py` 和 `pyproject.toml` 版本一致。程序清单只能从干净构建结果生成。
2. 检查 `dist/Hunt-SHA256SUMS.txt`、三个程序附件和两个源码包。修改或重新压缩版本包后重新生成清单和校验文件。
3. 获准发布后先创建 `v<版本>-hunt` 标签和对应 Release，上传全部附件、校验值和迁移说明。公开核验 URL 和哈希后，最后再将 `dist/update.json` 同步到 main 根目录。构建不会覆盖在线清单或推送仓库。
4. 保持 schema 1 和 beta 渠道。启动器版只读取 `hunt_package`。请省略 `download` 和 `hunt_portable`，让 0.1.x 客户端仅引导用户访问发布页。

### README 下载入口自动同步

先将新版源码推到 main，再把全部附件上传到 Release 草稿并发布。发布正式版或预发行版时，GitHub Actions 的 [Sync release downloads](../.github/workflows/release-readme.yml) 会核对标签与 main 上的项目版本，从 GitHub 读取实际附件大小和下载链接，校验安装版、便携版、版本包与 SHA-256 清单。校验通过后，只将 README 的版本、下载链接、文件大小、发行说明与校验入口提交到 main。无需手动改 README。

推送根目录 `update.json` 时会再次核验版本包与在线清单。内容一致时不产生提交。发布后若已生成 README 提交，请先运行 `git pull --ff-only origin main`，再提交更新清单。工作流不会修改 `update.json`。

若附件不全、校验失败或 README 结构变化，原下载入口会保留。修复后可在 Actions 中重新运行失败的任务。在线清单与项目版本一致时，也可在 main 上手动运行此工作流，或执行 `python scripts/sync_release_readme.py --check` 只读检查，去掉 `--check` 则在本地同步。工作流需要有向 main 写入 README 的权限。
