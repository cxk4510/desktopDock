# -*- coding: utf-8 -*-
"""桌面扫描放到**后台线程**：UI 线程绝不碰磁盘 / shell / COM。

为什么必须这么改（用户反馈"有的时候会卡死"）：
- 以前 `refresh()` 在主线程里 scandir + 解析 .lnk（COM）+ 让 shell 取图标
  + 解图片缩略图。桌面上只要有一个网络快捷方式、一个云盘占位文件，或者
  某个第三方右键扩展卡住，整个界面就跟着卡住 —— 主线程被系统调用堵死，
  Qt 连重绘都做不了。
- 现在这些活全在 worker 里做，主线程只负责把结果塞进列表；worker 就算被
  系统调用拖住，界面照样能动。

图标也在这里取（`SHGetFileInfoW` + GDI 画到 32bpp DIB，再转 QImage），
**不在主线程调 QFileIconProvider** —— 那个同样会走 shell。
"""
import ctypes
import ctypes.wintypes as wt
import hashlib
import os
import threading
import time

from PySide6.QtCore import QObject, QSize, Qt, Signal
from PySide6.QtGui import QImage, QImageReader

import model
import winapi

user32 = ctypes.WinDLL("user32", use_last_error=True)
shell32 = ctypes.WinDLL("shell32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)


# ---------------------------------------------------------------- 图标磁盘缓存
# 用户（2026-12-08）："刚启动软件时 图标加载好慢，我要秒加载 不要延迟"——
# 每次冷启动内存缓存都是空的，每个图标都要走一遍 Shell 解析（慢）。
# 把提取好的 96px 图标按 (路径|mtime) 落盘成 PNG：第二次启动直接读盘，
# 一张一两毫秒，整体秒开；文件变了 key 变了自动失效。
_ICON_CACHE_SEQ = {"saves": 0}


def _icon_cache_dir() -> str:
    """图标缓存目录：配置文件同级的 iconcache/（测试走 DESKTOPDOCK_CONFIG）。"""
    try:
        from config import config_path
        base = os.path.dirname(config_path())
    except Exception:
        base = os.path.join(os.environ.get("APPDATA", ""),
                            "DesktopDock")
    d = os.path.join(base, "iconcache")
    try:
        os.makedirs(d, exist_ok=True)
        return d
    except OSError:
        return ""


def _icon_cache_key(path, mtime, tag: str = "") -> str:
    """缓存文件名。

    ★ tag 用来区分**同一文件的不同用途**：
      - ""（默认）= shell 给的文件图标；
      - "thumb"    = 图片自己解出的缩略图（预览）。
      两者必须分开存：启动秒开时清单里只有 shell 图标，如果共用一个
      key，通用"图片白纸"图标会先占位，真扫描带回的缩略图永远被跳过
      （用户 2026-12-08："图片的图标没有预览显示了，之前是可以的"）。
    """
    h = hashlib.md5()
    if tag:
        h.update(str(tag).encode("utf-8", "ignore"))
        h.update(b"|")
    h.update(str(path).encode("utf-8", "ignore"))
    h.update(b"|")
    h.update(str(int(float(mtime) * 1000)).encode())
    return h.hexdigest() + ".png"


def _icon_cache_load(path, mtime, tag: str = ""):
    d = _icon_cache_dir()
    if not d:
        return None
    p = os.path.join(d, _icon_cache_key(path, mtime, tag))
    try:
        img = QImage(p)
        if img.isNull() or img.width() <= 0:
            return None
        return img
    except Exception:
        return None


def _icon_cache_store(path, mtime, img, tag: str = "") -> None:
    d = _icon_cache_dir()
    if not d or img is None or img.isNull():
        return
    p = os.path.join(d, _icon_cache_key(path, mtime, tag))
    try:
        img.save(p, "PNG")
        _ICON_CACHE_SEQ["saves"] += 1
        if _ICON_CACHE_SEQ["saves"] % 50 == 0:
            _icon_cache_prune(d)
    except Exception:
        pass


def _icon_cache_prune(d, keep=500) -> None:
    """缓存目录超限就删最旧的，防止无限膨胀。"""
    try:
        entries = []
        for e in os.scandir(d):
            try:
                entries.append((e.stat().st_mtime, e.path))
            except OSError:
                pass
        if len(entries) <= keep:
            return
        entries.sort()
        for _mt, fp in entries[:len(entries) - keep]:
            try:
                os.remove(fp)
            except OSError:
                pass
    except Exception:
        pass

# SHDefExtractIconW：按 "dll 路径 + 序号" 精确取一枚指定尺寸的图标
#（注册表 DefaultIcon 兜底用；序号可为负 = 按资源 ID）
shell32.SHDefExtractIconW.argtypes = [
    ctypes.c_wchar_p, ctypes.c_int, ctypes.c_uint,
    ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(ctypes.c_void_p),
    ctypes.c_uint]
shell32.SHDefExtractIconW.restype = ctypes.c_long

SHGFI_ICON = 0x000000100
SHGFI_LARGEICON = 0x000000000
SHGFI_SYSICONINDEX = 0x000004000
SHIL_JUMBO = 0x4
SHIL_EXTRALARGE = 0x2
ILD_NORMAL = 0x0
DI_NORMAL = 0x0003
DIB_RGB_COLORS = 0

IMAGE_EXT = {".jpg", ".jpeg", ".png", ".gif", ".bmp", ".webp", ".tif",
             ".tiff", ".jfif", ".ico", ".svg", ".svgz"}
_DECODABLE = {".jpg", ".jpeg", ".png", ".gif", ".bmp", ".webp", ".tif",
              ".tiff", ".jfif", ".ico"}


class SHFILEINFOW(ctypes.Structure):
    _fields_ = [("hIcon", wt.HICON), ("iIcon", ctypes.c_int),
                ("dwAttributes", wt.DWORD),
                ("szDisplayName", ctypes.c_wchar * 260),
                ("szTypeName", ctypes.c_wchar * 80)]


class ICONINFO(ctypes.Structure):
    _fields_ = [("fIcon", wt.BOOL), ("xHotspot", wt.DWORD),
                ("yHotspot", wt.DWORD), ("hbmMask", wt.HBITMAP),
                ("hbmColor", wt.HBITMAP)]


class BITMAP(ctypes.Structure):
    _fields_ = [("bmType", wt.LONG), ("bmWidth", wt.LONG),
                ("bmHeight", wt.LONG), ("bmWidthBytes", wt.LONG),
                ("bmPlanes", wt.WORD), ("bmBitsPixel", wt.WORD),
                ("bmBits", ctypes.c_void_p)]


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [("biSize", wt.DWORD), ("biWidth", wt.LONG),
                ("biHeight", wt.LONG), ("biPlanes", wt.WORD),
                ("biBitCount", wt.WORD), ("biCompression", wt.DWORD),
                ("biSizeImage", wt.DWORD), ("biXPelsPerMeter", wt.LONG),
                ("biYPelsPerMeter", wt.LONG), ("biClrUsed", wt.DWORD),
                ("biClrImportant", wt.DWORD)]


class BITMAPINFO(ctypes.Structure):
    _fields_ = [("bmiHeader", BITMAPINFOHEADER),
                ("bmiColors", wt.DWORD * 3)]


def _hicon_to_image(hicon, size: int) -> QImage | None:
    """把 HICON 画进 32bpp DIB 再转 QImage（纯 GDI，线程安全）。"""
    if not hicon:
        return None
    ii = ICONINFO()
    if not user32.GetIconInfo(hicon, ctypes.byref(ii)):
        return None
    hdc = gdi32.CreateCompatibleDC(None)
    hbmp = None
    old = None
    try:
        bmi = BITMAPINFO()
        bmi.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER)
        bmi.bmiHeader.biWidth = size
        bmi.bmiHeader.biHeight = -size          # 负数 = 自上而下
        bmi.bmiHeader.biPlanes = 1
        bmi.bmiHeader.biBitCount = 32
        bmi.bmiHeader.biCompression = 0          # BI_RGB
        bits = ctypes.c_void_p()
        hbmp = gdi32.CreateDIBSection(hdc, ctypes.byref(bmi), DIB_RGB_COLORS,
                                      ctypes.byref(bits), None, 0)
        if not hbmp or not bits:
            return None
        old = gdi32.SelectObject(hdc, hbmp)
        # ⚠️ 先涂成全透明黑，再画图标：
        #    以前用 WHITENESS 垫白底，图标边缘的抗锯齿像素会混上白色，
        #    深色面板上看就是一圈白边。
        gdi32.PatBlt(hdc, 0, 0, size, size, 0x00000042)   # BLACKNESS
        if not user32.DrawIconEx(hdc, 0, 0, hicon, size, size, 0, None,
                                 DI_NORMAL):
            return None
        raw = ctypes.string_at(bits, size * size * 4)
        data = bytearray(raw)
        # 没有 alpha 通道的老图标：用 mask 补不透明度（mask=0 → 不透明）
        if not any(data[3::4]):
            mask_bits = ctypes.c_void_p()
            mi = BITMAPINFO()
            mi.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER)
            mi.bmiHeader.biWidth = size
            mi.bmiHeader.biHeight = -size
            mi.bmiHeader.biPlanes = 1
            mi.bmiHeader.biBitCount = 1
            mi.bmiHeader.biCompression = 0
            buf = ctypes.create_string_buffer(((size + 31) // 32 * 4) * size)
            if ii.hbmMask and gdi32.GetDIBits(hdc, ii.hbmMask, 0, size, buf,
                                              ctypes.byref(mi), 0):
                stride = (size + 31) // 32 * 4
                for y in range(size):
                    for x in range(size):
                        bit = (buf.raw[y * stride + x // 8] >> (7 - x % 8)) & 1
                        data[(y * size + x) * 4 + 3] = 0 if bit else 255
        return QImage(bytes(data), size, size, size * 4,
                      QImage.Format_ARGB32).copy()
    except Exception:
        return None
    finally:
        try:
            if old:
                gdi32.SelectObject(hdc, old)
            if hbmp:
                gdi32.DeleteObject(hbmp)
            gdi32.DeleteDC(hdc)
            if ii.hbmMask:
                gdi32.DeleteObject(ii.hbmMask)
            if ii.hbmColor:
                gdi32.DeleteObject(ii.hbmColor)
        except Exception:
            pass


_IID_IMAGELIST = "{46EB5926-582E-4017-9FDF-E8998DAA0950}"


def _image_list_icon(path: str, which: int):
    """从系统图标列表取 HICON（SHIL_JUMBO / SHIL_EXTRALARGE）。

    48px 面板里直接从 256 缩下去，比 32px 放大清晰得多；
    拿不到就回退大图标（返回 None）。
    """
    info = SHFILEINFOW()
    try:
        ok = shell32.SHGetFileInfoW(ctypes.c_wchar_p(path), 0,
                                    ctypes.byref(info),
                                    ctypes.sizeof(info), SHGFI_SYSICONINDEX)
        if not ok:
            return 0
        il = ctypes.c_void_p()
        hr = shell32.SHGetImageList(which,
                                    ctypes.byref(winapi._guid(_IID_IMAGELIST)),
                                    ctypes.byref(il))
        if hr != 0 or not il.value:
            return 0
        geticon = winapi._method(il.value, 8, ctypes.c_long,
                                 ctypes.c_int, wt.DWORD,
                                 ctypes.POINTER(wt.HICON))
        h = wt.HICON()
        hr = geticon(il.value, int(info.iIcon), ILD_NORMAL, ctypes.byref(h))
        rel = winapi._method(il.value, 2, ctypes.c_ulong)
        rel(il.value)
        if hr != 0 or not h.value:
            return 0
        return int(h.value)
    except Exception:
        return 0



# ---- IShellItemImageFactory：资源管理器自己用的取图标接口 ----
class _SIZE(ctypes.Structure):
    _fields_ = [("cx", ctypes.c_long), ("cy", ctypes.c_long)]


class _BITMAP(ctypes.Structure):
    _fields_ = [("bmType", ctypes.c_long), ("bmWidth", ctypes.c_long),
                ("bmHeight", ctypes.c_long), ("bmWidthBytes", ctypes.c_long),
                ("bmPlanes", wt.WORD), ("bmBitsPixel", wt.WORD),
                ("bmBits", ctypes.c_void_p)]


_IID_SIIF = winapi._guid("{BCC18B79-BA16-442F-80C4-8A59C30C463B}")
shell32.SHCreateItemFromParsingName.argtypes = [
    ctypes.c_wchar_p, ctypes.c_void_p,
    ctypes.POINTER(winapi._GUID), ctypes.POINTER(ctypes.c_void_p)]
shell32.SHCreateItemFromParsingName.restype = ctypes.c_long
_GETIMAGE = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, _SIZE,
                               ctypes.c_int, ctypes.POINTER(wt.HBITMAP))


def _hbitmap_to_image(hbm) -> QImage | None:
    """HBITMAP(32bpp premultiplied) -> QImage，保留 alpha。"""
    bm = _BITMAP()
    if not gdi32.GetObjectW(hbm, ctypes.sizeof(bm), ctypes.byref(bm)):
        return None
    w, h = int(bm.bmWidth), int(bm.bmHeight)
    hdc = gdi32.CreateCompatibleDC(None)
    bmi = BITMAPINFO()
    bmi.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER)
    bmi.bmiHeader.biWidth = w
    bmi.bmiHeader.biHeight = -h
    bmi.bmiHeader.biPlanes = 1
    bmi.bmiHeader.biBitCount = 32
    bmi.bmiHeader.biCompression = 0
    bits = ctypes.c_void_p()
    hbmp = gdi32.CreateDIBSection(hdc, ctypes.byref(bmi), DIB_RGB_COLORS,
                                  ctypes.byref(bits), None, 0)
    if not hbmp:
        gdi32.DeleteDC(hdc)
        return None
    old = gdi32.SelectObject(hdc, hbmp)
    gdi32.GetDIBits(hdc, hbm, 0, h, bits, ctypes.byref(bmi), DIB_RGB_COLORS)
    img = QImage(bytes((ctypes.c_ubyte * (w * h * 4)).from_address(
        bits.value)), w, h, w * 4, QImage.Format_ARGB32).copy()
    # shell 给的是 premultiplied alpha，转成 Qt 用的 straight alpha
    img = img.convertToFormat(QImage.Format_ARGB32_Premultiplied)
    gdi32.SelectObject(hdc, old)
    gdi32.DeleteObject(hbmp)
    gdi32.DeleteDC(hdc)
    return img


def shell_factory_icon(path: str, size: int) -> QImage | None:
    """照资源管理器实现取图标：IShellItemImageFactory::GetImage。"""
    psi = ctypes.c_void_p()
    try:
        hr = shell32.SHCreateItemFromParsingName(
            path, None, ctypes.byref(_IID_SIIF), ctypes.byref(psi))
        if hr != 0 or not psi.value:
            return None
        vtbl = ctypes.cast(psi.value,
                           ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p)))
        fn = _GETIMAGE(vtbl.contents[3])
        hbm = wt.HBITMAP()
        hr = fn(psi, _SIZE(int(size), int(size)), 0x0004,
                ctypes.byref(hbm))       # SIIGBF_ICONONLY
        if hr != 0 or not hbm.value:
            # ★ ICONONLY 对"非文件对象"（回收站/网络/控制面板等 shell 命名
            #   空间项）会失败——退回默认取图（含缩略图管线）再试一次。
            hr = fn(psi, _SIZE(int(size), int(size)), 0, ctypes.byref(hbm))
        if hr != 0 or not hbm.value:
            return None
        try:
            return _hbitmap_to_image(hbm)
        finally:
            gdi32.DeleteObject(hbm)
    except Exception:
        return None
    finally:
        if psi.value:
            try:
                rel = ctypes.WINFUNCTYPE(ctypes.c_ulong,
                                         ctypes.c_void_p)(
                    ctypes.cast(psi.value,
                                ctypes.POINTER(ctypes.POINTER(
                                    ctypes.c_void_p))).contents[2])
                rel(psi.value)
            except Exception:
                pass


