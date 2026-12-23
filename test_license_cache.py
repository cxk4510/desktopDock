# -*- coding: utf-8 -*-
"""缓存与接口调用规范探针（对齐《新软件接入-缓存与接口调用规范》验收清单）。

★ 2026-12-21 接入小康管控中心后，本探针同步更新：
    · 皮肤目录 / 收费状态 / 用户身份 **一律先走管控中心**（hub_backend，
      token 由管控中心自动带）→ 这里把 backend.hub 整个换成假实现，
      保证不碰真网络；
    · 交易类接口（登录/注册/短信/充值/下单/试用/邀请码/反馈）**已从软件侧
      移除** → 最后一节专门盯这条红线。

不碰真实账号/后端：DESKTOPDOCK_CONFIG 指向临时目录 + 打桩 backend._http。
运行：python test_license_cache.py
"""
import os
import sys
import tempfile
import threading

_TMP = tempfile.mkdtemp(prefix="ddlicense_")
os.environ["DESKTOPDOCK_CONFIG"] = os.path.join(_TMP, "settings.json")
os.environ["DESKTOPDOCK_OFFLINE"] = "0"        # 打桩 _http，不走真实网络
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import config
import backend
import account

PASS = []
FAIL = []


def check(name, ok, extra=""):
    (PASS if ok else FAIL).append(name)
    print(("  ok   " if ok else "  FAIL ") + name + (("  | " + str(extra)) if not ok and extra else ""))


class FakeAcc:
    """最小 account 替身：有 .d 与 .save()。"""
    def __init__(self, d=None):
        self.d = dict(d or {})
        self.saves = 0

    def save(self):
        self.saves += 1


class FakeHub:
    """管控中心嵌入桥的假实现（backend 只用它做 catalog/charge/me/guest）。"""

    def __init__(self):
        self.calls = []
        self.catalog = None
        self.charge = None
        self.me = None
        self.auth = {"token": "", "nickname": "", "phone": "",
                     "rongdian_balance": 0.0, "invite_code": "",
                     "entitlements": {"softwares": {}}}

    # --- hub.py 的 API 形状
    def backend(self, method, path, body=None):
        self.calls.append((method, path, body))
        if path.startswith("/api/v1/catalog"):
            if self.catalog is None:
                raise RuntimeError("hub_catalog_unavailable")
            return self.catalog
        if path.startswith("/api/v1/charge/state"):
            if self.charge is None:
                raise RuntimeError("hub_charge_unavailable")
            return self.charge
        if path.startswith("/api/v1/auth/me"):
            if self.me is None:
                raise RuntimeError("hub_me_unavailable")
            return self.me
        raise RuntimeError("hub_unexpected:" + path)

    def auth(self):
        return dict(self.auth)

    def guest_hello(self):
        self.calls.append(("POST", "/api/v1/guest/hello", None))
        return {"ok": True, "deviceId": "dev-test", "registered": 0}


def setup(hub=None):
    backend._cfgobj = config.Config()
    backend._cfgobj["backend_url"] = "https://example.invalid"
    backend._cfgobj["offline"] = False
    backend._state["offline"] = False
    backend._state["token"] = ""
    backend._charge_req = None
    backend.hub = hub if hub is not None else FakeHub()


def stub_http(responses):
    """打桩 _http：返回队列里的响应，并记录所有调用。"""
    calls = []

    def fake(method, path, body=None, token=False, timeout=backend._TIMEOUT):
        calls.append((method, path, body))
        r = responses.pop(0) if responses else (True, 200, {})
        return r
    backend._http = fake
    return calls


print("[1] A 类：charge/state 自然日缓存 + 0 请求")
setup()
LIVE = (True, 200, {"chargeEnabled": 1, "chargeDefault": 1, "guest": 1})
calls = stub_http([LIVE])
acc = FakeAcc({"logged_in": True})
r1 = backend.charge_cached(backend._cfgobj, acc)
r2 = backend.charge_cached(backend._cfgobj, acc)
check("当天只打一次 /charge/state", len(calls) == 1, calls)
check("第二次读缓存 0 请求、标记 source=cache",
      r2 and r2.get("source") == "cache", r2)
check("缓存写入 software_code/date/guest/chargeEnabled",
      all(k in acc.d.get("charge_cache", {}) for k in
          ("software_code", "date", "guest", "chargeEnabled")),
      acc.d.get("charge_cache"))
