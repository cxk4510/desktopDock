r"""license-server 客户端（浮桌岛 · 对齐《新软件接入-缓存与接口调用规范》2026-11-27）。

★ 2026-12-21 起接入**小康管控中心嵌入桥**（hub.py / hub_bridge64.dll）：
  登录态、皮肤权益（catalog）、收费状态一律**先走管控中心**（token 由管控中心
  持有，DLL 自动带上），拿不到才退回本文件的 urllib 直连（老路径兜底）。
  ★ 铁律：交易类接口（登录/注册/短信/充值/下单/试用/邀请码/反馈）**已全部
    移除** —— 它们只在管控中心里，软件侧不出现（管控中心 SDK README 第 1 节）。

数据分四类，取法完全不同（务必按类走，别混）：
  A 收费判断  /charge/state —— 每天首次拉一次，按自然日缓存，0 点强刷；只此一个接口。
  B 用户身份  登录态/权益 —— 登录态在**管控中心**（state.json），软件只读不写。
  C 价格      /catalog 价格 —— 显示时实时查，绝不进缓存。
  D 启动统计  /logs —— 只报「每日首次启动 / 首次打开软件」，本机去重。

并发去重：charge 用 _charge_req、日志用 _log_inflight。
GET 加 no-cache + 时间戳，打穿网关磁盘缓存（防 ETag 缓存住旧价）。
失败一律返回 None → 调用方走离线兜底，网络问题绝不把界面搞挂。
环境变量 DESKTOPDOCK_OFFLINE=1 可强制离线（测试用）。
"""
import json
import os
import threading
import uuid

import config as _cfg

import hub

_TIMEOUT = 4
_lock = threading.Lock()
_charge_req = None          # A 类：charge/state 并发去重（threading.Event + 结果）
_charge_req_guard = threading.Lock()
_log_inflight = 0           # D 类：日志并发上限，防雪崩
_log_guard = threading.Lock()
_cfgobj = None
_state = {"token": "", "phone": "", "nick": "", "charge": None,
          "catalog": None, "referral": None, "points": None,
          "user": None, "invite_code": "", "offline": None,
          # ★ 401/session_expired 标记：登录态还在本地、但服务端已经不认了。
          #   弹窗据此提示"登录已过期，请重新登录"，别只显示一个「—」。
          "expired": False}


def _config():
    global _cfgobj
    if _cfgobj is None:
        _cfgobj = _cfg.Config()
    return _cfgobj


def enabled(cfg=None) -> bool:
    """后端可用开关（离线模式/测试强制关）。"""
    if os.environ.get("DESKTOPDOCK_OFFLINE") == "1":
        return False
    c = cfg or _config()
    return not bool(c.get("offline", False))


def offline_forced() -> bool:
    """后端这次尝试失败过 → 本会话按离线走（避免每次点都白等 4 秒）。"""
    with _lock:
        return _state["offline"] is True


def mark_offline():
    with _lock:
        _state["offline"] = True


def snapshot() -> dict:
    with _lock:
        return dict(_state)


def load_token(acc=None):
    """登录态**以管控中心为准**：把 hub_auth 里的 token 记进内存快照。

    ★ 软件侧不存 token（本地存一份会和管控中心打架）；这里只是给
      urllib 老路径（公告/版本/日志）用一下，必要时自动带上。
    """
    try:
        a = hub.auth()
    except Exception:
        a = {}
    tok = str(a.get("token") or "")
    with _lock:
        _state["token"] = tok
        _state["phone"] = str(a.get("phone") or "")
        _state["nick"] = str(a.get("nickname") or "")
        _state["expired"] = False
    return tok




def _device_id() -> str:
    try:
        import winreg
        k = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                           r"SOFTWARE\Microsoft\Cryptography")
        v, _ = winreg.QueryValueEx(k, "MachineGuid")
        return str(v)
    except Exception:
        return uuid.uuid4().hex


def _headers(token: bool) -> dict:
    h = {"Content-Type": "application/json", "X-Device-Id": _device_id()}
    with _lock:
        tok = _state["token"]
    if token and tok:
        h["Authorization"] = "Bearer " + tok
    return h