def _sharpness(img) -> float:
    """梯度方差：越高越锐利（拿它自动挑清晰的那个尺寸来源）。"""
    if img is None:
        return -1.0
    small = img.scaled(48, 48)
    buf = bytes(small.constBits())
    n = small.width() * small.height()
    gray = [buf[i * 4] for i in range(n)]      # B 通道当灰度足够
    var = 0.0
    for y in range(1, small.height() - 1):
        row = y * small.width()
        for x in range(1, small.width() - 1):
            i = row + x
            gx = gray[i + 1] - gray[i - 1]
            gy = gray[i + small.width()] - gray[i - small.width()]
            var += gx * gx + gy * gy
    return var


def shell_icon(path: str, size: int = 48) -> QImage | None:
    """让 shell 给一个图标（.lnk 会解析成目标的图标）。

    同时拿 256px jumbo 和 32px 大图标各缩到 48，**自动选更锐的那张**：
    有些图标没有 256 帧（jumbo 是 32 放大的，反而糊）。
    """
    best, best_score = None, -1.0
    # ① 资源管理器同款 API：按目标尺寸直接取图标（最清晰）
    img = shell_factory_icon(path, size)
    if img is not None:
        return img
    # ② 老路径兜底：256 大图缩到目标：256 大图 -> Qt Lanczos 缩到 96，
    #   主线程给 QPixmap 写 DPR，绘制时 1:1。别再改成直接小尺寸 DrawIconEx。
    for which in (SHIL_JUMBO,):
        h = _image_list_icon(path, which)
        if not h:
            continue
        try:
            img = _hicon_to_image(h, 256)
            if img is None:
                continue
            if img.width() != size:
                img = img.scaled(size, size, Qt.KeepAspectRatio,
                                 Qt.SmoothTransformation)
            sc = _sharpness(img)
            if sc > best_score:
                best, best_score = img, sc
        finally:
            try:
                user32.DestroyIcon(h)
            except Exception:
                pass
    info = SHFILEINFOW()
    flags = SHGFI_ICON | SHGFI_LARGEICON
    try:
        ok = shell32.SHGetFileInfoW(ctypes.c_wchar_p(path), 0,
                                    ctypes.byref(info),
                                    ctypes.sizeof(info), flags)
        if ok and info.hIcon:
            img = _hicon_to_image(info.hIcon, 32)
            if img.width() != size:
                img = img.scaled(size, size, Qt.KeepAspectRatio,
                                 Qt.SmoothTransformation)
            sc = _sharpness(img)
            if sc > best_score:
                best = img
    finally:
        try:
            if info.hIcon:
                user32.DestroyIcon(info.hIcon)
        except Exception:
            pass
    return best


