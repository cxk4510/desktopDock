# -*- coding: utf-8 -*-
"""账号 / 权益 —— **一切以小康管控中心为准**（2026-12-21 接入嵌入桥）。

★ 口径变化（对齐管控中心 SDK 1.2.1 README 第 1、2 节 + 文件管家现状范本）：
    登录 / 注册 / 充值 / 买断 / 试用 / 邀请奖励 —— **全部只在管控中心里**，
    软件侧一律不再出现（不弹登录窗、不做兑换、不收邀请码）。
    这里只做「读」：
        登录态  → hub.auth()      读管控中心 state.json（token 归管控中心管）
        权益    → hub.backend("GET", "/api/v1/catalog")，token 由 DLL 自动带
        收费态  → hub.backend("GET", "/api/v1/charge/state")
    软件里唯一的账号入口是**「管控中心」按钮**（app.open_hub）。

★ 本地 account.json 退化成**纯缓存**（权益镜像 + 启动统计标记）：
    登录态**不存本地** —— 本地存一份会和管控中心打架（用户要求两端同身份）。
    这也顺带解决了以前的坑：软件侧"登出"会把管控中心的登录态搞乱。

★ 离线兜底：管控中心/后端都不可达时，account.json 里的旧权益仍可用于
    「不误伤用户」的判断（已拥有的皮肤照旧能穿），但**不会**新造权益。
"""
import json
import os
import threading
import time

from PySide6.QtCore import QObject

import config
import hub


def parse_expiry_ts(v) -> float:
    """后端 expiresAt → 秒级时间戳。ISO 字符串（2026-12-15T23:59:59）/数字都认；
    解析不了返回 0（当作没到期）。"""
    s = str(v or "").strip()
    if not s:
        return 0.0
    try:
        from datetime import datetime
        return float(datetime.fromisoformat(s).timestamp())
    except Exception:
        pass
    try:
        return float(s)
    except Exception:
        return 0.0


DEFAULT = {
    "logged_in": False,      # ★ 本地镜像（真实来源 = 管控中心），仅供离线兜底
    "nick": "",
    "permanent": False,      # 软件本体买断（本地镜像）
    "phone": "",
    "trial": {},             # key -> 到期时间戳（本地镜像）
    "profile": {},
    "free_until": 0.0,       # > now 表示全站限免（本地兜底）
    "charge_cache": {},      # 服务端收费开关缓存（A 类）
}

#: 登录态缓存秒数（管控中心那边改动频率极低，缓存一下少读几次文件）
_AUTH_TTL = 3.0