check("chargeEnabled=1 收费、不是免费", r1 and r1.get("chargeEnabled") == 1)
check("没有调用废弃的 /charge/default",
      not any("charge/default" in p for _, p, _ in calls))

print("[2] A 类：跨天 / 身份变化强制重拉")
acc.d["charge_cache"]["date"] = "2000-01-01"
calls = stub_http([LIVE])
backend.charge_cached(backend._cfgobj, acc)
check("跨天强制重拉一次", len(calls) == 1, calls)
acc.d["charge_cache"]["date"] = __import__("time").strftime("%Y-%m-%d")
acc.d["charge_cache"]["guest"] = 0            # 上次游客态
backend._state["token"] = "t"                 # 这次登录态
acc.d["logged_in"] = True
calls = stub_http([LIVE])
backend.charge_cached(backend._cfgobj, acc)
check("身份变化（游客→登录）缓存失效重拉", len(calls) == 1, calls)

print("[3] A 类：并发去重（多线程只打一次）")
setup()
calls = stub_http([LIVE] * 8)


def _one():
    backend.charge_cached(backend._cfgobj, acc2)


acc2 = FakeAcc({"logged_in": True})
ths = [threading.Thread(target=_one) for _ in range(8)]
for t in ths:
    t.start()
for t in ths:
    t.join(timeout=8)
check("8 线程并发只打 1 次 charge/state", len(calls) == 1, calls)

print("[4] B 类：限免期间不写软件本体权益缓存（皮肤已免费，只判 software 行）")
setup()
a = account.Account()
a.d["free_until"] = __import__("time").time() + 86400
a.d["permanent"] = False
a.cache_owned({"code": "desktopdock", "owned": True, "source": None})
check("限免期 permanent 不被写入", not a.d["permanent"], a.d["permanent"])
a.d["free_until"] = 0
a.cache_owned({"code": "desktopdock", "owned": True, "source": None})
check("非限免期正常写入软件本体权益", a.d["permanent"] is True, a.d["permanent"])
a.cache_owned({"code": "desktopdock", "owned": True, "source": "trial",
               "expiresAt": "2027-01-01T23:59:59"})
check("试用不算买断（permanent=False，只记到期）",
      a.d["permanent"] is False
      and float((a.d.get("trial") or {}).get("permanent") or 0) > 0,
      (a.d["permanent"], a.d.get("trial")))

print("[5] B 类：登录态归管控中心，软件侧不存 token、不调 /auth/logout")
setup()
calls = stub_http([(True, 200, {})])
backend._state["token"] = "tok"
a.d["charge_cache"] = {"date": "2026-11-27", "chargeEnabled": 1}
a.d["logged_in"] = True
a.logout()
check("软件侧退出**不**调 /auth/logout（会话归管控中心）",
      not any("auth/logout" in p for _, p, _ in calls), calls)
check("退出清本地身份标记", a.d.get("logged_in") is False)
check("退出清昵称/手机号", a.d.get("nick") == "" and a.d.get("phone") == "")
check("账号模块不再有本地登录/注册/兑换接口",
      not hasattr(a, "register_phone") and not hasattr(a, "redeem")
      and not hasattr(a, "buy") and not hasattr(a, "trial")
      and not hasattr(a, "cache_referral") and not hasattr(a, "cache_server_user"))

print("[6] C 类：价格不进缓存（皮肤免费后余额/价格都不进 account.json）")
setup()
calls = stub_http([(True, 200, {"pointsBalance": 88})])
check("余额不写 account/本地缓存字段",
      not any("points" in k and "cache" in k for k in a.d), list(a.d))
check("catalog 价格只内存、不落 account.json",
      "catalog" not in a.d and "price" not in a.d, list(a.d))

print("[8] D 类：日志只报启动统计")
setup()
calls = stub_http([])
backend.log_event("每日首次启动", "2026-11-27")
backend.log_event("打开设置页", "")            # 功能性操作：探针直接调也不该拦
check("日志 POST /api/v1/logs", all(p == "/api/v1/logs" for _, p, _ in calls), calls)
check("功能性操作不强刷日志", backend.action_name_of("GET", "/api/v1/charge/state") == "")

print("[9] ★ 目录走管控中心（token 自动带，失败才退回 urllib）")
hub = FakeHub()
hub.catalog = {"items": [{"code": "desktopdock", "name": "浮桌岛",
                          "owned": True, "usable": True,
                          "items": [{"code": "skin_cream", "name": "奶油白",
                                     "owned": True, "usable": True,
                                     "free": True, "price": 0.0}]}]}