def thumb_image(path: str, size: int = 96) -> QImage | None:
    """图片直接解出画面（和桌面缩略图一致）。"""
    ext = os.path.splitext(path)[1].lower()
    if ext not in _DECODABLE:
        return None
    try:
        reader = QImageReader(path)
        if not reader.canRead():
            return None
        src = reader.size()
        if not src.isValid() or src.width() <= 0 or src.height() <= 0:
            return None
        scale = min(size / src.width(), size / src.height())
        scale = min(max(scale, 0.02), 8.0)
        if abs(scale - 1.0) > 0.01:
            reader.setScaledSize(QSize(max(1, int(src.width() * scale)),
                                       max(1, int(src.height() * scale))))
        img = reader.read()
        return None if img.isNull() else img
    except Exception:
        return None


def _is_hidden(st) -> bool:
    """隐藏 / 系统文件不上面板（跟桌面一致）。"""
    attrs = getattr(st, "st_file_attributes", 0)
    if not attrs:
        return False
    return bool(attrs & (0x2 | 0x4))       # FILE_ATTRIBUTE_HIDDEN | SYSTEM


# ---- 桌面**虚拟图标**（用户 2026-12-07：面板里此电脑/回收站都没有，
#      "再仔细检查下,一个都不要漏"）——它们不是文件系统条目，scandir
#      永远看不到；按注册表里桌面的显隐开关补进来，跟系统保持一致。
# ★ CLSID 以本机注册表（Desktop\NameSpace / HKCR\CLSID）实测为准——
#   之前回收站的 GUID 是个**拼错的值**（{645FF040-5081-101B-9F80-…}，
#   正确是 -9F08-00AA002F954E），系统里根本没注册 → IShellItemImageFactory
#   对解析不动的名字照样返回 S_OK + 一张"通用白纸"图标，面板里就出现了
#   一排白纸（用户 2026-12-08："图标不对"）。网络/控制面板同理换成
#   本机真实注册的那两个 GUID。
VIRTUAL_DESKTOP_ITEMS = (
    ("::{20D04FE0-3AEA-1069-A2D8-08002B30309D}", "此电脑"),
    ("::{645FF040-5081-101B-9F08-00AA002F954E}", "回收站"),
    ("::{F02C1A0D-BE21-4350-88B0-7367FC96EF3C}", "网络"),
    ("::{26EE0668-A00A-44D7-9371-BEB064C98683}", "控制面板"),
)