class Account(QObject):
    """账号视图：**只读**管控中心，不在软件侧做任何交易。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        # ⚠️ 跟随 DESKTOPDOCK_CONFIG：测试指向临时 settings 时，账号缓存也落在
        #    同一个临时目录 —— 绝不能写进用户真实的 account.json。
        self.path = os.path.join(os.path.dirname(config.config_path()),
                                 "account.json")
        self.d = dict(DEFAULT)
        self._auth = {}
        self._auth_at = 0.0
        self._auth_lock = threading.Lock()   # UI 线程/后台线程都会来 refresh
        self.load()

    # ---------------------------------------------------------- 本地缓存
    def load(self):
        try:
            with open(self.path, "r", encoding="utf-8") as f:
                raw = json.load(f)
            if isinstance(raw, dict):
                for k, v in raw.items():
                    self.d[k] = v
        except Exception:
            pass
        # 首次启动给 7 天限免（本地兜底；服务端 chargeEnabled 优先）
        if not self.d.get("free_until"):
            self.d["free_until"] = time.time() + 7 * 86400
            self.save()
        # 登录态以管控中心为准：本地标记不作数（避免两端打架）
        self.d["logged_in"] = False

    def save(self):
        try:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            with open(self.path, "w", encoding="utf-8") as f:
                json.dump(self.d, f, ensure_ascii=False, indent=2)
        except Exception:
            pass

    # ---------------------------------------------------------- 管控中心登录态
    def refresh(self, force: bool = False) -> dict:
        """读管控中心登录态（hub_auth）并同步到本地镜像。

        ★ 加锁：UI 线程（顶栏头像/皮肤窗）和后台线程（启动同步）都会进来，
          不锁的话两个线程同时过 TTL 检查 → 重复读桥 + 镜像交错写。
        """
        with self._auth_lock:
            now = time.time()
            if not force and self._auth and (now - self._auth_at) < _AUTH_TTL:
                return self._auth
            try:
                a = hub.auth()
            except Exception:
                a = {}
            self._auth = a if isinstance(a, dict) else {}
            self._auth_at = now
            tok = str(self._auth.get("token") or "")
            self.d["logged_in"] = bool(tok)
            if tok:
                self.d["nick"] = str(self._auth.get("nickname")
                                     or self.d.get("nick") or "")
                self.d["phone"] = str(self._auth.get("phone")
                                      or self.d.get("phone") or "")
                try:
                    self.d["points"] = float(
                        self._auth.get("rongdian_balance") or 0.0)
                except Exception:
                    pass
                code = str(self._auth.get("invite_code") or "")
                if code:
                    self.d["invite_code"] = code
            else:
                # 管控中心那边没登录 → 本地身份标记作废（权益镜像保留）
                self.d["logged_in"] = False
                self.d["nick"] = ""
                self.d["phone"] = ""
            return self._auth

    @property
    def auth(self) -> dict:
        """管控中心 state.json 的原始内容（entitlements 等）。"""
        self.refresh()
        return dict(self._auth)

    # ---------------------------------------------------------- 状态
    @property
    def logged_in(self) -> bool:
        self.refresh()
        return bool(self.d.get("logged_in"))

    @property
    def nick(self) -> str:
        self.refresh()
        return str(self.d.get("nick") or "")

    def is_free_mode(self) -> bool:
        """限免中：全功能开放。

        以服务端 /charge/state 为准（backend 走嵌入桥拉）：
          chargeEnabled=1（收费）→ 不是限免；=0（限免）→ 限免；
          没有后端数据（离线）→ 才用本地 free_until 兜底。
        """
        cc = self.d.get("charge_cache")
        if isinstance(cc, dict) and "chargeEnabled" in cc:
            ce = cc.get("chargeEnabled")
            if ce == 1:
                return False
            if ce == 0:
                return True
        return time.time() < float(self.d.get("free_until") or 0)

    # ---------------------------------------------------------- 权益缓存
    def cache_owned(self, software=None):
        """把 catalog 里**软件本体**的权益落到本地镜像（遮罩判定用）。

        ★ 2026-12-22 皮肤全部免费写死后，catalog 的皮肤条目不再消费，
          这里只保留 software 那一行（permanent / trial["permanent"]）。
        ★ 限免期间绝不写：服务端 usable 在限免时被伪造成 true，写进缓存
          = 限免结束后白嫖。试用（source=="trial"）不算买断。
        """
        if self.is_free_mode():
            return
        if isinstance(software, dict) and software.get("owned") is not None:
            src_sw = str(software.get("source") or "")
            is_trial = src_sw == "trial"
            self.d["permanent"] = bool(software.get("owned")) and not is_trial
            if is_trial:
                exp = parse_expiry_ts(software.get("expiresAt"))
                if exp > 0:
                    self.d.setdefault("trial", {})["permanent"] = exp
        self.save()

    # ---------------------------------------------------------- 登出
    def logout(self):
        """退出登录：**在管控中心做**（软件侧不能动共享登录态）。

        这里只把本地镜像的身份标记清掉，并提示去管控中心。
        """
        self.d["logged_in"] = False
        self.d["nick"] = ""
        self.d["phone"] = ""
        self.save()
        return False
