# -*- coding: utf-8 -*-
"""桌面图标守卫：主进程一没，就把桌面图标放出来。

★ 用户 2026-12-09："如果浮桌岛没有启动 就不要隐藏桌面图标，只有正在启动了
  才按照设置中的执行。"

主进程被强杀 / 崩溃时，退出流程跑不到，桌面图标会一直藏着（桌面空着，什么都
点不了）。所以隐藏图标时顺手起一个**极小**的守卫进程：它只等主进程的句柄，
主进程一退出（不管怎么死的）立刻把图标层 ShowWindow 出来，然后自己也退出。

用法（main.py 在**导入 Qt 之前**拦下来，保持轻量）：
    浮桌岛.exe --icon-guard <主进程 PID>
"""
import ctypes
import ctypes.wintypes as wt
import sys

SYNCHRONIZE = 0x00100000
INFINITE = 0xFFFFFFFF


def _wait_pid(pid: int) -> bool:
    """等进程退出。返回 True = 确实等到了它退出（可以放心恢复图标）。"""
    try:
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.OpenProcess.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
        k32.OpenProcess.restype = wt.HANDLE
        k32.WaitForSingleObject.argtypes = [wt.HANDLE, wt.DWORD]
        k32.WaitForSingleObject.restype = wt.DWORD
        k32.CloseHandle.argtypes = [wt.HANDLE]
        h = k32.OpenProcess(SYNCHRONIZE, False, int(pid))
        if not h:
            # 打不开（进程已经不在了 / 权限不够）：不敢乱恢复，直接退出。
            return False
        try:
            k32.WaitForSingleObject(h, INFINITE)
        finally:
            k32.CloseHandle(h)
        return True
    except Exception:
        return False


def run(pid: int) -> int:
    if not _wait_pid(pid):
        return 1
    try:
        import winapi
        winapi.set_desktop_icons_visible(True)
    except Exception:
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(run(int(sys.argv[1]) if len(sys.argv) > 1 else 0))