def _virtual_visible(clsid: str) -> bool:
    r"""桌面虚拟图标显隐跟系统一致：
    HideDesktopIcons\NewStartPanel（Win10/11）或 ClassicStartMenu 里
    值=1 表示桌面上**藏了**它；缺省/0 = 显示。"""
    import winreg
    subs = (r"Software\Microsoft\Windows\CurrentVersion\Explorer"
            r"\HideDesktopIcons\NewStartPanel",
            r"Software\Microsoft\Windows\CurrentVersion\Explorer"
            r"\HideDesktopIcons\ClassicStartMenu")
    for sub in subs:
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, sub) as k:
                v, _t = winreg.QueryValueEx(k, clsid)
                if int(v) == 1:
                    return False
        except FileNotFoundError:
            continue
        except Exception:
            continue
    return True


def _norm(p: str) -> str:
    try:
        return os.path.normcase(os.path.abspath(str(p or "")))
    except Exception:
        return str(p or "")


def _real_desktop_dirs() -> set:
    """系统**真实**桌面目录（用户 + 公共），直读 SHGetFolderPathW。"""
    out = set()
    for csidl in (0x0010, 0x0019):     # DESKTOPDIRECTORY / COMMON_DESKTOPDIRECTORY
        buf = ctypes.create_unicode_buffer(300)
        try:
            if shell32.SHGetFolderPathW(None, csidl, None, 0, buf) == 0:
                out.add(_norm(buf.value))
        except Exception:
            pass
    return out


