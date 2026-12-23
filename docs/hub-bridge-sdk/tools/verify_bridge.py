# -*- coding: utf-8 -*-
"""verify_bridge.py —— 接入自检（AI 或人都能跑）

    python tools/verify_bridge.py            # 默认软件码 demo，动作 announce
    python tools/verify_bridge.py --app xxxx --action main
    python tools/verify_bridge.py --no-open  # 只验证不弹窗

期望最后一行：VERIFY_ALL_PASS
退出码 0=全过，1=有失败。
"""
from __future__ import annotations

import argparse
import ctypes
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_DLL = os.path.join(os.path.dirname(HERE), "bin", "hub_bridge64.dll")
BUF = 8192

fails = 0


def ok(name: str, cond: bool, extra: str = "") -> None:
    global fails
    print(("PASS " if cond else "FAIL ") + name + (("  " + extra) if extra else ""))
    if not cond:
        fails += 1


def load_dll(path: str):
    dll = ctypes.CDLL(path)
    dll.hub_health.argtypes = [ctypes.c_char_p, ctypes.c_int]
    dll.hub_state.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_int]
    dll.hub_open.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_char_p, ctypes.c_int]
    dll.hub_call.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_char_p,
                             ctypes.c_char_p, ctypes.c_int]
    dll.hub_auth.argtypes = [ctypes.c_char_p, ctypes.c_int]
    dll.hub_backend.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_char_p,
                                ctypes.c_char_p, ctypes.c_int]
    dll.hub_version.restype = ctypes.c_char_p
    dll.hub_health.restype = ctypes.c_int
    dll.hub_state.restype = ctypes.c_int
    dll.hub_open.restype = ctypes.c_int
    dll.hub_auth.restype = ctypes.c_int
    dll.hub_backend.restype = ctypes.c_int
    return dll


def call(dll, fn, *args):
    buf = ctypes.create_string_buffer(BUF)
    rc = fn(*args, buf, BUF)
    text = buf.value.decode("utf-8", "replace")
    try:
        payload = json.loads(text) if text else {}
    except ValueError:
        payload = {"raw": text}
    return rc, payload


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dll", default=DEFAULT_DLL)
    ap.add_argument("--app", default="demo")
    ap.add_argument("--action", default="announce")
    ap.add_argument("--no-open", action="store_true", help="不测试 hub_open（不弹窗）")
    a = ap.parse_args()

    ok("DLL 存在", os.path.isfile(a.dll), a.dll)
    if not os.path.isfile(a.dll):
        print("VERIFY_FAIL")
        return 1
    try:
        dll = load_dll(a.dll)
        ver = dll.hub_version().decode()
        ok("DLL 可加载", True, ver)
    except OSError as e:
        ok("DLL 可加载", False, str(e))
        print("VERIFY_FAIL")
        return 1

    rc, p = call(dll, dll.hub_health)
    ok("hub_health", rc == 0, "rc=%d %s" % (rc, json.dumps(p, ensure_ascii=False)[:80]))
    if rc == -3:
        print("→ 这台机器没装管控中心，先装一次（或设置 XIAOKANG_HUB_DLL 指到正确的 DLL）")

    rc, p = call(dll, dll.hub_state, a.app.encode())
    ok("hub_state", rc == 0 and isinstance(p, dict),
       "rc=%d logged=%s capsule=%s" % (rc, p.get("logged"), p.get("capsule")))

    rc, p = call(dll, dll.hub_auth)
    ok("hub_auth（读 state.json）", rc in (0, -6),
       "rc=%d %s" % (rc, ("phone=%s token_len=%d" % (p.get("phone"), len(p.get("token") or ""))) if rc == 0 else p.get("err")))
    if rc == -6:
        print("→ state.json 不存在：这台机器没登录过管控中心，属正常")

    rc, p = call(dll, dll.hub_call, b"GET", b"/health", None)
    ok("hub_call(/health)", rc == 0, "rc=%d" % rc)

    if not a.no_open:
        rc, p = call(dll, dll.hub_open, a.app.encode(), a.action.encode())
        ok("hub_open", rc == 0, "rc=%d %s" % (rc, json.dumps(p, ensure_ascii=False)[:80]))
    else:
        print("SKIP hub_open（--no-open）")

    print("VERIFY_ALL_PASS" if not fails else "VERIFY_FAIL=%d" % fails)
    return 0 if not fails else 1


if __name__ == "__main__":
    raise SystemExit(main())
