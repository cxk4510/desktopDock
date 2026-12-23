# Python 接入示例（ctypes，不需要装包）
import ctypes, json, os

dll = ctypes.CDLL(os.path.join(os.path.dirname(__file__), "hub_bridge64.dll"))
for name, argc in (("hub_open", 4), ("hub_state", 3), ("hub_health", 2), ("hub_shutdown", 2)):
    getattr(dll, name).restype = ctypes.c_int

def _call(fn, *args):
    buf = ctypes.create_string_buffer(8192)
    rc = fn(*args, buf, ctypes.sizeof(buf)) if fn.argtypes else fn(*args, buf, ctypes.sizeof(buf))
    return rc, json.loads(buf.value.decode("utf-8") or "{}")

dll.hub_open.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_char_p, ctypes.c_int]
dll.hub_state.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_int]
dll.hub_health.argtypes = [ctypes.c_char_p, ctypes.c_int]

print(_call(dll.hub_health))
print(_call(dll.hub_open, b"desktopdock", b"main"))
print(_call(dll.hub_state, b"desktopdock"))


# ---- 游客报到（guest_devices：设备×软件）——启动时调一次（2026-12-13 新增）----
# ctypes 场景直接 HTTPS 到 license-server（DLL 的 hub_call 只通本地管控中心）：
import urllib.request, uuid, os as _os
_dev_file = _os.path.join(_os.path.dirname(__file__), "device-id.txt")
_dev = open(_dev_file).read().strip() if _os.path.isfile(_dev_file) else "dev-" + str(uuid.uuid4())
_body = __import__("json").dumps({"deviceId": _dev, "softwareCode": "desktopdock"}).encode("utf-8")
_r = urllib.request.Request(
    "https://1498060077-gwz846b726.ap-shanghai.tencentscf.com/api/v1/guest/hello",
    data=_body, headers={"Content-Type": "application/json"}, method="POST")
_out = __import__("json").loads(urllib.request.urlopen(_r, timeout=6).read().decode("utf-8"))
print("guest hello:", _out)
if _out.get("deviceId"):   # 服务端权威 deviceId → 回写（重装找回身份）
    open(_dev_file, "w").write(str(_out["deviceId"]))