_REAL_DESKTOP_DIRS = _real_desktop_dirs()


def _reg_default_icon(clsid: str, size: int = 96) -> QImage | None:
    """兜底取虚拟图标：HKCR\\CLSID\\{...}\\DefaultIcon + SHDefExtractIconW。

    ★ 网络/控制面板这类命名空间项在部分机器上 IShellItemImageFactory
      拿不到图（GetImage 失败或返回"白纸"），注册表里的 DefaultIcon
      （如 imageres.dll,-25）是资源管理器自己的取图来源，最稳。
    """
    import winreg
    bare = clsid.lstrip(":")
    spec = None
    for root, sub in (
            (winreg.HKEY_CLASSES_ROOT, r"CLSID"),
            (winreg.HKEY_LOCAL_MACHINE,
             r"SOFTWARE\Microsoft\Windows\CurrentVersion\Explorer\CLSID"),
    ):
        try:
            with winreg.OpenKey(root, sub + "\\" + bare + r"\DefaultIcon",
                                0, winreg.KEY_READ) as k:
                v, _t = winreg.QueryValueEx(k, None)
                if v:
                    spec = str(v).split(";")[0]
                    break
        except FileNotFoundError:
            continue
        except Exception:
            continue
    if not spec:
        return None
    spec = spec.replace("%SystemRoot%",
                        os.environ.get("SystemRoot", r"C:\Windows"))
    # 形如 "C:\Windows\System32\imageres.dll,-25"：路径和序号要**拆开传**，
    # 整串塞进 pszIconFile 会 E_FAIL（实测）。
    path, _, idx = spec.rpartition(",")
    try:
        iidx = int(idx)
    except ValueError:
        path, iidx = spec, 0
    if not os.path.isfile(path):
        return None
    h = ctypes.c_void_p()
    try:
        hr = shell32.SHDefExtractIconW(path, iidx, 0, ctypes.byref(h),
                                       None, int(size))
        if (int(hr) & 0xFFFFFFFF) not in (0, 1) or not h.value:
            return None
        return _hicon_to_image(int(h.value), int(size))
    except Exception:
        return None
    finally:
        try:
            if h.value:
                user32.DestroyIcon(int(h.value))
        except Exception:
            pass