setup(hub)
calls = stub_http([])
cat = backend.catalog(backend._cfgobj)
check("目录从管控中心拿到", bool(cat and cat.get("items")), cat)
check("走的是 hub_backend（没打 urllib）",
      any(p == "/api/v1/catalog" for _, p, _ in hub.calls), hub.calls)
check("urllib 一次都没打", len(calls) == 0, calls)
check("能取到本软件那一行（遮罩权益镜像用）",
      (backend.software_row() or {}).get("code") == "desktopdock",
      backend.software_row())
# 管控中心拿不到 → 退回 urllib 老路径
hub2 = FakeHub()
setup(hub2)
calls = stub_http([(True, 200, {"items": [{"code": "desktopdock",
                                           "items": [{"code": "skin_x"}]}]})])
cat2 = backend.catalog(backend._cfgobj)
check("管控中心不可用时退回 urllib", bool(cat2) and len(calls) == 1, (cat2, calls))

print("[10] 系统请求绝不能连累业务")
setup()
def fail_http(method, path, body=None, token=False, timeout=0, system=False):
    return (False, 401, {"error": "unauthorized"})
backend._http = fail_http
backend._state["token"] = "tok"
backend._state["offline"] = False
backend.log_event("每日首次启动", "2026-11-27")
check("日志 401 不清业务 token", backend._state["token"] == "tok")
check("日志失败不打离线标记", backend._state["offline"] is False)
backend.guest_hello()
check("探活失败不打离线标记", backend._state["offline"] is False)

print("[11] ★ 红线：软件侧不再有交易类接口（全部在管控中心）")
gone = ["login", "register", "sms_send", "reset_password", "auth_check",
        "create_order", "order_status", "trial_start", "apply_referral",
        "referral_info", "ai_pricing", "feedback_submit", "qq_group",
        "recommend", "logout", "user_row", "user_balance", "me",
        "asset_url", "software_meta", "save_token", "catalog_items"]
left = [n for n in gone if hasattr(backend, n)]
check("backend 里没有交易/账号接口", not left, left)
gone_ui = ["login_dialog", "user_dialog", "qr_pay_dialog", "share_dialog",
           "recommend_dialog", "community_dialog", "feedback_dialog",
           "qr_code"]
import os as _os
left_ui = [n for n in gone_ui
           if _os.path.isfile(_os.path.join(_os.path.dirname(
               _os.path.abspath(__file__)), "widgets", n + ".py"))]
check("交易相关弹窗文件已删除", not left_ui, left_ui)
gone_root = ["qv_item.py", "qv_legal.py", "qv_errors.py"]
left_root = [n for n in gone_root
             if _os.path.isfile(_os.path.join(_os.path.dirname(
                 _os.path.abspath(__file__)), n))]
check("权益状态机/法律文本/错误文案模板已删除", not left_root, left_root)

print("[12] 版本检查：不能因 NameError 被吞成『暂未发现新版本』")
setup()
calls = []
def _fake_v(method, path, body=None, token=False, timeout=0, system=False):
    calls.append((method, path, system))
    return (True, 200, {"latestVersion": "1.0.1.0",
                        "downloadUrl": "https://example.invalid/x.exe"})
backend._http = _fake_v
r = backend.check_update()
check("check_update 不抛异常", isinstance(r, dict), r)
check("请求带 current=1.0.1.0",
      any("current=1.0.1.0" in p for _, p, _ in calls), calls)
check("版本检查是系统请求（失败不连累业务）",
      bool(calls) and calls[0][2] is True, calls)
import updater
r2 = updater.check(current="1.0.0.0")
check("旧版能识别 1.0.1.0 为新版", bool(r2 and r2.get("hasUpdate")), r2)
r3 = updater.check(current="1.0.1.0")
check("新版不再提示更新", not (r3 and r3.get("hasUpdate")), r3)

print("[13] 更新暂停/续传：保留分片、Range 断点续传")
import updater
_TMPD = tempfile.mkdtemp(prefix="ddupdate_")
_dst = os.path.join(_TMPD, "setup.exe")
_data = bytes(range(256)) * 400          # 102400 字节
_real_urlopen = updater.urllib.request.urlopen
class _Resp:
    def __init__(self, data, status=200):
        self._data = data; self._pos = 0
        self.status = status
        self.headers = {"Content-Length": str(len(data))}
    def read(self, n):
        b = self._data[self._pos:self._pos + n]
        self._pos += len(b)
        return b
    def __enter__(self): return self
    def __exit__(self, *a): return False