def _http(method, path, body=None, token=False, timeout=_TIMEOUT,
          system=False):
    import urllib.request
    import urllib.error
    url = (_config().get("backend_url") or "").rstrip("/") + path
    if not url.startswith("http"):
        return False, 0, None
    # GET 打穿网关/磁盘缓存：限免调价后旧价绝不能被 ETag 缓存住（文档坑 4/C 类）
    if method.upper() == "GET":
        sep = "&" if "?" in url else "?"
        import time as _t
        url = f"{url}{sep}_t={int(_t.time() * 1000)}"
    data = json.dumps(body).encode() if body is not None else None
    headers = _headers(token)
    if method.upper() == "GET":
        headers["Cache-Control"] = "no-cache"
        headers["Pragma"] = "no-cache"
    req = urllib.request.Request(url, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read().decode("utf-8", "replace")
            return True, r.status, json.loads(raw) if raw else {}
    except urllib.error.HTTPError as e:
        if e.code == 401 and not system:
            _unauthorized()                 # token 失效 → 清本地回登录态（系统请求除外）
        try:
            raw = e.read().decode("utf-8", "replace")
            return False, e.code, json.loads(raw) if raw else {}
        except Exception:
            return False, e.code, None
    except Exception:
        if not system:          # 系统请求（日志/探活）失败 ≠ 后端不可用
            mark_offline()      # 业务请求网络/超时 → 本会话按离线兜底
        return False, 0, None


def _unauthorized():
    """401：token 失效 → 清内存令牌，回登录态（不写盘，交给上层 account.logout）。"""
    with _lock:
        _state["token"] = ""
        _state["phone"] = ""
        _state["nick"] = ""
        _state["charge"] = None
        _state["user"] = None
        _state["invite_code"] = ""
        _state["expired"] = True


def _sw() -> str:
    return _config().get("software_code", "desktopdock")


def check_update(cfg=None):
    """系统：GET /app/version —— 分享弹窗的下载地址从这拿（packageUrl 优先，回退 downloadUrl）。

    和文件管家同款：绝不写死 gitee 地址；后台没发版本时返回 None，
    调用方显示「暂未获取到下载地址，稍后重试」。

    ⚠️ 版本号只写 _cfg.APP_VERSION（模块别名）—— 本文件**没有** import config，
      写成 config.APP_VERSION 会当场 NameError，被上层吞掉后表现为
      「暂未发现新版本」（2026-12-09 实测）。
    """
    if not enabled(cfg):
        return None
    ok, st, b = _http("GET", f"/api/v1/app/version?softwareCode={_sw()}"
                      f"&current={_cfg.APP_VERSION}", system=True)
    if ok and isinstance(b, dict):
        d = b.get("data") if isinstance(b.get("data"), dict) else b
        return d
    return None






def charge_state(cfg=None):
    """收费/限免状态。

    ★ 先走管控中心（嵌入桥直连后端，token 自动带）；拿不到才退回 urllib。
    """
    if not enabled(cfg):
        return None
    path = f"/api/v1/charge/state?softwareCode={_sw()}"
    try:
        b = hub.backend("GET", path)
        if isinstance(b, dict) and "chargeEnabled" in b:
            with _lock:
                _state["charge"] = b
                _state["offline"] = False
            return b
    except Exception:
        pass
    ok, st, b = _http("GET", path, token=True)
    if ok and isinstance(b, dict):
        with _lock:
            _state["charge"] = b
            _state["offline"] = False
        return b
    return None


def _charge_identity(acc) -> int:
    """当前身份：游客=0，已登录=1。身份变化 → 缓存作废（文档 B 类）。

    ★ 登录态以**管控中心**为准（account.logged_in 会去读桥），
      没有该属性时（测试用的替身）退回 d["logged_in"]。
    """
    try:
        if acc is not None:
            logged = getattr(acc, "logged_in", None)
            if logged is None:
                logged = acc.d.get("logged_in")
            if logged:
                return 1
    except Exception:
        pass
    with _lock:
        return 1 if _state.get("token") else 0


def charge_cached(cfg=None, acc=None):
    """A 类：收费/限免判断 —— 每天首次拉一次，按自然日缓存；当天再点 0 请求。

    缓存落在 account.json 的 charge_cache（含 software_code/date/guest/chargeEnabled）。
    guest 参与校验：登录/退出身份变了就强制重拉，游客态和登录态不共用。
    并发去重：同一时刻只放一个 /charge/state，其他线程等它（5 秒超时兜底）。
    """
    import time as _t
    c = cfg or _config()
    a = acc
    if a is None:
        return charge_state(c) if enabled(c) else None
    sw = c.get("software_code", "desktopdock")
    d = a.d
    cache = d.get("charge_cache") if isinstance(d.get("charge_cache"),
                                             dict) else {}
    today = _t.strftime("%Y-%m-%d")
    ident = _charge_identity(a)
    if (cache.get("software_code") == sw and cache.get("date") == today
            and cache.get("guest", 0) == ident and "chargeEnabled" in cache):
        out = dict(cache)
        out["source"] = "cache"
        with _lock:
            _state["charge"] = out
        return out
    # 并发去重：同一时刻只放一个 /charge/state，其余线程等同一个 Event
    global _charge_req
    with _charge_req_guard:
        if _charge_req is not None:
            ev = _charge_req
            leader = False
        else:
            ev = threading.Event()
            ev.result = None
            _charge_req = ev
            leader = True
    if leader:
        try:
            try:
                ev.result = charge_state(c) if enabled(c) else None
            except Exception:
                ev.result = None
        finally:
            ev.set()
            with _charge_req_guard:
                if _charge_req is ev:
                    _charge_req = None
        live = ev.result
    else:
        if ev.wait(timeout=5):
            live = ev.result
        else:
            live = None
    if live and isinstance(live.get("chargeEnabled"), int):
        cache = {"software_code": sw, "date": today, "guest": ident,
                 "chargeEnabled": live.get("chargeEnabled"),
                 "chargeDefault": live.get("chargeDefault"),
                 "at": _t.time()}
        d["charge_cache"] = cache
        try:
            a.save()
        except Exception:
            pass
        out = dict(live)
        out["source"] = "api"
        with _lock:
            _state["charge"] = out
        return out
    # 网络失败：用过期缓存兜底（总比误判好）
    if "chargeEnabled" in cache:
        out = dict(cache)
        out["source"] = "cache-stale"
        with _lock:
            _state["charge"] = out
        return out
    return None


def refresh_charge_now(cfg=None, acc=None) -> dict | None:
    """0 点定时器用：无视缓存强制拉一次并更新本地缓存。"""
    if not enabled(cfg):
        return None
    live = charge_state(cfg)
    if live and isinstance(live.get("chargeEnabled"), int):
        c = cfg or _config()
        sw = c.get("software_code", "desktopdock")
        import time as _t
        cache = {"software_code": sw, "date": _t.strftime("%Y-%m-%d"),
                 "guest": _charge_identity(acc),
                 "chargeEnabled": live.get("chargeEnabled"),
                 "chargeDefault": live.get("chargeDefault"),
                 "at": _t.time()}
        if acc is not None:
            acc.d["charge_cache"] = cache
            try:
                acc.save()
            except Exception:
                pass
        out = dict(live)
        out["source"] = "api"
        with _lock:
            _state["charge"] = out
        return out
    return None


def catalog(cfg=None, timeout=6.0):
    """拉目录（皮肤价格/权益）。

    ★ 走管控中心（hub_backend 直连后端，token 自动带）—— 登录过的用户在
      管控中心登录过，这里拿到的就是**同一个身份**的权益。
    失败再退回 urllib 老路径（老 token / 未装管控中心时兜底）。

    ⚠️ 超时以前只有 2.5s：冷启动/弱网时首包稍慢就超时 → 皮肤窗整片显示
    「获取失败」。现在统一 6s，并且失败重试一次（认证类错误不重试）。
    """
    if not enabled(cfg):
        return None
    try:
        b = hub.backend("GET", "/api/v1/catalog")
        if isinstance(b, dict) and b.get("items") is not None:
            with _lock:
                _state["catalog"] = b
                _state["offline"] = False
            return b
    except Exception:
        pass
    last_st = 0
    for attempt in (1, 2):
        ok, st, b = _http("GET", "/api/v1/catalog", token=True, timeout=timeout)
        if ok and isinstance(b, dict):
            with _lock:
                _state["catalog"] = b
                _state["offline"] = False
            return b
        last_st = st
        if st in (401, 403):
            break                       # 登录失效：重试也一样，交给上层提示
        if attempt == 1:
            continue                    # 网络类失败：再试一次
    try:
        import config as _cfgmod
        _cfgmod.debug_log("catalog failed: status=%s" % last_st)
    except Exception:
        pass
    return None




def software_row():
    """catalog 里本软件那一行（含 effectivePrice/owned/chargeEnabled）。"""
    with _lock:
        cat = _state["catalog"]
    if not isinstance(cat, dict):
        return None
    lst = cat.get("items")
    if not isinstance(lst, list):
        return None
    sw = _sw()
    for s in lst:
        if isinstance(s, dict) and s.get("code") == sw:
            return s
    return None


























def log_event(action: str, detail: str = ""):
    """D 类：启动统计 + 钱相关日志上报。失败静默，并发上限 20，绝不卡业务。"""
    global _log_inflight
    if not enabled() or not action:
        return
    with _log_guard:
        if _log_inflight >= 20:
            return
        _log_inflight += 1
    try:
        body = {"action": str(action)[:64], "detail": str(detail or "")[:500],
                "softwareCode": _sw(), "device": _device_id()}
        _http("POST", "/api/v1/logs", body, timeout=3, system=True)
    except Exception:
        pass
    finally:
        with _log_guard:
            _log_inflight -= 1


def action_name_of(method: str, path: str) -> str:
    """只给钱相关操作记日志（文档：登录/切皮肤等功能性操作一律不记）。"""
    p0 = str(path or "").split("?")[0]
    if str(method).upper() == "POST":
        if p0 == "/api/v1/orders":
            return "创建订单（充值 / 购买）"
        if p0 == "/api/v1/trial/start":
            return "开始免费试用"
    return ""










def guest_hello():
    """游客报到（启动时调一次）：一行 = 设备 × 软件，服务端缺了自动补。

    ★ 走管控中心的嵌入桥（DLL 直连后端，不用管控中心在跑）；
      拿不到再退回 urllib。尽力而为：失败静默，不影响界面。
    """
    if not enabled():
        return None
    try:
        b = hub.guest_hello()
        if isinstance(b, dict) and b.get("ok"):
            with _lock:
                _state["offline"] = False
            return b
    except Exception:
        pass
    ok, st, b = _http("POST", "/api/v1/guest/hello",
                      {"deviceId": _device_id(), "softwareCode": _sw()},
                      system=True)
    if ok and isinstance(b, dict):
        with _lock:
            _state["offline"] = False
        return b
    return None




# ---------------------------------------------------------------- 公告
# （交流群 / 意见反馈 / 软件推荐 / 充值 / 下单 / 试用 / 邀请码 —— 全部在管控中心，
#   软件侧不再实现，见管控中心 SDK README 第 1 节「基础档禁止出现」。）


def announcements(cfg=None):
    """官网公告：GET /api/v1/setting/announcements?softwareCode=xxx

    返回 list[{id,title,body,date,level}]（已按 targets 过滤、按 id 倒序）；
    失败返回 None（调用方静默，不影响使用）。
    """
    if not enabled(cfg):
        return None
    ok, st, b = _http("GET",
                      f"/api/v1/setting/announcements?softwareCode={_sw()}",
                      system=True, timeout=8.0)
    if not (ok and isinstance(b, dict)):
        return None
    raw = b.get("items")
    if raw is None and isinstance(b.get("data"), dict):
        raw = b["data"].get("items")
    if not isinstance(raw, list):
        return None
    sw = _sw()
    out = []
    for it in raw:
        if not isinstance(it, dict) or not it.get("id"):
            continue
        tg = it.get("targets")
        # targets 不填/空 = 所有软件；填了只发给列表里的软件
        if isinstance(tg, list) and tg and sw not in [str(x) for x in tg]:
            continue
        lv = str(it.get("level") or "").lower()
        out.append({
            "id": str(it.get("id")),
            "title": str(it.get("title") or "公告"),
            "body": str(it.get("body") or ""),
            "date": str(it.get("date") or ""),
            "level": lv if lv in ("important", "medium") else "normal",
        })
    out.sort(key=lambda x: x["id"], reverse=True)
    return out[:50]
