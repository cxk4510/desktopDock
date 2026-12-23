# desktopDock (浮桌岛)

**Official site: https://www.xiaokangnb.icu**

A floating launcher for your Windows desktop: hide and organize desktop icons
behind an edge-docked ball/bar, one click away. PySide6 + PyInstaller,
single-instance, Windows 10/11 x64.

## Screenshots

(from the [official site](https://www.xiaokangnb.icu))

| Main panel | Modules | Organizer |
|---|---|---|
| ![main](docs/shots/desktopdock.png) | ![modules](docs/shots/dock-modules.jpg) | ![organizer](docs/shots/dock-shouna.jpg) |

## Download & install (either way)

1. **Installer**: download `desktopDock-setup.exe` from the repository root
   and run it (start-menu shortcut, autostart, full uninstaller).
2. **Portable**: double-click `启动浮桌岛.bat` -- it assembles the bundled
   parts (`parts/*.001-003`), extracts the portable build and launches it.
   No installation, no dependencies (Windows 10/11 x64).

## Features

- Hide/organize desktop icons; floating ball + edge bar modes (switchable)
- Category modules (apps / folders / files / images / videos, customizable)
- Quick panel, desktop organizers, folder-view rail (all with memory)
- 5 free skins (cream / sky / rose / nebula / glass)
- Hotkey summon (double-tap Ctrl/Alt/Shift/Win)
- Account & services live in XiaoKang Hub: the app keeps one hub button and
  downloads/installs it in-app when missing (resumable download).

## Run from source

    pip install PySide6==6.11.2
    python main.py

- Tests: `python smoke_test.py` (offscreen), `python test_license_cache.py`
- Package: `pyinstaller --noconfirm 浮桌岛_dir.spec` (onedir) or 浮桌岛.spec
  (onefile); installer: compile `installer.iss` with Inno Setup.

## Layout

- `desktopDock-setup.exe` -- latest installer (Inno Setup)
- `启动浮桌岛.bat` -- one-click launcher (prefers dist/ build, else assembles
  the portable parts)
- `parts/` -- portable build chunks (assembled by the launcher)
- `hub.py` / `native/` / `docs/hub-bridge-sdk/` -- hub bridge and SDK docs