_ranges = []
def _fake_urlopen(req, timeout=0):
    h = dict(req.headers or {})
    rng = h.get("Range") or h.get("range") or ""
    _ranges.append(rng)
    if rng.startswith("bytes="):
        off = int(rng.split("=", 1)[1].rstrip("-"))
        r = _Resp(_data[off:], status=206)
        r.headers["Content-Range"] = "bytes %d-%d/%d" % (
            off, len(_data) - 1, len(_data))
        return r
    return _Resp(_data)
updater.urllib.request.urlopen = _fake_urlopen
try:
    pause = {"paused": False}
    def _stop_after_first(done, total):
        if done >= 65536:
            pause["paused"] = True
    try:
        updater.download("https://example.invalid/setup.exe", dst=_dst,
                         on_progress=_stop_after_first, pause=pause)
        paused_ok = False
    except updater.PausedDownload as e:
        offset = int(e.args[0]); paused_ok = (65536 <= offset < len(_data))
    check("暂停时抛 PausedDownload 且带回已下字节数", paused_ok,
          offset if 'offset' in dir() else None)
    check("暂停后 .part 保留（没被删）",
          os.path.exists(_dst + ".part")
          and os.path.getsize(_dst + ".part") == offset)
    pause["paused"] = False
    path = updater.download("https://example.invalid/setup.exe", dst=_dst,
                            pause=pause, offset=offset)
    check("继续时带 Range 断点续传",
          any(r.startswith("bytes=") for r in _ranges), _ranges)
    check("续传后文件完整落盘",
          os.path.exists(path) and os.path.getsize(path) == len(_data)
          and open(path, "rb").read() == _data)
finally:
    updater.urllib.request.urlopen = _real_urlopen

print("[14] 更新体验：包类型判定 + 进度条单调")
seen = []
updater.apply_installer = lambda p: seen.append("installer") or "installer"
updater.launch_installer = lambda p: seen.append("launch") or "launch"
updater.apply("C:/tmp/浮桌岛_update.exe",
              {"downloadUrl": "https://x/desktopDock_1.0.1.0.exe"})
check("安装包按 URL 判定 → 静默安装（不是替换 exe）",
      seen[-1:] == ["installer"], seen)
updater.apply("C:/tmp/浮桌岛_update.exe",
              {"downloadUrl": "https://x/浮桌岛_绿色版.exe"})
check("单文件 exe 仍走替换式", seen[-1:] == ["launch"], seen)
check("静默安装脚本开了延迟展开",
      "setlocal enabledelayedexpansion" in updater._INSTALLER_BAT)
check("静默安装脚本去掉固定 timeout /t 2",
      "timeout /t 2" not in updater._INSTALLER_BAT)
class _FakeProg:
    def __init__(self): self.range = (0, 0); self.value = 0
    def setRange(self, a, b): self.range = (a, b)
    def setValue(self, v): self.value = v
from widgets.settings_page import SettingsPage
sp2 = SettingsPage.__new__(SettingsPage)   # 不跑 __init__，只测这一个方法
sp2.prog = _FakeProg()
sp2._prog_total = 0
sp2._prog_pct = -1
sp2._on_update_progress(35000000, 35599155)   # ~98%
high = sp2.prog.value
sp2._on_update_progress(1000, 35599155)       # 模拟不认 Range 后 done 归零
check("进度条不因 done 归零而回退", sp2.prog.value == high,
      (sp2.prog.value, high))
sp2._on_update_progress(35599155, 35599155)
check("进度条能正常走到 100", sp2.prog.value == 100, sp2.prog.value)

print("[15] ★ 嵌入桥：软件码唯一 + DLL 随包")
import hub
check("软件码只有一个（config.software_code）",
      hub.software_code() == str(config.Config().get("software_code")),
      hub.software_code())
_dll = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                     "native", "hub_bridge64.dll")
check("native/hub_bridge64.dll 在工程里（打包必带）",
      os.path.isfile(_dll), _dll)

print("\n=== 规范探针：%d/%d 通过 ===" % (len(PASS), len(PASS) + len(FAIL)))
for n in FAIL:
    print("  FAIL", n)
sys.exit(1 if FAIL else 0)