def _virtual_icon(clsid, size=96):
    """虚拟图标专用：三种来源依次兜底，拿到真图标为止。

    ⚠️ VIRTUAL_DESKTOP_ITEMS 里存的 clsid 自带 "::" 前缀——拼名前先
      剥掉，别再拼出 "::::{...}"（实测全 None 的乌龙）。
    来源顺序：
      ① IShellItemImageFactory（资源管理器同款）：裸 :: 与 shell::: 都试；
      ② 注册表 DefaultIcon + SHDefExtractIconW（网络/控制面板的救命稻草）；
      ③ 老路径 SHGetFileInfoW / jumbo 缩放。
    """
    bare = clsid.lstrip(":")
    for p in ("::" + bare, "shell:::" + bare):
        img = shell_factory_icon(p, size)
        if img is not None:
            return img
    img = _reg_default_icon(bare, size)
    if img is not None:
        return img
    for p in ("::" + bare, "shell:::" + bare):
        img = shell_icon(p, size)
        if img is not None:
            return img
    return None


class Scanner(QObject):
    """后台扫描器：一次只跑一个任务，完成后用信号把结果送回主线程。"""

    finished = Signal(object)      # {"sig":..., "items":[...], "ms":...}

    def __init__(self, parent=None, dpr: float = 1.0):
        super().__init__(parent)
        self.dpr = float(dpr or 1.0)
        self._busy = False
        self._gen = 0          # 每次 stop 递增：作废在途结果，但不影响后续扫描
        self._lock = threading.Lock()
        self._icons = {}           # (path, mtime) -> QImage
        self._thumbs = {}

    @property
    def busy(self) -> bool:
        return self._busy

    def mark_idle(self):
        """主线程收完结果后解锁（worker 自己不能改，避免竞态）。"""
        with self._lock:
            self._busy = False

    def stop(self):
        """退出时调用：作废在途结果（别往正在销毁的窗口发信号）。

        ⚠️ 不能把扫描器永久停掉 —— 测试/重启场景里同一个对象还会继续用；
           这里只让**这一轮**的结果作废，并立刻解锁。
        """
        with self._lock:
            self._gen += 1
            self._busy = False

    def start(self, dirs, classify_root: str, categories):
        with self._lock:
            if self._busy:
                return False
            self._busy = True
        gen = self._gen
        t = threading.Thread(target=self._run,
                             args=(list(dirs), classify_root,
                                   list(categories), gen),
                             daemon=True)
        t.start()
        return True

    # ---------------------------------------------------------- worker
    def _run(self, dirs, classify_root, categories, gen):
        import os as _os
        dbg = bool(_os.environ.get("DD_DEBUG_SCAN"))
        if dbg:
            print("[worker] start", dirs, flush=True)
        t0 = time.monotonic()
        sig = []
        raw = []
        try:
            for d in dirs:
                try:
                    st = os.stat(d)
                    with os.scandir(d) as it:
                        entries = list(it)
                    sig.append((d, st.st_mtime_ns, len(entries)))
                except OSError:
                    sig.append((d, -1, -1))
                    continue
                self._collect(entries, raw, None)
            if classify_root and os.path.isdir(classify_root):
                for key, label in categories:
                    sub = os.path.join(classify_root, label)
                    try:
                        st = os.stat(sub)
                        with os.scandir(sub) as it:
                            entries = list(it)
                    except OSError:
                        continue
                    sig.append((sub, st.st_mtime_ns, len(entries)))
                    self._collect(entries, raw, key)
            # ★ 系统虚拟图标补齐（2026-12-07）：**只对真实桌面**生效——
            #   临时目录/分类子目录的扫描不能混进此电脑/回收站（smoke 实锤：
            #   winapi.user_desktop_dir 被测试猴补丁后 desktop_dirs() 也跟着
            #   假 → 这里直读 SHGetFolderPathW 拿系统真值，绕开一切包装）。
            if any(_norm(d) in _REAL_DESKTOP_DIRS for d in dirs):
                self._add_virtual_items(raw)
        except Exception as exc:           # 绝不让 worker 把进程带崩
            raw = []
            sig.append(("error", str(exc), 0))
        if dbg:
            print("[worker] done", len(raw), int((time.monotonic()-t0)*1000),
                  "gen", gen, "/", self._gen, flush=True)
        if gen == self._gen:
            self.finished.emit({"sig": tuple(sig), "items": raw,
                                "ms": int((time.monotonic() - t0) * 1000)})

    def _add_virtual_items(self, out):
        """补桌面虚拟图标：注册表说桌面上显示的才进面板（一个不漏也不多）。"""
        try:
            winapi._ensure_com()       # SHCreateItemFromParsingName 要 COM
        except Exception:
            pass
        import model as _model
        for clsid, name in VIRTUAL_DESKTOP_ITEMS:
            if not _virtual_visible(clsid):
                continue
            # ⚠️ 图标要按项目挑解析名：此电脑吃裸 ::{CLSID}，回收站/
            #    网络/控制面板只吃 shell:::{CLSID}（实测）；打开统一用
            #    shell:::（ShellExecuteW 全通吃）。
            path = "shell:::" + clsid
            key = (path, 0.0)
            icon = self._icons.get(key)
            if icon is None:
                # ★ 虚拟图标同样吃磁盘缓存（此电脑/回收站解析也不便宜）
                icon = _icon_cache_load(path, 0.0)
                if icon is None:
                    icon = _virtual_icon(clsid, 96)
                    if icon is not None:
                        _icon_cache_store(path, 0.0, icon)
                if len(self._icons) > 800:
                    self._icons.clear()
                if icon is not None:
                    self._icons[key] = icon
            # 分类：进「应用」；万一用户把应用模块删了就按普通条目兜底
            cat = ("app" if "app" in _model.CAT_KEYS
                   else _model.classify(clsid, False, ""))
            out.append({
                "path": path, "name": name, "is_dir": False, "ext": "",
                "category": cat, "target": "",
                "size": 0, "mtime": 0.0, "thumb": None, "icon": icon,
            })

    def _collect(self, entries, out, force_cat):
        for e in entries:
            if e.name.lower() == "desktop.ini":
                continue
            try:
                st = e.stat(follow_symlinks=False)
                is_dir = e.is_dir()
            except OSError:
                continue
            if not is_dir and _is_hidden(st):
                continue
            path = e.path
            ext = os.path.splitext(e.name)[1].lower()
            target = winapi.resolve_shortcut(path) if ext == ".lnk" else ""
            cat = force_cat or model.classify(path, is_dir, target)
            key = (path, st.st_mtime)
            thumb = self._thumbs.get(key)
            if thumb is None and ext in IMAGE_EXT:
                # ★ 缩略图也吃磁盘缓存（key 带 "thumb" 标记）：下次启动
                #   快照恢复阶段就能直接把预览铺出来，不用等 shell 图标
                thumb = _icon_cache_load(path, st.st_mtime, "thumb")
                if thumb is None:
                    thumb = thumb_image(path, 96)
                    if thumb is not None:
                        _icon_cache_store(path, st.st_mtime, thumb, "thumb")
                if len(self._thumbs) > 400:
                    self._thumbs.clear()
                if thumb is not None:
                    self._thumbs[key] = thumb
            icon = self._icons.get(key)
            if icon is None:
                # ★ 磁盘缓存先查（秒启动）：没命中再走 Shell 提取并落盘
                icon = _icon_cache_load(path, st.st_mtime)
                if icon is None:
                    # 96px 缓存：面板在 125%/150% 缩放下也清晰（Qt 不再把位图放大）
                    icon = shell_icon(path, 96)
                    if icon is not None:
                        _icon_cache_store(path, st.st_mtime, icon)
                if len(self._icons) > 800:
                    self._icons.clear()
                if icon is not None:
                    self._icons[key] = icon
            out.append({
                "path": path, "name": e.name, "is_dir": is_dir, "ext": ext,
                "category": cat, "target": target,
                "size": int(getattr(st, "st_size", 0) or 0),
                "mtime": float(getattr(st, "st_mtime", 0.0) or 0.0),
                "thumb": thumb, "icon": icon,
            })


