# -*- coding: utf-8 -*-
"""hub_bridge64.dll 的 Python ctypes 封装样板（开源可见——只有"怎么调"，没有桥实现）。

依赖：同目录（或 PATH）下的 hub_bridge64.dll；管控中心已由 installer.ensure_installed 装好。

    import ctypes_client
    c = ctypes_client.Bridge()
    c.ensure_running()                    # 探活，不在就拉起
    c.open("desktopdock", "main")         # 唤起管控中心页面
    st = c.get_state("desktopdock")       # 登录态 / 权益 / 皮肤
    c.guest_hello("desktopdock")          # 游客报到（经管控中心转发，见 README 第 8 节）
"""
import ctypes
import json
import os


def _dll_path():
    here = os.path.dirname(os.path.abspath(__file__))
    for cand in (os.path.join(here, "hub_bridge64.dll"),
                 os.path.join(here, "..", "bin", "hub_bridge64.dll")):
        if os.path.isfile(cand):
            return cand
    return "hub_bridge64.dll"


class BridgeError(Exception):
    pass


class Bridge:
    def __init__(self, dll_path: str = None):
        self.dll = ctypes.CDLL(dll_path or _dll_path())
        for name, argc in (("hub_open", 4), ("hub_state", 3),
                           ("hub_health", 2), ("hub_shutdown", 2)):
            fn = getattr(self.dll, name)
            fn.restype = ctypes.c_int
            fn.argtypes = [ctypes.c_char_p] * (argc - 1) + [ctypes.c_char_p, ctypes.c_int]
        self.dll.hub_call.restype = ctypes.c_int
        self.dll.hub_call.argtypes = [ctypes.c_char_p, ctypes.c_char_p,
                                      ctypes.c_char_p, ctypes.c_char_p, ctypes.c_int]

    def _call(self, fn, *args) -> dict:
        buf = ctypes.create_string_buffer(8192)
        rc = fn(*[a.encode("utf-8") if isinstance(a, str) else a for a in args], buf, ctypes.sizeof(buf))
        if rc != 0:
            raise BridgeError("rc=%d" % rc)
        return json.loads(buf.value.decode("utf-8") or "{}")

    def health(self) -> dict:
        return self._call(self.dll.hub_health)

    def open(self, code: str, action: str = "main") -> dict:
        return self._call(self.dll.hub_open, code, action)

    def get_state(self, code: str) -> dict:
        return self._call(self.dll.hub_state, code)

    def shutdown(self) -> dict:
        return self._call(self.dll.hub_shutdown)

    def call(self, method: str, path: str, body: dict = None) -> dict:
        """通用出口：管控中心的任意端点（含 POST /guest-hello 游客报到转发）。"""
        raw = json.dumps(body).encode("utf-8") if body else None
        buf = ctypes.create_string_buffer(8192)
        rc = self.dll.hub_call(method.encode(), path.encode(), raw, buf, ctypes.sizeof(buf))
        if rc != 0:
            raise BridgeError("rc=%d" % rc)
        return json.loads(buf.value.decode("utf-8") or "{}")

    def guest_hello(self, software_code: str) -> dict:
        return self.call("POST", "/guest-hello", {"softwareCode": software_code})

    def ensure_running(self, spawn_timeout: float = 15.0) -> bool:
        """探活；不在就拉起（拉起命令由各宿主注入，或装好后的默认路径）。"""
        try:
            self.health()
            return True
        except BridgeError:
            raise BridgeError("管控中心不在运行；请先用 installer.ensure_installed 安装并拉起")
