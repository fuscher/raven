# RAVEN · Windows 猎杀版第三方软件声明

本版使用下列组件。许可原文可在「设置 → 常规 → 关于 → 开源许可」中离线查看。便携版文件位于 RAVEN.exe 旁的 _internal 目录。游戏素材和资料署名见 ATTRIBUTION.md。

## Qt / PySide6-Essentials / Shiboken6 6.12.1

© The Qt Company Ltd. 及各贡献者。本版按 GNU LGPL 第 3 版使用这些动态库。完整条款见 licenses/LGPL-3.0-only.txt 和 licenses/GPL-3.0-only.txt。Qt 自带第三方代码的声明和许可见 licenses/Qt-ThirdParty.txt，包含上游源码的可选组件，不表示全部装入本版。

你可以按许可修改、重新链接和替换这些库，包括为调试修改而进行逆向工程。请退出程序，复制完整便携目录，在副本的 _internal/PySide6 和 _internal/shiboken6 中替换为接口、架构和 Python ABI 兼容的 DLL、PYD 及配套插件，再启动副本。请保留修改备份，整包更新可能覆盖替换文件。仅替换 EXE 无法替换这些库。

对应源码附件名为 RAVEN-Qt-6.12.1-sources.zip。公开分发时应与二进制 ZIP 在同一发布页免费提供，解压后包含以下四份上游源码，校验值见附件 SHA256SUMS.txt。发布页 https://github.com/fuscher/raven/releases

Qt Base、SVG、Image Formats 上游源码目录
https://download.qt.io/official_releases/qt/6.12/6.12.1/submodules/

PySide6、Shiboken6 上游源码目录
https://download.qt.io/official_releases/QtForPython/pyside6/PySide6-6.12.1-src/

- qtbase-everywhere-src-6.12.1.tar.xz
- qtsvg-everywhere-src-6.12.1.tar.xz
- qtimageformats-everywhere-src-6.12.1.tar.xz
- pyside-setup-everywhere-src-6.12.1.tar.xz

## 其他运行组件

- CPython 3.12.10，Python Software Foundation 及贡献者。PSF 许可、历史许可及所附 libffi 等声明见 licenses/Python.txt。https://www.python.org/downloads/release/python-31210/
- mpdecimal 2.5.1，Copyright (c) 2008–2020 Stefan Krah。随 CPython 的 `_decimal.pyd` 分发，适用 BSD-2-Clause，完整版权与许可声明见 licenses/mpdecimal.txt。https://github.com/python/cpython/blob/v3.12.10/Modules/_decimal/libmpdec/mpdecimal.c
- OpenSSL 3.0.16，Copyright 1998–2025 The OpenSSL Project Authors。Apache-2.0，见 licenses/OpenSSL.txt。https://github.com/openssl/openssl/tree/openssl-3.0.16
- PyInstaller 6.22.3，PyInstaller Development Team 及贡献者。引导程序适用 GPL 及 Bootloader Exception，完整声明见 licenses/PyInstaller.txt。https://pyinstaller.org/
- Windows 猎杀便携版使用系统提供的 Universal CRT 和本机安装的 Microsoft Visual C++ v14 x64 运行库。发行包不附带这些组件或微软安装程序。相关权利归 Microsoft 及各自权利人，适用微软许可条款。如缺少依赖，见随包《启动帮助.txt》或 https://learn.microsoft.com/zh-cn/cpp/windows/latest-supported-vc-redist