class FileOps(QObject):
    """后台文件操作（复制/移动/删除到回收站）。

    ⚠️ `SHFileOperationW` 是**同步**的，而且我们关掉了系统进度条
    （FOF_SILENT）。以前在主线程里调用，复制一个几 GB 的文件夹 → 界面
    一声不响地卡住几十秒，看起来就是"卡死"。现在全丢到后台线程，
    主线程只弹一条"正在复制…"的提示。
    """

    finished = Signal(bool, str, object)      # ok, op, meta

    def __init__(self, parent=None, dpr: float = 1.0):
        super().__init__(parent)
        self.dpr = float(dpr or 1.0)
        self._busy = False
        self._lock = threading.Lock()

    @property
    def busy(self) -> bool:
        return self._busy

    def stop(self):
        """退出时调用：后台线程是 daemon，进程可以直接结束。"""
        pass

    def submit(self, op: str, sources, dest=None, meta=None) -> bool:
        src = [p for p in (sources or []) if p]
        if not src:
            return False
        with self._lock:
            if self._busy:
                return False
            self._busy = True
        threading.Thread(target=self._run, args=(op, src, dest, meta),
                         daemon=True).start()
        return True

    def _run(self, op, sources, dest, meta):
        ok = False
        try:
            try:
                winapi._ensure_com()
            except Exception:
                pass
            if op == "move":
                ok = winapi.move_to(sources, dest)
            elif op == "copy":
                ok = winapi.copy_to(sources, dest)
            elif op == "recycle":
                ok = winapi.recycle(sources)
        except Exception:
            ok = False
        finally:
            with self._lock:
                self._busy = False
        try:
            self.finished.emit(bool(ok), op, meta)
        except Exception:
            pass
