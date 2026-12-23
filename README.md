# 浮桌岛（desktopDock）

**官网：https://www.xiaokangnb.icu**

桌面悬浮图标工具：把桌面图标收纳隐藏，由一个贴边悬浮球/长条接管，点开即达。
PySide6 + PyInstaller 打包，单实例常驻，Windows 10 / 11 x64。

![面板](screenshot.png)

## 界面预览

（以下截图来自[官网](https://www.xiaokangnb.icu)）

| 主面板 · 桌面整理 | 悬浮球 |
|---|---|
| ![主面板](docs/shots/desktopdock.png) | ![悬浮球](docs/shots/desktopdock-float.png) |

| 模块分类 | 收纳栏 |
|---|---|
| ![模块分类](docs/shots/dock-modules.jpg) | ![收纳栏](docs/shots/dock-shouna.jpg) |

| 贴边长条 | 任意文件夹当桌面 |
|---|---|
| ![贴边长条](docs/shots/dock-edgebar.jpg) | ![文件夹桌面](docs/shots/dock-folder-desktop.jpg) |

## 下载安装（两种方式，任选其一）

### 方式一：安装包（推荐，正式安装）

下载仓库根目录的 **desktopDock-setup.exe**，双击安装：

- 自动注册开机自启（可在设置里关）
- 带开始菜单 / 桌面快捷方式 / 完整卸载
- 安装位置默认 %LOCALAPPDATA%\Programs\浮桌岛

> 在 GitHub / Gitee 的文件列表里点开该文件，右上角（Gitee 为右上角"下载原始文件"）即可下载。

### 方式二：免安装便携版

双击仓库根目录的 **启动浮桌岛.bat**：

- 首次运行自动合并分片（parts/）、解压出便携版并启动，无需安装；
- 之后每次双击直接启动；
- 前提：Windows 10 / 11 x64（解压用系统自带的 tar.exe，无需安装任何依赖）。

## 功能特性

- 桌面图标收纳/隐藏，悬浮球 + 贴边长条两种形态（可切换）
- 模块分类（应用/文件夹/文件/图片/视频，可自定义格式规则）
- 常用小面板、桌面收纳栏、视图切换轨道（多文件夹视图，均带记忆）
- 5 款皮肤（奶油白/天空蓝/樱花粉/星涡/透明玻璃）全部免费，点开即换
- 热键唤出（双击 Ctrl/Alt/Shift/Win 可选）
- 账号与增值服务在「小康管控中心」里：软件内只有一个「管控中心」入口，
  未安装时会在软件内自动下载安装（断点续传，可暂停）
- 详细图文说明见 使用说明.md

## 从源码运行

    pip install PySide6==6.11.2
    python main.py

- 测试：python smoke_test.py（离屏，不影响真实桌面）、python test_license_cache.py
- 打包：pyinstaller --noconfirm 浮桌岛_dir.spec（目录版，启动快）或
  浮桌岛.spec（单文件）；安装包：Inno Setup 编译 installer.iss

## 仓库结构说明

- desktopDock-setup.exe — 最新安装包（Inno Setup，双击安装）
- 启动浮桌岛.bat — 一键启动（优先用 dist/ 的构建，否则组装并解压便携包）
- parts/ — 便携版分片（启动浮桌岛.bat 自动合并成 desktopDock-portable.zip）
- hub.py / native/ / docs/hub-bridge-sdk/ — 管控中心嵌入桥及 SDK 资料
- 浮桌岛_dir.spec / 浮桌岛.spec — PyInstaller 打包配置（目录版/单文件版）
