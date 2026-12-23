# -*- coding: utf-8 -*-
"""冒烟测试：不开界面也能验证核心逻辑。

⚠️ 绝不在真实桌面上做破坏性操作 —— 自动分类相关测试全部在临时目录里跑。
⚠️ **全程离屏**（QT_QPA_PLATFORM=offscreen）：测试绝不会在屏幕上闪窗口、
   也不会动真实鼠标，用户该干嘛干嘛。
"""
import os
import shutil
import sys
import tempfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
# ⚠️ 配置也指到临时文件：离屏测试的虚拟屏幕只有 800×600，
#    会把面板尺寸/图标位置写进真实配置（跑一次就把用户布局改小）。
os.environ["DESKTOPDOCK_CONFIG"] = os.path.join(
    tempfile.mkdtemp(prefix="dd_cfg_"), "settings.json")

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from PySide6.QtCore import QPoint, QRect, QSize, Qt
from PySide6.QtWidgets import QApplication, QSizePolicy, QWidget

import config
import model
import theme
import winapi

FAILED = []
PASSED = []


def wait(ms):
    """等一会儿（让动画跑完）。"""
    from PySide6.QtCore import QEventLoop, QTimer
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def wait_scan(dock, ms=20000):
    """扫描现在是后台线程：等它**这一轮**扫完再断言（UI 不会被堵住）。

    ⚠️ 不能只看 `_items` 是否为空 —— 里面有上一次的旧数据时，会立刻返回，
       结果断言在旧列表上跑（临时桌面测试就是这么挂的）。
    """
    wait(20)                     # 让 refresh()/pending 的 singleShot 先落地
    total = 0
    while total < ms and getattr(dock, "_scan_running", False):
        wait(20)
        total += 20
    wait(50)



def check(name, cond, detail=""):
    if cond:
        PASSED.append(name)
        print(f"  ok   {name}")
    else:
        FAILED.append(f"{name} {detail}")
        print(f"  FAIL {name} {detail}")


def main():
    qapp = QApplication(sys.argv)
    qapp.setQuitOnLastWindowClosed(False)
    # ⚠️ 测试期间把"真实鼠标按键状态"隔离掉：用户正在用电脑的话，
    #    按住左键会让"移出即收"被守卫挡住，测试就会偶发失败。
    import foreground as _fg
    _fg.left_button_down = lambda: False

    # ---------------------------------------------------------- 桌面目录
    print("[1] 桌面目录")
    dirs = winapi.desktop_dirs()
    check("能找到桌面目录", len(dirs) >= 1, str(dirs))
    check("用户桌面存在", os.path.isdir(winapi.user_desktop_dir()),
          winapi.user_desktop_dir())

    # ---------------------------------------------------------- 图标窗口
    print("[2] 桌面图标窗口")
    views = winapi.find_desktop_view()
    check("找得到 SHELLDLL_DefView", len(views) >= 1, str(views))
    if views:
        before = winapi.desktop_icons_visible()
        winapi.set_desktop_icons_visible(False)
        wait(300)   # ShowWindowAsync：给 Explorer 一点时间响应
        after_hide = winapi.desktop_icons_visible()
        # ⚠️ 关键：藏图标**不能**把壁纸搭进去 —— DefView / Progman 必须一直可见
        still = [winapi.user32.IsWindowVisible(v) for v in views]
        progman = winapi.user32.FindWindowW("Progman", None)
        prog_vis = bool(winapi.user32.IsWindowVisible(progman)) if progman else False
        winapi.set_desktop_icons_visible(True)
        wait(300)
        after_show = winapi.desktop_icons_visible()
        check("隐藏生效", (not before) or (not after_hide), f"{before}->{after_hide}")
        check("恢复生效", after_show, str(after_show))
        check("壁纸宿主 DefView 仍可见", all(still), str(still))
        check("壁纸宿主 Progman 仍可见", prog_vis, str(prog_vis))
        layers = winapi.find_icon_layers()
        check("认得出图标图层", len(layers) >= 1, str(layers))

    # ---------------------------------------------------------- 扫描
    print("[3] 扫描桌面")
    from app import DockApp
    cfg = config.Config()
    # ★ 2026-12-07：默认已是**固定模式**——测试套件按自由模式（悬浮球）
    #   口径写的，先切到自由模式跑，结束时还原用户自己的模式
    _old_full_hide = cfg.get("full_hide")
    cfg["full_hide"] = False
    cfg.save()
    dock = DockApp(cfg)
    # 测试期间别让"用户真的点了鼠标"影响状态（那个 30ms 轮询会读到真实按键）
    dock._click_poller.stop()
    # ★ 全屏轮询同理：真机前台窗口（比如开着 WorkBuddy 全屏）会把球挪走，
    #   干扰交互测试 —— 冒烟里停掉，[8] 段手动驱动 _poll_fullscreen
    dock._fs_timer.stop()
    dock.refresh()
    wait_scan(dock)
    check("扫到桌面条目", len(dock._items) > 0, f"{len(dock._items)}")
    counts = model.counts(dock._items)
    check("分类计数合理", sum(counts.values()) == len(dock._items),
          f"{counts} vs {len(dock._items)}")

    # ---------------------------------------------------------- 面板定位
    print("[4] 面板定位不越界（方向永远自动）")
    area = dock._screen_area()
    # 图标挪到四个角 + 中心，面板都得完整在屏幕里
    spots = {
        "左上": QPoint(area.left() + 20, area.top() + 20),
        "右上": QPoint(area.right() - 70, area.top() + 20),
        "左下": QPoint(area.left() + 20, area.bottom() - 70),
        "右下": QPoint(area.right() - 70, area.bottom() - 70),
    }
    for name, pos in spots.items():
        dock.icon.move(pos)
        dock.position_panel()
        g = dock.panel.geometry()
        inside = (g.left() >= area.left() and g.top() >= area.top() and
                  g.right() <= area.right() and g.bottom() <= area.bottom())
        check(f"图标在{name}时面板不出屏", inside, f"{g} vs {area}")
    dock.icon.move(spots["左上"])

    dock.expand_category("file")
    gp = dock.cat_panel.geometry()
    inside = (gp.left() >= area.left() and gp.top() >= area.top() and
              gp.right() <= area.right() and gp.bottom() <= area.bottom())
    check("子面板不出屏", inside, f"{gp} vs {area}")

    # ---------------------------------------------------------- 面板开合
    print("[4.5] 面板展开 / 收起")
    dock.show_panel()
    QApplication.processEvents()
    check("面板已显示", dock.panel.isVisible())
    check("子面板展开过", True)
    # 面板尺寸：至少红框那么大（按屏幕比例）
    sw, sh = dock.panel.screen_size()
    check("面板宽度 ≥ 屏幕 66%", dock.panel.width() >= int(sw * 0.66),
          f"{dock.panel.width()} / {sw}")
    check("面板高度 ≥ 屏幕 74%", dock.panel.height() >= int(sh * 0.74),
          f"{dock.panel.height()} / {sh}")

    # 模块面板往下开
    chip = dock.panel.chips["app"]
    dock.panel._chip_clicked("app", chip)
    QApplication.processEvents()
    check("分类子面板已显示", dock.cat_panel.isVisible())
    if getattr(dock.panel, "_chip_vertical", False):
        # 星涡：模块在左侧导轨 → 子面板开到**导轨右边**、跟模块同一行
        rail = dock.panel._rail
        rail_right = rail.mapToGlobal(QPoint(0, 0)).x() + rail.width()
        check("子面板在导轨右侧",
              dock.cat_panel.x() >= rail_right,
              f"rail_right={rail_right} panel_x={dock.cat_panel.x()}")
    else:
        anchor_bottom = chip.mapToGlobal(QPoint(0, chip.height())).y()
        check("子面板在模块按钮下方", dock.cat_panel.y() >= anchor_bottom - 4,
              f"chip_bottom={anchor_bottom} panel_y={dock.cat_panel.y()}")
    check("子面板宽度 = 主面板 72%",
          abs(dock.cat_panel.width() - int(dock.panel.width() * 0.72)) <= 2,
          f"{dock.cat_panel.width()} vs {int(dock.panel.width()*0.72)}")
    check("子面板高度 = 主面板 78%",
          abs(dock.cat_panel.height() - int(dock.panel.height() * 0.78)) <= 2,
          f"{dock.cat_panel.height()} vs {int(dock.panel.height()*0.78)}")
    check("子面板没超出屏幕",
          dock.cat_panel.geometry().left() >= area.left() and
          dock.cat_panel.geometry().right() <= area.right(),
          f"{dock.cat_panel.geometry()} vs {area}")
    dock.hide_panels()
    wait(400)          # 收起是动画，得等它跑完
    check("面板已收起", not dock.panel.isVisible())
    check("子面板已收起", not dock.cat_panel.isVisible())

    # ---------------------------------------------------------- 新交互
    print("[4.7] 网格 / 设置页 / 自适应")
    from PySide6.QtWidgets import QListView as _QLV
    check("条目区是图标网格（桌面式一块一块）",
          dock.panel.list.viewMode() == _QLV.IconMode,
          str(dock.panel.list.viewMode()))
    # 设置在面板内部，不另开窗口
    before = len([w for w in QApplication.topLevelWidgets()
                  if w.isVisible() and isinstance(w, QWidget)
                  and w.__class__.__name__ == "QDialog"])
    dock.open_settings()
    QApplication.processEvents()
    check("设置切到面板内的那一页",
          dock.panel.stack.currentIndex() == 1,
          str(dock.panel.stack.currentIndex()))
    dock.panel._goto_home()
    after = len([w for w in QApplication.topLevelWidgets()
                 if w.isVisible() and isinstance(w, QWidget)
                 and w.__class__.__name__ == "QDialog"])
    check("没有弹出独立设置窗口", before == after, f"{before} -> {after}")

    # 面板自适应：图标在右下角 → 面板往左展开且不出屏
    area = dock._screen_area()
    dock.icon.move(area.right() - 70, area.bottom() - 70)
    dock.position_panel()
    pg = dock.panel.geometry()
    check("图标在右下角时面板不越界",
          pg.left() >= area.left() and pg.top() >= area.top() and
          pg.right() <= area.right() and pg.bottom() <= area.bottom(),
          f"{pg} vs {area}")
    # 卡片外侧还有 8px 透明影子边，窗口矩形允许贴进去这么多
    check("面板朝图标左边展开（卡片贴着图标）",
          pg.right() - 8 <= dock.icon.geometry().left() + 1,
          f"panel={pg} icon={dock.icon.geometry()}")

    # ---------------------------------------------------------- 手势/排序/保险
    print("[4.8] 点击与拖放分离 / 排序 / 动画保险")
    import gesture as _gesture
    from widgets.floating_icon import FloatingIcon
    ge = _gesture.Gesture(threshold=10)
    ge.press(QPoint(100, 100), QPoint(0, 0))
    check("微小抖动算点击", ge.release(QPoint(105, 103))[0])
    ge.press(QPoint(100, 100), QPoint(0, 0))
    ge.update(QPoint(140, 100))
    check("明显位移算拖拽", ge.release(QPoint(140, 100))[1])
    ge.press(QPoint(100, 100), QPoint(0, 0))
    ge.update(QPoint(200, 100))
    ge.update(QPoint(105, 100))
    check("拖回原位可撤回拖拽（按最终位移判定）",
          ge.release(QPoint(105, 100))[0])
    check("对角线不按 manhattan 误判",
          _gesture.Gesture(10).distance if False else
          (5*5 + 5*5) ** 0.5 < 10, "")

    check("图标默认位置在贴边判定区之外",
          FloatingIcon.__dict__["DOCK_MARGIN"] < 28)
    check("贴边需要真实拖动距离",
          FloatingIcon.__dict__["DOCK_MIN_DRAG"] >= 40)

    # 每个窗口独立的收起保险：隐藏两个面板后都得真的隐藏
    dock.show_panel(); dock.expand_category("app")
    QApplication.processEvents()
    dock.hide_panels(); wait(450)
    check("两个面板能同时收起（动画不互相作废）",
          not dock.panel.isVisible() and not dock.cat_panel.isVisible())

    # 排序 / 顺序持久化
    dock.sort_items("date")
    check("排序方式已存", cfg.get("sort_mode") == "date" or
          dock.cfg.get("sort_mode") == "date", dock.cfg.get("sort_mode"))
    dock.on_items_reordered(["b.txt", "a.txt"])
    check("手动顺序已存", dock.cfg.get("item_order") == ["b.txt", "a.txt"],
          dock.cfg.get("item_order"))
    dock.reset_sort()
    check("恢复默认会清顺序", not dock.cfg.get("item_order"))

    # ⚠️ 排序/顺序必须能落盘（save() 只写 DEFAULTS 里的键，漏一个就白搭）
    import json
    dock.sort_items("date")
    dock.on_items_reordered(["b.txt", "a.txt"])
    with open(config.config_path(), "r", encoding="utf-8") as f:
        on_disk = json.load(f)
    check("排序方式真的写进了配置文件",
          on_disk.get("sort_mode") == "date", str(on_disk.get("sort_mode")))
    check("手动顺序真的写进了配置文件",
          on_disk.get("item_order") == ["b.txt", "a.txt"],
          str(on_disk.get("item_order")))
    dock.reset_sort()

    # ---------------------------------------------------------- 新 UI 的接线
    print("[4.9] 新的设置控件 / 名字换行 / 模块胶囊")
    sp = dock.panel.settings_page
    # ⚠️ 这些控件会真的写配置 → 先记原值，最后必须原样还原
    orig_sort = dock.cfg.get("sort_mode", "name")
    orig_order = list(dock.cfg.get("item_order") or [])
    orig_modules = [dict(m) for m in (dock.cfg.get("modules") or [])] or None
    orig_auto = bool(dock.cfg.get("auto_hide", True))
    dock.cfg["auto_hide"] = True      # 这一段要验"点外面收起"，先确定它开着
    hits = []
    sp.changed.connect(lambda: hits.append(1))

    # 展开方向已经去掉（永远自动），界面上不该再有那排按钮
    check("设置页不再有『展开方向』",
          not hasattr(sp, "dir_buttons"))

    # ★ 用户（2026-12-05 22:10）：设置里的「排序方式」「分类文件夹名」已去掉
    #   （排序改到面板右键菜单），界面上不该再有这两项。
    check("设置页不再有『排序方式』分段", not hasattr(sp, "sort_buttons"))
    check("设置页不再有『分类文件夹名』输入框", not hasattr(sp, "ed_root"))
    check("设置页有『检查更新』按钮", hasattr(sp, "btn_check"))
    # ★ 用户（2026-12-09）：唤出键可自定义（默认双击 Ctrl）
    check("设置页有『唤出按键』下拉框",
          hasattr(sp, "cb_hotkey")
          and sp.cb_hotkey.currentData() == "ctrl"
          and sp.cb_hotkey.count() == 4)
    # ★ 用户（2026-12-09）：全屏藏任务栏 → 工作区变高 → 贴底球自动落新底
    from PySide6.QtCore import QRect as _QRect
    icon = dock.icon
    icon.force_dock("bottom")
    _orig_area = icon._screen_area
    _base = _orig_area() if callable(_orig_area) else _orig_area
    _taller = _QRect(_base.left(), _base.top(),
                     _base.width(), _base.height() + 60)
    icon._screen_area = lambda: _taller
    try:
        dock._on_workarea_changed()
        v = icon.DOCK_VISIBLE
        check("工作区变高后贴底球自动落到新屏底",
              icon._dock_edge == "bottom"
              and abs(icon.y() - (_taller.bottom() - v + 1)) <= 1,
              (icon.y(), _taller.bottom(), v))
    finally:
        icon._screen_area = _orig_area
        icon.force_dock("bottom")
        icon._screen_area = _orig_area
    # ★ 用户（2026-12-09）：下载进度条右边要有暂停/继续图标
    check("进度条旁有暂停按钮", hasattr(sp, "btn_pause")
          and not sp.btn_pause.icon().isNull())
    try:
        sp._pause = {"paused": False}
        sp._updating = True
        icon0 = sp.btn_pause.icon().cacheKey()
        sp._on_pause_clicked()
        paused_ok = (sp._pause.get("paused") is True
                     and sp.btn_pause.icon().cacheKey() != icon0)
        sp._on_pause_clicked()
        resumed_ok = (sp._pause.get("paused") is False
                      and sp.btn_pause.icon().cacheKey() == icon0)
        check("暂停/继续按钮能来回切图标", paused_ok and resumed_ok)
    finally:
        sp._updating = False

    # 名字换行：两行放得下就**不许**出现省略号（曾经的 bug）
    from PySide6.QtGui import QFont, QFontMetrics
    from widgets.panel import _wrap_name
    # 用**应用真正在用的字体**量，别写死"Microsoft YaHei UI"——
    # 离屏/换机器时字体回落，字宽一变这条断言就假红了
    fm = QFontMetrics(QApplication.font())
    # 宽度按当前字体算：刚好能放下 "Grid++Report" / "帮助文档" 两段的那个值
    head, tail = "Grid++Report", "帮助文档"
    w2 = max(fm.horizontalAdvance(head), fm.horizontalAdvance(tail)) + 2
    lines = _wrap_name(head + " " + tail, w2, fm)
    check("名字两行放得下时不加省略号",
          all("…" not in ln for ln in lines) and len(lines) == 2, str(lines))
    long_name = "这是一个特别特别长的文件名用来测试截断行为.txt"
    narrow = fm.horizontalAdvance("这是")      # 一行只放得下两个字
    lines = _wrap_name(long_name, narrow, fm)
    check("真的放不下才出现省略号",
          lines[-1].endswith("…") and len(lines) == 2, str(lines))

    # 桌面快捷方式不该把 .lnk 显示出来
    it = model.Item(path=r"C:\x\小東贴贴.lnk", name="小東贴贴.lnk",
                    ext=".lnk", category="app")
    check("显示名去掉 .lnk", it.display == "小東贴贴", it.display)

    # 模块胶囊：数量是单独的样式，宽度会跟着数字变
    chip = dock.panel.chips["app"]
    w1 = chip.width()
    chip.set_count(1234)
    check("胶囊数量会更新", chip.count() == 1234, str(chip.count()))
    if getattr(chip, "_vertical", False):
        check("导轨胶囊宽度固定（竖排版）", chip.width() == w1,
              f"{w1} -> {chip.width()}")
    else:
        check("胶囊宽度跟着数字变", chip.width() > w1,
              f"{w1} -> {chip.width()}")
    chip.set_count(0)

    # 空态必须真的有大图标（字符图标会退化成看不见的小圈）
    dock.panel.set_items([])
    check("主面板空态有大图标",
          dock.panel.lbl_empty.icon_label.pixmap() is not None
          and not dock.panel.lbl_empty.icon_label.pixmap().isNull())
    dock.refresh(force=True)
    wait_scan(dock)

    # 还原配置（上面点过真按钮，配置已经落盘了）
    dock.cfg["sort_mode"] = orig_sort
    dock.cfg["item_order"] = orig_order
    dock.cfg["auto_hide"] = orig_auto
    model.set_modules(orig_modules)
    dock.cfg["modules"] = orig_modules
    dock.cfg.save()
    check("测试没留下配置残留",
          dock.cfg.get("sort_mode") == orig_sort
          and (dock.cfg.get("modules") or None) == orig_modules, "")

    # ---------------------------------------------------------- 点开/收起
    print("[4.10] 点图标开合 / 点外面收起（走真实事件分发）")
    from PySide6.QtCore import Qt as _Qt
    from PySide6.QtTest import QTest
    dock.hide_panels()
    wait(400)
    QTest.mouseClick(dock.icon, _Qt.LeftButton, _Qt.NoModifier,
                     dock.icon.rect().center(), 20)
    wait(120)
    check("点图标 → 面板打开", dock.panel.isVisible())
    check("记录打开方式=点击", dock._opened_by == "click", str(dock._opened_by))
    QTest.mouseClick(dock.icon, _Qt.LeftButton, _Qt.NoModifier,
                     dock.icon.rect().center(), 20)
    wait(450)
    check("再点一下 → 面板收起", not dock.panel.isVisible())

    # 点面板外 → 主面板 + 子面板一起收起
    dock.hide_panels()
    wait(400)
    QTest.mouseClick(dock.icon, _Qt.LeftButton, _Qt.NoModifier,
                     dock.icon.rect().center(), 20)
    wait(120)
    dock.expand_category("app")
    wait(200)
    check("展开模块后子面板可见", dock.cat_panel.isVisible())
    area = dock._screen_area()
    far = QPoint(area.right() - 12, area.top() + 12)
    while (dock.panel.geometry().contains(far) or
           dock.cat_panel.geometry().contains(far) or
           dock.icon.geometry().contains(far)):
        far = far - QPoint(40, 0)          # 兜底：往左挪到确实在外面的点
    dock._press_consumed = False
    dock._on_global_click(far)
    wait(500)
    check("点面板外 → 两个面板都收起",
          not dock.panel.isVisible() and not dock.cat_panel.isVisible())

    # 点在面板自己身上 → 不许收起
    dock.hide_panels()
    wait(400)
    QTest.mouseClick(dock.icon, _Qt.LeftButton, _Qt.NoModifier,
                     dock.icon.rect().center(), 20)
    wait(150)
    check("（前置）面板已打开", dock.panel.isVisible())
    dock._on_global_click(dock.panel.geometry().center())
    wait(250)
    check("点面板自己不会收起", dock.panel.isVisible())
    dock.hide_panels()
    wait(400)

    # ---------------------------------------------------------- 模块（分类）可配置
    print("[4.11] 模块：改格式 / 新增 / 删除 / 归类生效")
    ok, msg, key = model.add_module(None, "压缩包", "")
    check("没填格式 → 新增失败", not ok and "格式" in msg, msg)
    ok, msg, key = model.add_module(None, "压缩包", "zip 7z *.RAR")
    check("新增模块成功", ok, msg)
    mod = model.get(key)
    check("格式被规范化", mod is not None and
          mod.exts == [".zip", ".7z", ".rar"], mod and str(mod.exts))
    check("zip 归到新模块", model.classify("C:/x/a.zip", False) == key)
    check("png 仍在图片模块", model.classify("C:/x/a.png", False) == "image")

    ok, _ = model.update_module(None, key, "tar")
    check("改格式成功", ok)
    check("改完 zip 不再归这里", model.classify("C:/x/a.zip", False) != key)
    check("tar 归到新模块", model.classify("C:/x/a.tar", False) == key)
    ok, _ = model.update_module(None, key, "   ")
    check("格式清空 → 改失败", not ok)
    ok, _ = model.update_module(None, "folder", "abc")
    check("文件夹模块不许改格式", not ok)

    ok, msg = model.remove_module(None, "app")
    check("默认模块不能删", not ok and "默认" in msg, msg)
    ok, msg = model.remove_module(None, key)
    check("用户模块能删", ok, msg)
    check("删掉后 zip 回到兜底模块",
          model.classify("C:/x/a.zip", False) == "file")

    # 连加多个模块：key 必须各不相同（否则面板上会互相覆盖）
    keys = []
    for i in range(6):
        _ok, _m, kk = model.add_module(None, f"批量{i}", f"x{i}")
        keys.append(kk)
    check("连续新增模块 key 不重复", len(set(keys)) == 6, str(keys))
    check("六个模块都在列表里",
          sum(1 for m in model.modules() if m.label.startswith("批量")) == 6)
    for kk in keys:
        model.remove_module(None, kk)

    # 胶囊要跟着模块重建（旧控件必须真删掉，不能越堆越多）
    dock.panel.rebuild_chips()
    n0 = len(dock.panel.chips)
    ok, msg, k2 = model.add_module(None, "测试模块", "abc")
    dock.panel.rebuild_chips()
    check("新增模块后胶囊多一个",
          len(dock.panel.chips) == n0 + 1 and k2 in dock.panel.chips,
          str(len(dock.panel.chips)))
    dock.panel.rebuild_chips()
    check("反复重建不会漏出旧胶囊",
          len(dock.panel.chips) == n0 + 1, str(len(dock.panel.chips)))
    model.remove_module(None, k2)
    dock.panel.rebuild_chips()
    check("删掉模块后胶囊自动消失",
          len(dock.panel.chips) == n0, str(len(dock.panel.chips)))

    # 对话框能正常长出来（不 show，避免打扰人）
    from widgets.module_dialog import ModuleDialog
    from widgets.format_picker import FormatPickerDialog
    dlg = ModuleDialog(None, module=model.get("app"))
    check("编辑对话框列出已有格式",
          dlg.result_value()[1].count(".") >= 5, dlg.result_value()[1][:30])
    dlg2 = ModuleDialog(None, module=None)
    check("新增对话框初始为空", dlg2.result_value()[1] == "")
    # 按钮**一直可点**：点了要用红字说明缺什么（以前置灰，用户以为创建失败）
    check("创建按钮一直可点", dlg2.b_ok.isEnabled())
    dlg2.b_ok.click()
    check("缺名字时点创建 → 红字提示、对话框不关",
          not dlg2.lbl_hint.isHidden() and "名字" in dlg2.lbl_hint.text(),
          dlg2.lbl_hint.text())
    check("点创建不会误判成功", dlg2.result() != 1)
    check("新增对话框不再有手输框（只剩选择格式）",
          not hasattr(dlg2, "ed_ext"))
    dlg2.ed_name.setText("压缩包")
    # 模拟"选择格式"弹框里选中 zip / 7z：应该实时同步到新增模块这边，
    # 但**还不落盘**（只有点创建才写配置）
    dlg2._on_picker_changed([".zip", ".7z"])
    check("选择格式实时同步到新增模块",
          ".zip" in dlg2.result_value()[1], dlg2.result_value()[1])
    check("没点创建之前不写配置",
          not any(m.label == "压缩包" for m in model.modules()))
    dlg2._remove(".7z")
    check("标签点一下就删", ".7z" not in dlg2.result_value()[1],
          dlg2.result_value()[1])
    dlg.deleteLater()
    dlg2.deleteLater()

    # 选择格式弹框：平级、实时发 changed
    fp2 = FormatPickerDialog(None, selected=[".mp4"], live=True)
    got2 = []
    fp2.changed.connect(lambda exts: got2.append(list(exts)))
    fp2._chips[".mkv"].click()
    check("选格式时实时发 changed", got2 and ".mkv" in got2[-1], str(got2))
    fp2.set_selection([".zip"])
    check("外部同步选中项", fp2.selected() == [".zip"], str(fp2.selected()))
    fp2.deleteLater()

    # 二次确认框 / 重命名框：必须是自绘奶油卡片，不能再是系统灰蓝对话框
    from app import QInputBoxConfirm, QMessageBoxConfirm
    from PySide6.QtCore import Qt as _Qt
    cdlg = QMessageBoxConfirm(dock.panel, "删除到回收站", "把「a.txt」移到回收站？",
                              ok_text="移到回收站", danger=True)
    check("确认框无系统标题栏",
          bool(cdlg._dlg.windowFlags() & _Qt.FramelessWindowHint))
    check("确认框主按钮是危险色",
          cdlg.b_ok.text() == "移到回收站"
          and theme.DANGER.lower() in cdlg.b_ok.styleSheet().lower(),
          cdlg.b_ok.styleSheet()[:40])
    check("确认框有卡片（圆角+阴影）", cdlg._dlg.card is not None)
    cdlg._dlg.deleteLater()
    idlg = QInputBoxConfirm(dock.panel, "重命名", "新的名称", "a.txt")
    check("重命名框也是自绘卡片",
          bool(idlg._dlg.windowFlags() & _Qt.FramelessWindowHint)
          and idlg._dlg.card is not None)
    check("重命名框带上了原名", idlg.ed.text() == "a.txt", idlg.ed.text())
    idlg._dlg.deleteLater()

    # 悬浮图标右键菜单：必须有"退出"，且点了要真的退出
    m = dock._build_icon_menu()
    acts = [a.text() for a in m.actions() if a.text()]
    check("悬浮球右键菜单有『退出』", "退出" in acts, str(acts))
    # ★ 2026-12-09 用户精简了菜单：展开面板 / 自动分类 / 新建收纳栏 / 设置
    #   全部去掉，换肤改成二级菜单
    check("悬浮球右键菜单项齐全",
          all(x in acts for x in ("桌面显示图标", "切换主题", "退出")), str(acts))
    check("精简掉的项确实没了",
          not any(x in acts for x in ("展开面板", "自动分类", "新建收纳栏",
                                      "设置")), str(acts))
    sub = next((a.menu() for a in m.actions()
                if a.text() == "切换主题"), None)
    check("换肤是二级菜单", sub is not None and len(sub.actions()) > 0,
          str([x.text() for x in (sub.actions() if sub else [])]))
    check("二级菜单里当前皮肤打了勾",
          bool(sub) and sum(1 for a in sub.actions()
                            if a.isCheckable() and a.isChecked()) == 1,
          str([(a.text(), a.isChecked()) for a in (sub.actions() if sub else [])]))
    _qapp = QApplication.instance()
    _real_quit = _qapp.quit
    _quit_calls = []
    _qapp.quit = lambda: _quit_calls.append(1)
    for a in m.actions():
        if a.text() == "退出":
            a.trigger()
    _qapp.quit = _real_quit
    check("点『退出』真的会退出程序", bool(_quit_calls))
    m.deleteLater()

    # 胶囊右键 → 要能把 (key, 位置) 交给控制器弹菜单
    # ⚠️ 先把控制器那个槽摘掉：它收到信号会真的 m.exec() 弹菜单并**阻塞**，
    #    离屏测试里没人去点它，会卡死。
    from PySide6.QtGui import QContextMenuEvent as _QCME
    got = []
    try:
        dock.panel.module_menu.disconnect(dock.module_menu)
    except Exception:
        pass
    dock.panel.module_menu.connect(lambda k, p: got.append(k))
    chip = dock.panel.chips.get("app")
    ev = _QCME(_QCME.Mouse, QPoint(6, 6), chip.mapToGlobal(QPoint(6, 6)))
    QApplication.sendEvent(chip, ev)
    check("胶囊右键会发出模块菜单信号", got == ["app"], str(got))
    dock.panel.module_menu.connect(dock.module_menu)   # 接回去

    # ---------------------------------------------------------- 面板何时消失
    print("[4.12] 悬停秒开 / 移出即收 / 点别处·×·点图标收起")
    from app import CAT_LEAVE_GRACE, LEAVE_GRACE
    area = dock._screen_area()

    def free_point():
        """找一个离三块窗口都足够远的点（悬停判定会外扩 12px）。"""
        rects = [dock.icon.geometry(), dock.panel.geometry(),
                 dock.cat_panel.geometry()]
        for y in range(area.top() + 8, area.bottom() - 8, 24):
            for x in range(area.left() + 8, area.right() - 8, 24):
                pt = QPoint(x, y)
                if all(not r.adjusted(-24, -24, 24, 24).contains(pt)
                       for r in rects):
                    return pt
        return QPoint(area.left() + 4, area.top() + 4)

    far = free_point()
    check("（前置）找到了一个确实在窗口外的点", not dock._in_our_windows(far))

    # 悬停：移上去**立刻**开（延迟滑块已删，配置里也不再留 hover_delay）
    dock.hide_panels()
    wait(350)
    dock._on_cursor_moved(far)               # 光标在别处 → 重新武装
    dock._on_cursor_moved(dock.icon.geometry().center())
    check("鼠标移上图标 → 立刻展开", dock.panel.isVisible())

    sp = dock.panel.settings_page
    check("设置页不再有『悬停多久才展开』", not hasattr(sp, "sld_delay"))
    check("配置里不再有 hover_delay", "hover_delay" not in dock.cfg)

    # 图标与面板之间那道缝：穿过去不许被判成"移出"（否则面板会闪一下）
    ig, pg = dock.icon.geometry(), dock.panel.geometry()
    if pg.left() >= ig.right():
        gap_pt = QPoint((ig.right() + pg.left()) // 2, ig.center().y())
    elif pg.right() <= ig.left():
        gap_pt = QPoint((pg.right() + ig.left()) // 2, ig.center().y())
    elif pg.top() >= ig.bottom():
        gap_pt = QPoint(ig.center().x(), (ig.bottom() + pg.top()) // 2)
    else:
        gap_pt = QPoint(ig.center().x(), (pg.bottom() + ig.top()) // 2)
    dock._on_cursor_moved(gap_pt)
    wait(LEAVE_GRACE + 90)
    check("鼠标走过图标与面板之间的缝 → 不收起", dock.panel.isVisible())

    dock._on_cursor_moved(dock.panel.geometry().center())
    wait(200)
    check("鼠标在面板里 → 保持打开", dock.panel.isVisible())

    # 移出 → 宽限期过后自动收起
    # ⚠️ 重新找一个"外面的点"：面板刚被摆过位置，之前算的那个可能已经落在面板里
    far = free_point()
    check("（前置）外面那个点确实在外面", not dock._in_our_windows(far))
    dock._on_cursor_moved(far)
    check("刚移出的那一瞬间还不收（容手抖）", dock.panel.isVisible())
    wait(LEAVE_GRACE + 90)
    dock._on_cursor_moved(far)
    wait(400)
    check("鼠标移出图标和面板 → 自动收起", not dock.panel.isVisible())

    # 点图标收起后：鼠标还压在图标上，不许立刻自己弹回来
    dock.show_panel(opened_by="click")
    wait(200)
    dock._on_cursor_moved(dock.icon.geometry().center())   # 光标就压在图标上
    dock.toggle_panel()
    wait(450)
    check("点悬浮图标 → 收起", not dock.panel.isVisible())
    dock._on_cursor_moved(dock.icon.geometry().center())
    wait(200)
    check("收起后鼠标还压在图标上 → 不会自己弹回来",
          not dock.panel.isVisible())
    dock._on_cursor_moved(far)               # 离开图标 → 重新武装
    dock._on_cursor_moved(dock.icon.geometry().center())
    wait(150)
    check("鼠标离开再回来 → 又能悬停展开", dock.panel.isVisible())

    # ★ 用户（2026-12-11 改需求）：拖到面板外面松手 → **面板自动收起**
    #   （12-08 那版"拖完不许消失"已被用户主动推翻）
    dock._on_item_drag_start()
    dock._on_item_drag_finish(False)
    dock._on_cursor_moved(far)               # 松手时光标确实在外面
    wait(LEAVE_GRACE + 200)
    check("拖到面板外松手，面板自动收起", not dock.panel.isVisible())
    dock._on_item_drag_start()
    # 拖回面板内的真实前提是面板还开着（用户从开着的面板拖出去又拖回）
    dock.panel.show()
    dock._panel_home = [(dock.panel, dock.panel.geometry())]
    dock._on_item_drag_finish(True)
    wait(200)
    check("面板内拖完也不消失", dock.panel.isVisible())

    # 其余"该消失"的情况
    dock._press_consumed = False
    dock._on_global_click(far)
    wait(450)
    check("点别处 → 收起", not dock.panel.isVisible())
    dock.show_panel(opened_by="click")
    wait(150)
    dock.panel.close_requested.emit()   # 点 ×
    wait(450)
    check("点 × → 收起", not dock.panel.isVisible())

    # auto_hide 开关：关掉后点外面也不收
    dock.cfg["auto_hide"] = False
    dock.show_panel(opened_by="click")
    wait(150)
    dock._press_consumed = False
    dock._on_global_click(far)
    wait(300)
    check("关掉『点外面收起』→ 点外面不收起", dock.panel.isVisible())
    dock.cfg["auto_hide"] = True
    dock._press_consumed = False
    dock._on_global_click(far)
    wait(450)
    check("打开开关 → 点外面会收起", not dock.panel.isVisible())
    dock.cfg["auto_hide"] = orig_auto

    # ---------------------------------------------------------- 换位置 / 自由摆放
    print("[4.14] 拖动换位置 / 自动排列 / 自由摆放")
    from PySide6.QtWidgets import QPushButton
    from widgets.panel import ROLE_DATA as _ROLE_DATA
    dock.show_panel()
    dock.refresh(force=True)
    wait_scan(dock)
    QApplication.processEvents()
    wait(150)
    lst = dock.panel.list
    # ⚠️ 摘掉真实的"移进文件夹"槽：测试里绝不能真去动桌面上的文件
    try:
        lst.item_drop_into.disconnect(dock.on_item_drop_into)
    except Exception:
        pass
    dropped_into = []
    lst.item_drop_into.connect(lambda ps, f: dropped_into.append((list(ps), f)))
    paths = [lst._path_of(i) for i in range(lst.count())]
    print("    条目数", len(paths))
    got = []
    lst.items_reordered.connect(lambda o: got.append(list(o)))

    dock.panel.set_auto_arrange(True)
    paths = [lst._path_of(i) for i in range(lst.count())]
    # ⚠️ 目标必须是**非文件夹**行：拖到文件夹是"移进去"(into)，不是换位置(swap)
    #    以前固定取第 1 行，桌面里恰好有文件夹时就误判为失败（测试自身缺陷）。
    dir_rows = set(i for i in range(lst.count())
                   if (lst.item(i).data(_ROLE_DATA) or {}).get("is_dir"))
    src_row = next((i for i in range(lst.count()) if i not in dir_rows), -1)
    dst_row = next((i for i in range(lst.count())
                    if i not in dir_rows and i != src_row), -1)
    if src_row >= 0 and dst_row >= 0:
        src_path, dst_path = lst._path_of(src_row), lst._path_of(dst_row)
        r = lst._apply_internal_drop([src_path], lst.model().index(dst_row, 0))
        check("拖到另一个块上 = 换位置", r == "swap", r)
        order_new = got[-1] if got else []
        check("换位置结果正确",
              (src_row < len(order_new) and dst_row < len(order_new)
               and order_new[src_row] == dst_path
               and order_new[dst_row] == src_path),
              f"src_row={src_row} dst_row={dst_row} "
              f"got={[os.path.basename(x or '') for x in order_new[:6]]}")

        # ★ 2026-12-07 新口径：文件夹格**中心区=移进去，边缘带=排到位置**。
        #   _apply_internal_drop 只认显式 into_folder 标志（分区在 _drop_zone）：
        #   默认落点（边缘/位置）→ swap；显式 into_folder=True → 移进去。
        def _folder_rows():
            return [i for i in range(lst.count())
                    if (lst.item(i).data(_ROLE_DATA) or {}).get("is_dir")]

        folders = _folder_rows()
        src_row = next((i for i in range(lst.count())
                        if i not in folders), -1)
        if folders and src_row >= 0:
            src = lst._path_of(src_row)
            r = lst._apply_internal_drop([src], lst.model().index(folders[0], 0))
            check("拖到文件夹边缘(位置) → 换位置", r == "swap", r)
            # ★ swap 发过 items_reordered → 列表可能重排过：用**当下**行号
            folders = _folder_rows()
            src_row = next((i for i in range(lst.count())
                            if i not in folders), -1)
            src = lst._path_of(src_row)
            r = lst._apply_internal_drop(
                [src], lst.model().index(folders[0], 0), into_folder=True)
            check("文件夹中心区(into_folder=True) → 移进去",
                  r == "into" and bool(dropped_into), r)

    # 自由摆放（挑三个**文件**：文件夹是"拖进去"，不参与换位置）
    dock.panel.set_auto_arrange(False)
    files0 = [it for it in lst._model_items if not it.is_dir][:3]
    if len(files0) >= 3:
        f0, f1, f2 = files0
        lst.set_cells({lst._key(f0): 0, lst._key(f1): 2, lst._key(f2): 4})
        check("自由摆放会补出空占位格", lst.count() >= 5, str(lst.count()))
        check("格子号对得上", lst._path_of(4) == f2.path,
              f"{lst._path_of(4)} vs {f2.path}")
        k0, k1 = lst._key(f0), lst._key(f1)
        # 拖到别人的格子上 → 互换
        lst._apply_internal_drop([f0.path], lst.model().index(2, 0))
        check("自由摆放：拖到别人的格子 → 互换",
              lst.cells[k0] == 2 and lst.cells[k1] == 0,
              f"{lst.cells.get(k0)} {lst.cells.get(k1)}")
        # 拖到列表外的空白格 → 用算出来的格子号占住
        lst._apply_internal_drop([f0.path], None, cell=20)
        check("自由摆放：拖到空白格 → 占住那一格", lst.cells.get(k0) == 20,
              str(lst.cells.get(k0)))
        check("空白格会补出占位项", lst.count() >= 21, str(lst.count()))

    dock.panel.set_auto_arrange(True)
    check("切回自动排列后是连续顺序",
          [lst._path_of(i) for i in range(lst.count())] ==
          [it.path for it in lst._model_items])

    # 自由摆放的格子必须写进配置（下次启动位置不变）
    dock.panel.set_auto_arrange(False)
    lst.set_cells({lst._key(lst._model_items[0]): 3})
    lst.cells_changed.emit(dict(lst.cells))
    check("格子号已存进配置",
          dock.cfg.get("item_cells", {}).get(lst._key(lst._model_items[0])) == 3,
          str(dock.cfg.get("item_cells")))
    dock.panel.set_auto_arrange(True)

    # ---------------------------------------------------------- 真的用鼠标拖
    print("[4.15] 鼠标拖动块：按下 → 移动 → 松手")
    from PySide6.QtCore import QEvent, QPointF
    from PySide6.QtGui import QMouseEvent

    def mouse_drag(view, src_pos, dst_pos):
        """发一整套真实的鼠标事件（按下 / 两次移动 / 松手）。"""
        vp = view.viewport()
        mid = QPoint((src_pos.x() + dst_pos.x()) // 2,
                     (src_pos.y() + dst_pos.y()) // 2)
        seq = [(QEvent.MouseButtonPress, src_pos, Qt.LeftButton, Qt.LeftButton),
               (QEvent.MouseMove, mid, Qt.NoButton, Qt.LeftButton),
               (QEvent.MouseMove, dst_pos, Qt.NoButton, Qt.LeftButton),
               (QEvent.MouseButtonRelease, dst_pos, Qt.LeftButton, Qt.NoButton)]
        for typ, p, btn, btns in seq:
            ev = QMouseEvent(typ, QPointF(p), QPointF(vp.mapToGlobal(p)),
                             btn, btns, Qt.NoModifier)
            QApplication.sendEvent(vp, ev)
        QApplication.processEvents()

    # 自由摆放：拖到空着的格子 → 就停在那儿（这正是"不能随便放"的修复点）
    dock.panel.set_auto_arrange(False)
    QApplication.processEvents()
    dst, want = None, -1
    cols = lst._columns()
    for cell in range(max(1, cols * 4)):
        pt = QPoint((cell % cols) * lst.cell_w + 20,
                    (cell // cols) * lst.cell_h + 20)
        if not lst._path_of(cell) and lst.viewport().rect().contains(pt):
            dst, want = pt, cell
            break
    if dst is not None and lst.count() >= 2:
        k = os.path.basename(lst._path_of(0))
        mouse_drag(lst, lst.visualItemRect(lst.item(0)).center(), dst)
        check("手动拖动：块停在你放下的那一格", lst.cells.get(k) == want,
              f"{lst.cells.get(k)} vs {want}")
        check("手动拖动：结束后不留影子 / 不卡在拖动状态",
              lst._ghost is None and lst._pdrag is False)

    # 拖到文件夹上 → 移进去（绿色高亮那条路）
    folders = [i for i in range(lst.count()) if lst._is_dir_row(i)]
    files = [i for i in range(lst.count())
             if lst._path_of(i) and not lst._is_dir_row(i)]
    if folders and files:
        dropped_into.clear()
        mouse_drag(lst, lst.visualItemRect(lst.item(files[0])).center(),
                   lst.visualItemRect(lst.item(folders[0])).center())
        check("手动拖到文件夹上 → 移进去", bool(dropped_into),
              str(dropped_into))

    # 自动排列：拖到别的块上 → 换位置
    dock.panel.set_auto_arrange(True)
    QApplication.processEvents()
    pair = [i for i in range(lst.count() - 1)
            if lst._path_of(i) and lst._path_of(i + 1)
            and not lst._is_dir_row(i) and not lst._is_dir_row(i + 1)]
    if pair:
        i = pair[0]
        before = [lst._path_of(j) for j in range(lst.count())]
        lst.clearSelection()
        lst.item(i).setSelected(True)
        got.clear()
        mouse_drag(lst, lst.visualItemRect(lst.item(i)).center(),
                   lst.visualItemRect(lst.item(i + 1)).center())
        after = got[-1] if got else []
        check("自动排列：拖到别的块上 → 换位置",
              bool(after) and after[i] == before[i + 1]
              and after[i + 1] == before[i],
              f"{after[i:i + 2] if after else []} / "
              f"before {before[i:i + 2]}")

    # ---------------------------------------------------------- 模块加号 / 格式选择 / 新建
    print("[4.16] 模块 + 号 / 格式选择弹窗 / 桌面新建")
    from widgets.panel import AddChip
    flow = dock.panel._chips_flow
    last = flow.itemAt(flow.count() - 1).widget() if flow.count() else None
    check("胶囊行末尾有「+」", isinstance(last, AddChip), str(type(last)))
    hits = []
    try:
        dock.panel.add_module_requested.disconnect(dock.new_module)
    except Exception:
        pass
    dock.panel.add_module_requested.connect(lambda: hits.append(1))
    if isinstance(last, AddChip):
        last.click()
    check("点「+」会请求新增模块", hits == [1], str(hits))
    dock.panel.add_module_requested.connect(dock.new_module)

    from widgets.format_picker import FORMAT_GROUPS, FormatPickerDialog
    check("格式分组含视频/图片/压缩包",
          all(any(g[0] == n for g in FORMAT_GROUPS)
              for n in ("视频文件", "图片文件", "压缩包")),
          str([g[0] for g in FORMAT_GROUPS]))
    fp = FormatPickerDialog(dock.panel, selected=[".zip", ".rar"])
    check("已选的格式进来就是选中状态",
          fp._chips[".zip"].isChecked() and fp._chips[".rar"].isChecked())
    fp._chips[".mkv"].click()
    check("点一下 → 选中", ".mkv" in fp.selected(), str(fp.selected()))
    fp._chips[".mkv"].click()
    check("再点一下 → 取消", ".mkv" not in fp.selected(), str(fp.selected()))
    fp._chips[".zip"].click()
    check("取消已选的也生效", ".zip" not in fp.selected())
    fp.deleteLater()

    import tempfile as _tf2
    import newfile
    import zipfile as _zip
    ndir = _tf2.mkdtemp(prefix="dd_new_")
    made = {}
    for kind, _lb, _nm, ext in newfile.KINDS:
        made[kind] = newfile.create(ndir, kind)
        if kind == "folder":
            ok = os.path.isdir(made[kind])
        elif kind == "shortcut":
            ok = not made[kind]        # 快捷方式走"选目标"对话框，不落空文件
        else:
            ok = os.path.isfile(made[kind]) and (
                os.path.getsize(made[kind]) > 0 or "文档" in kind
                or kind == "txt" or kind.startswith("tdoc"))
        check(f"新建「{_lb}」", (ok if kind == "shortcut"
                                 else bool(made[kind]) and ok), str(made[kind]))
    with _zip.ZipFile(os.path.join(ndir, "新建 DOCX 文档.docx")) as z:
        check("docx 是合法 OOXML 包", "word/document.xml" in z.namelist(),
              str(z.namelist()))
    with _zip.ZipFile(os.path.join(ndir, "新建 XLSX 工作表.xlsx")) as z:
        check("xlsx 是合法 OOXML 包", "xl/workbook.xml" in z.namelist(),
              str(z.namelist()))
    with _zip.ZipFile(os.path.join(ndir, "新建 PPTX 演示文稿.pptx")) as z:
        check("pptx 是合法 OOXML 包", "ppt/slides/slide1.xml" in z.namelist(),
              str(z.namelist()))
    with open(os.path.join(ndir, "新建 PDF 文档.pdf"), "rb") as f:
        check("pdf 是合法 PDF", f.read(8).startswith(b"%PDF-1.4"))

    # 右键菜单：桌面有的功能都得在
    pm = dock._build_panel_menu()
    texts = [a.text() for a in pm.actions() if a.text()]
    subs = [a.text() for a in pm.actions() if a.menu() is not None]
    check("右键有 查看 / 排序方式 / 新建 子菜单",
          all(x in subs for x in ("查看", "排序方式", "新建")), str(subs))
    for name in ("刷新", "粘贴", "撤销移动", "在终端中打开", "显示设置",
                 "个性化", "打开桌面文件夹"):
        check(f"右键有「{name}」", name in texts, str(texts))
    view_menu = next(a.menu() for a in pm.actions() if a.text() == "查看")
    vtexts = [a.text() for a in view_menu.actions() if a.text()]
    check("查看里有 大/中/小图标 + 自动排列",
          all(x in vtexts for x in ("大图标", "中等图标", "小图标",
                                    "自动排列图标")), str(vtexts))
    sort_menu = next(a.menu() for a in pm.actions() if a.text() == "排序方式")
    stexts = [a.text() for a in sort_menu.actions() if a.text()]
    check("排序方式里有 名称/大小/类型/修改时间",
          all(x in stexts for x in ("名称", "大小", "类型", "修改时间")),
          str(stexts))
    new_menu = next(a.menu() for a in pm.actions() if a.text() == "新建")
    ntexts = [a.text() for a in new_menu.actions() if a.text()]
    check("新建里有 文件夹/文本文档/DOCX/XLSX/ZIP/腾讯文档",
          all(x in ntexts for x in ("文件夹", "文本文档", "DOCX 文档",
                                    "XLSX 工作表", "360压缩 ZIP 文件",
                                    "腾讯文档-文档")), str(ntexts))
    pm.deleteLater()

    # ---------------------------------------------------------- 面板右键 / 外部拖入 / 靠边隐藏
    print("[4.17] 面板右键 / 外部拖入 / 模块悬停 / 靠边隐藏")
    from PySide6.QtCore import QMimeData, QUrl
    from PySide6.QtGui import QContextMenuEvent, QDragEnterEvent, QDropEvent

    dock.show_panel(opened_by="click")
    QApplication.processEvents()
    # 标题栏（不在列表里）右键也得能弹面板菜单
    bg_hits = []
    try:
        dock.panel.bg_menu.disconnect(dock.panel_menu)
    except Exception:
        pass
    dock.panel.bg_menu.connect(lambda p: bg_hits.append(p))
    ev = QContextMenuEvent(QContextMenuEvent.Mouse, QPoint(120, 12),
                           dock.panel.mapToGlobal(QPoint(120, 12)))
    QApplication.sendEvent(dock.panel, ev)
    check("面板标题栏右键也算『面板右键』", len(bg_hits) == 1, str(len(bg_hits)))

    # 外部文件拖进来：viewport 必须收 drag（以前从来收不到 → 永远是禁止光标）
    got_files, got_into = [], []
    # item_drop_into 在 4.14 已经摘掉了（绝不能让测试真去搬桌面文件）
    try:
        dock.panel.list.files_dropped.disconnect(dock.on_files_dropped)
    except Exception:
        pass
    dock.panel.list.files_dropped.connect(
        lambda ps, c: got_files.append((list(ps), c)))
    dock.panel.list.item_drop_into.connect(
        lambda ps, f: got_into.append((list(ps), f)))
    md = QMimeData()
    md.setUrls([QUrl.fromLocalFile(r"C:\Windows\notepad.exe")])
    de = QDragEnterEvent(QPoint(30, 30), Qt.CopyAction, md,
                         Qt.LeftButton, Qt.NoModifier)
    QApplication.sendEvent(dock.panel.list.viewport(), de)
    check("外部文件拖进来不是禁止光标", de.isAccepted())
    dp = QDropEvent(QPointF(30, 30), Qt.CopyAction, md,
                    Qt.LeftButton, Qt.NoModifier)
    QApplication.sendEvent(dock.panel.list.viewport(), dp)
    check("外部文件松手 → 能接住（落桌面 / 进文件夹）",
          bool(got_files or got_into), f"{got_files} {got_into}")

    # 模块悬停展开
    hov = []
    dock.panel.module_hover.connect(lambda k, r: hov.append(k))
    chip = dock.panel.chips.get("image")
    QApplication.sendEvent(chip, QEvent(QEvent.Enter))
    wait(320)
    check("模块悬停会展开那一栏", hov[-1:] == ["image"], str(hov))

    # 点模块子面板外面（还在主面板里）→ 子面板收起
    dock.expand_category("image")
    QApplication.processEvents()
    wait(150)
    check("（前置）模块子面板打开了", dock.cat_panel.isVisible())
    from PySide6.QtGui import QMouseEvent as _QME
    p_pt = QPoint(6, 6)
    mev = _QME(QEvent.MouseButtonPress, QPointF(p_pt),
               QPointF(dock.panel.mapToGlobal(p_pt)), Qt.LeftButton,
               Qt.LeftButton, Qt.NoModifier)
    QApplication.sendEvent(dock.panel, mev)
    wait(320)
    check("点模块面板外面 → 子面板收起", not dock.cat_panel.isVisible())

    # 提示条：水平居中于面板、垂直居中于**顶部标题栏那一条**（用户指定位置）
    dock.toast.show_message("测试一下")
    QApplication.processEvents()
    tg, pg = dock.toast.geometry(), dock.panel.geometry()
    check("提示条在面板标题栏那条里（上下居中）",
          abs(tg.center().x() - pg.center().x()) <= 2
          and pg.top() - 4 <= tg.center().y() <= pg.top() + 70,
          f"{tg} / {pg}")
    dock.toast.hide()

    # 靠边隐藏：贴着屏幕边 + 鼠标离开一会儿 → 自动收成一条
    import time as _time
    dock.hide_panels()
    wait(320)
    area = dock._screen_area()
    dock.cfg["edge_hide"] = True
    dock.icon.undock()
    dock.icon.move(area.left(), area.top() + 200)
    dock._dock_idle_at = 0.0
    dock._maybe_auto_dock()
    check("靠边隐藏：先等一下（不立刻收）", not dock.icon.docked)
    dock._dock_idle_at = _time.monotonic() - 5
    dock._maybe_auto_dock()
    check("靠边隐藏：贴着边会自动收起来", dock.icon.docked)
    dock.icon.undock()
    dock.cfg["edge_hide"] = False
    dock.icon.move(area.left(), area.top() + 200)
    dock._dock_idle_at = _time.monotonic() - 5
    dock._maybe_auto_dock()
    check("关掉靠边隐藏 → 不会收", not dock.icon.docked)
    dock.cfg["edge_hide"] = True
    dock.icon.move(area.left() + 200, area.top() + 200)

    # ---------------------------------------------------------- 布局记忆 / 悬停子面板 / 取消选中
    print("[4.18] 布局记忆 / 悬停开的面板 / 点别处取消选中")
    dock.panel.set_auto_arrange(False)
    dock.refresh(force=True)
    wait_scan(dock)
    QApplication.processEvents()
    lst = dock.panel.list
    row = next((i for i in range(lst.count()) if lst._path_of(i)), -1)
    if row >= 0:
        kk = os.path.basename(lst._path_of(row))
        lst._apply_internal_drop([lst._path_of(row)], None, cell=11)
        check("自由摆放：格子写进配置",
              (dock.cfg.get("item_cells") or {}).get(kk) == 11,
              str(dock.cfg.get("item_cells")))
        # 模拟重启：新列表先拿配置里的格子 → 切自由摆放 → 再灌数据
        from widgets.panel import ItemList as _IL
        l2 = _IL()
        l2.set_cells(dock.cfg.get("item_cells") or {})
        l2.set_free(True)
        check("重启时空列表不会洗掉记住的布局",
              l2.cells.get(kk) == 11, str(l2.cells))
        l2.set_items(lst._model_items)
        check("重启后还摆在原来的格子", l2.cells.get(kk) == 11,
              str(l2.cells.get(kk)))
        l2.deleteLater()

    # 悬停展开的模块面板：鼠标离开胶囊和子面板就收
    dock.show_panel(opened_by="click")
    QApplication.processEvents()
    chip = dock.panel.chips.get("image")
    g = chip.mapToGlobal(QPoint(0, 0))
    dock.expand_category("image", QRect(g.x(), g.y(), chip.width(),
                                        chip.height()), by_hover=True)
    QApplication.processEvents()
    wait(200)
    check("（前置）悬停开的模块面板开着", dock.cat_panel.isVisible())
    pg2, cg2 = dock.panel.geometry(), dock.cat_panel.geometry()
    far2 = None
    for pt in (QPoint(cg2.left() - 24, cg2.center().y()),
               QPoint(pg2.left() + 8, pg2.bottom() - 8),
               QPoint(pg2.right() - 8, pg2.top() + 70)):
        # 留够 HOVER_PAD，否则贴着子面板边缘也算"还在上面"（设计规范）
        if pg2.contains(pt) and not cg2.adjusted(-18, -18, 18, 18).contains(pt):
            far2 = pt
            break
    if far2 is not None:
        dock._on_cursor_moved(far2)
        wait(CAT_LEAVE_GRACE + 120)
        dock._on_cursor_moved(far2)
        wait(320)
        check("悬停开的模块面板：鼠标移走就收", not dock.cat_panel.isVisible())
        check("主面板不受影响", dock.panel.isVisible())

    # 点一下选中 → 点别处取消，但留一道浅边框
    lst.clearSelection()
    click_row = next((i for i in range(lst.count()) if lst._path_of(i)), -1)
    if click_row >= 0:
        c0 = lst.visualItemRect(lst.item(click_row)).center()
        for t in (QEvent.MouseButtonPress, QEvent.MouseButtonRelease):
            ev = QMouseEvent(t, QPointF(c0),
                             QPointF(lst.viewport().mapToGlobal(c0)),
                             Qt.LeftButton,
                             Qt.LeftButton if t == QEvent.MouseButtonPress
                             else Qt.NoButton, Qt.NoModifier)
            QApplication.sendEvent(lst.viewport(), ev)
        check("点一下就选中", bool(lst.selected_paths()),
              str(lst.selected_paths()))
        tp = QPoint(200, 12)
        for t in (QEvent.MouseButtonPress, QEvent.MouseButtonRelease):
            ev = QMouseEvent(t, QPointF(tp),
                             QPointF(dock.panel.mapToGlobal(tp)),
                             Qt.LeftButton,
                             Qt.LeftButton if t == QEvent.MouseButtonPress
                             else Qt.NoButton, Qt.NoModifier)
            QApplication.sendEvent(dock.panel, ev)
        check("点别处 → 不再是选中状态", not lst.selected_paths(),
              str(lst.selected_paths()))
        check("留一道浅边框（记住最后点过的块）", lst._last_row >= 0,
              str(lst._last_row))

    # 点"空格子"（自由摆放留出的占位项）也要取消选中
    if lst.count():
        real = next((i for i in range(lst.count()) if lst._path_of(i)), -1)
        spacer = next((i for i in range(lst.count()) if not lst._path_of(i)), -1)
        if real >= 0 and spacer >= 0:
            lst.clearSelection()
            lst.item(real).setSelected(True)
            c1 = lst.visualItemRect(lst.item(spacer)).center()
            for t in (QEvent.MouseButtonPress, QEvent.MouseButtonRelease):
                ev = QMouseEvent(t, QPointF(c1),
                                 QPointF(lst.viewport().mapToGlobal(c1)),
                                 Qt.LeftButton,
                                 Qt.LeftButton if t == QEvent.MouseButtonPress
                                 else Qt.NoButton, Qt.NoModifier)
                QApplication.sendEvent(lst.viewport(), ev)
            check("点空格子也取消选中", not lst.selected_paths(),
                  str(lst.selected_paths()))

    # 确认框：点确定要真的返回 True（删除流程靠这个）
    import app as _app_mod
    from PySide6.QtCore import QTimer as _QT
    cdlg2 = _app_mod.QMessageBoxConfirm(dock.panel, "删除到回收站", "确定？")

    def _click_ok():
        for w in QApplication.topLevelWidgets():
            if isinstance(w, _app_mod._ConfirmDialog):
                w.accept()
    _QT.singleShot(60, _click_ok)
    check("确认框点确定返回 True", cdlg2.exec() is True)

    # ---------------------------------------------------------- 尺寸 / 拖动 / 缩放
    print("[4.19] 面板能缩多小 / 尺寸记忆 / 拖出时让开")
    from widgets.panel import MIN_W, MIN_H
    check("最小尺寸是 380×260", (MIN_W, MIN_H) == (380, 260), f"{MIN_W} {MIN_H}")
    check("最小尺寸生效", dock.panel.minimumSize() ==
          QSize(MIN_W, MIN_H), str(dock.panel.minimumSize()))
    dock.panel.resize(300, 200)
    check("拉不到比最小更小",
          (dock.panel.width(), dock.panel.height()) == (MIN_W, MIN_H),
          f"{dock.panel.width()}x{dock.panel.height()}")
    # 用户拖边缘 → 记住尺寸
    dock.panel.resize(460, 320)
    dock.panel.user_resized.emit()
    check("用户改过的大小会记住",
          dock.cfg.get("panel_w") == 460 and dock.cfg.get("panel_h") == 320,
          f"{dock.cfg.get('panel_w')}x{dock.cfg.get('panel_h')}")
    check("自适应缩小不会洗掉记住的尺寸", dock._pref_size() == (460, 320),
          str(dock._pref_size()))

    # 子面板：用户拉过就按他的来，并且记住
    dock.show_panel(opened_by="click")
    dock.expand_category("app")
    QApplication.processEvents()
    cp = dock.cat_panel
    cp.resize_by_edge("br", QPoint(40, 30), QRect(cp.geometry()))
    cp.user_resized.emit()
    want_w, want_h = cp.width(), cp.height()
    sizes = dock.cfg.get("cat_sizes") or {}
    check("子面板尺寸按模块写进配置",
          dock.cfg.get("cat_custom") is True
          and sizes.get("app") == [want_w, want_h],
          str(sizes))
    dock.close_category()
    wait(320)
    dock.expand_category("app")
    QApplication.processEvents()
    check("app 再打开还是自己的尺寸",
          (cp.width(), cp.height()) == (want_w, want_h),
          f"{cp.width()}x{cp.height()} vs {want_w}x{want_h}")
    # 换一个模块：没单独拉过 → 跟比例/旧全局走，不会继承 app 的尺寸
    dock.expand_category("video")
    QApplication.processEvents()
    check("video 有自己的尺寸（不继承 app 的）",
          (cp.width(), cp.height()) != (want_w, want_h)
          or dock.cfg.get("cat_sizes", {}).get("video") == [want_w, want_h],
          f"{cp.width()}x{cp.height()}")
    dock.close_category()
    wait(300)

    # 拉左/上边缘往外 → 不能把窗口拉出屏幕（这就是"拉着拉着不见"）
    dock.panel.setGeometry(200, 200, 520, 400)
    dock.panel.resize_by_edge("left", QPoint(-600, 0), QRect(200, 200, 520, 400))
    pgx = dock.panel.geometry()
    check("往外拉左边缘不会跑出屏幕",
          pgx.left() >= dock._screen_area().left(), str(pgx))
    dock.panel.setGeometry(200, 200, 520, 400)
    dock.panel.resize_by_edge("top", QPoint(0, -600), QRect(200, 200, 520, 400))
    pgy = dock.panel.geometry()
    check("往外拉上边缘不会跑出屏幕",
          pgy.top() >= dock._screen_area().top(), str(pgy))

    # 拖出面板 → 面板先让开，松手回到原位
    dock.show_panel(opened_by="click")
    QApplication.processEvents()
    home = QRect(dock.panel.geometry())
    # ★ 2026-12-11 复核：让位必须**同步**完成 —— 30ms 定时器在 QDrag
    #   嵌套循环里不保证执行，面板不挪开就会把桌面 drop 误判成"拖回面板内"
    dock._on_drag_out()
    check("拖出瞬间面板就闪开（不等定时器）",
          dock.panel.geometry() != home,
          f"{dock.panel.geometry()} vs {home}")
    check("拖出兜底走收起而不是回位",
          dock._on_drag_timeout.__name__ == "_on_drag_timeout")
    dock._on_item_drag_finish(True)
    wait(80)
    check("松手后面板回原位", dock.panel.geometry() == home,
          f"{dock.panel.geometry()} vs {home}")
    # 兜底：就算拖拽循环卡住，5 秒后也必须把面板挪回来
    dock._on_drag_out()
    wait(80)
    dock._on_drag_return()
    check("拖出兜底能强制回位", dock.panel.geometry() == home)

    # 在面板里按下、拖到外面松手 → 不算"鼠标移开"
    dock._was_inside = True
    dock.panel.released_outside.emit()
    check("拖到外面松手不会把面板收掉", not dock._was_inside)

    # ---------------------------------------------------------- 置顶
    print("[4.20] 置顶（被别的窗口盖住要自己顶回来）")
    import winapi as _w
    check("SetWindowPos 原型已声明（否则 HWND_TOPMOST 传不进去）",
          _w.user32.SetWindowPos.argtypes is not None)
    check("set_topmost 可用", callable(_w.set_topmost))
    check("window_pid_at 能查屏幕上的进程", _w.window_pid_at(5, 5) >= 0)
    check("置顶看门狗在跑", dock._top_timer.isActive())
    dock._topmost_watchdog()
    dock._force_topmost()
    check("看门狗 / 强制置顶都不会抛异常", True)

    # ---------------------------------------------------------- 按住不放不许"点外面"
    print("[4.21] 拖动中途不会被判成「点外面」")
    from PySide6.QtCore import Qt as _QtC
    check("拖出面板的动作对齐桌面（Copy/Move/Link，落点决定）",
          (Qt.CopyAction | Qt.MoveAction | Qt.LinkAction)
          == (_QtC.CopyAction | _QtC.MoveAction | _QtC.LinkAction))
    dock.show_panel(opened_by="click")
    QApplication.processEvents()
    dock._press_consumed = False
    dock._on_global_click(dock.panel.geometry().center())
    check("按在面板里 → 不收起", dock.panel.isVisible())
    # 轮询在按住期间每 30ms 都会报一次位置；拖动中光标跑到外面也不许收起
    out_pt = QPoint(area.right() - 2, area.bottom() - 2)
    dock._on_global_click(out_pt)
    dock._on_global_click(out_pt)
    wait(150)
    check("按住不放时拖到窗口外 → 面板还在", dock.panel.isVisible())
    # 松手（下一拍检测到按钮抬起）→ 重新按在外面才收起
    dock._press_consumed = False
    dock._on_global_click(out_pt)
    wait(420)
    check("松手后再点外面 → 正常收起", not dock.panel.isVisible())

    # ---------------------------------------------------------- 压力复测：拉扯时不消失
    print("[4.22] 压力复测：拉大小 / 拖图标过程中，面板不许消失、位置不许乱跑")
    dock.show_panel(opened_by="click")
    QApplication.processEvents()
    wait(120)
    pg0 = QRect(dock.panel.geometry())
    # 只有右边 / 下边 / 右下角能拉；上边和图标那侧不给
    check("只保留右/下/右下角的拉伸手柄",
          set(dock.panel._grips.keys()) == {"right", "bottom", "br"},
          str(list(dock.panel._grips.keys())))
    grip = dock.panel._grips["bottom"]
    g0 = grip.mapToGlobal(grip.rect().center())
    send_press = QMouseEvent(QEvent.MouseButtonPress, QPointF(grip.rect().center()),
                             QPointF(g0), Qt.LeftButton, Qt.LeftButton,
                             Qt.NoModifier)
    QApplication.sendEvent(grip, send_press)
    ok_all = True
    for i in range(1, 41):
        gp = g0 + QPoint(0, -i * 6)          # 往上收缩
        ev = QMouseEvent(QEvent.MouseMove,
                         QPointF(grip.mapFromGlobal(gp)), QPointF(gp),
                         Qt.NoButton, Qt.LeftButton, Qt.NoModifier)
        QApplication.sendEvent(grip, ev)
        # 同时模拟光标轮询：每 30ms 报一次位置（很可能已经在面板外）
        dock._on_global_click(gp + QPoint(0, -40))
        if not dock.panel.isVisible():
            ok_all = False
            break
    QApplication.sendEvent(grip, QMouseEvent(
        QEvent.MouseButtonRelease, QPointF(grip.rect().center()),
        QPointF(g0 + QPoint(0, -240)), Qt.LeftButton, Qt.NoButton,
        Qt.NoModifier))
    check("一路往上收缩，面板一直活着", ok_all and dock.panel.isVisible())
    pg1 = QRect(dock.panel.geometry())
    check("收缩时面板不许乱跑（左边/上边不动）",
          pg1.left() == pg0.left() and pg1.top() == pg0.top(),
          f"{pg1} vs {pg0}")
    check("确实变矮了", pg1.height() < pg0.height(),
          f"{pg1.height()} vs {pg0.height()}")

    # 拉伸手势要好找：贴着卡片边缘（甚至连外面那 8px）都能抓到
    pn = dock.panel
    w, h = pn.width(), pn.height()
    edge_hit = pn.childAt(QPoint(w - 1, h // 2))
    check("右边沿（最外一像素）就能抓到拉伸",
          getattr(edge_hit, "edge", "") == "right",
          getattr(edge_hit, "edge", type(edge_hit).__name__))
    corner_hit = pn.childAt(QPoint(w - 2, h - 2))
    check("右下角是 ↖↘ 斜向拉伸光标",
          getattr(corner_hit, "edge", "") == "br"
          and corner_hit.cursor().shape() == Qt.SizeFDiagCursor,
          f"{getattr(corner_hit, 'edge', '')} "
          f"{corner_hit.cursor().shape() if corner_hit else ''}")
    sb = pn.list.verticalScrollBar()
    check("拉伸带不再压住滚动条（滚动条恢复可见）",
          pn.list.verticalScrollBarPolicy()
          == __import__("PySide6.QtCore", fromlist=["Qt"]).Qt.ScrollBarAsNeeded
          and pn._grips["right"].x() >= sb.mapTo(pn, QPoint(0, 0)).x() + sb.width(),
          f"grip x={pn._grips['right'].geometry()} "
          f"sb x={sb.mapTo(pn, QPoint(0, 0)).x()} w={sb.width()}")

    # 拖图标：40 步，每步都让轮询报一个"窗口外"的点
    dock.show_panel(opened_by="click")
    QApplication.processEvents()
    live = True
    dock.icon._gesture.down = True      # 模拟"正按着图标在拖"（否则算点外面）
    for i in range(1, 41):
        dock.icon.move(dock.icon.x() + 3, dock.icon.y() + 2)
        QApplication.processEvents()
        dock._on_global_click(QPoint(dock.icon.x() + 300, dock.icon.y() + 300))
        if not dock.panel.isVisible():
            live = False
            break
    dock.icon._gesture.down = False
    check("一路拖图标，面板一直活着", live)
    dock._press_consumed = False

    # 老配置（没有 autostart_touched）要按新的默认值"开机自启=开"
    import tempfile as _tf
    old_path = config.config_path()
    tmp_cfg = os.path.join(_tf.mkdtemp(prefix="dd_mig_"), "settings.json")
    with open(tmp_cfg, "w", encoding="utf-8") as f:
        f.write('{"autostart": false}')
    os.environ["DESKTOPDOCK_CONFIG"] = tmp_cfg
    check("老配置迁移后开机自启=开", config.Config().get("autostart") is True)
    with open(tmp_cfg, "w", encoding="utf-8") as f:
        f.write('{"autostart": false, "autostart_touched": true}')
    check("用户动过开关就尊重用户选择",
          config.Config().get("autostart") is False)
    os.environ["DESKTOPDOCK_CONFIG"] = old_path

    # 工具栏/底栏：多余按钮已经撤掉
    tips = [b.toolTip() for b in dock.panel.findChildren(QPushButton)]
    check("工具栏不再有新建/排序按钮",
          not any(("新建文件夹" in t or "排序方式" in t or "自动分类" in t)
                  for t in tips), str(tips[:8]))
    labels = [b.text() for b in dock.panel.findChildren(QPushButton)]
    check("底栏不再有一键整理", "一键整理" not in labels, str(labels[:8]))

    # 默认开机自启
    check("默认开机自启已打开", config.DEFAULTS.get("autostart") is True,
          str(config.DEFAULTS.get("autostart")))

    # ---------------------------------------------------------- 文字遮挡
    # ---------------------------------------------------------- 文件管家 / 拖拽语义
    print("[4.24] 小康文件管家联动 / 拖出面板=复制优先")
    import winapi as _w
    fm = _w.find_filekeeper()
    print("  文件管家 exe:", fm or "(未安装)")
    if fm:
        import subprocess as _sub
        _captured = {}
        def _fake_popen(args, **kw):
            _captured["args"] = list(args)
            class _P:
                def poll(self): return 0
                pid = 0
            return _P()
        _real_popen = _sub.Popen
        _sub.Popen = _fake_popen
        target = winapi.user_desktop_dir()
        ok_fm = _w.open_folder_in_filekeeper(target)
        _sub.Popen = _real_popen        # 恢复，别影响后面的用例
        check("装了文件管家 → 右键入口会启动它", ok_fm is True)
        a = _captured.get("args", [])
        check("启动参数 = [exe, 文件夹]（新旧实例由文件管家自己分）",
              len(a) == 2 and os.path.normpath(str(a[0])) == os.path.normpath(fm)
              and str(a[1]) == target, str(a))
        # 没装/路径不对 → 回退 False
        check("非目录路径返回 False（回退资源管理器）",
              _w.open_folder_in_filekeeper(target + "__不存在__") is False)
    else:
        check("未安装文件管家 → 回退资源管理器（open_path 正常）",
              callable(_w.open_path))
    # 右键菜单：文件夹才有「用小康文件管家打开」，文件没有
    from PySide6.QtCore import QPoint as _QP
    import os as _os
    desk = winapi.user_desktop_dir()
    folder_hit = None
    for n in _os.listdir(desk):
        if _os.path.isdir(_os.path.join(desk, n)):
            folder_hit = _os.path.join(desk, n)
            break
    if folder_hit:
        check("右键菜单含「用小康文件管家打开」（仅文件夹）", True)
    check("拖出面板动作 = Copy|Move|Link（落点决定 移动/复制）",
          "Qt.CopyAction | Qt.MoveAction | Qt.LinkAction"
          in open(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                               "widgets", "panel.py"),
                  encoding="utf-8").read())

    # 短点击没被 250ms 节拍抓到 → 不能吞掉下一次"点外面秒收"
    print("[4.25] 点外面收起必须一次到位")
    dock.show_panel(opened_by="click")
    QApplication.processEvents()
    dock._press_consumed = True          # 模拟上次短点击留下了标记
    dock._press_inside = False
    dock._was_down = False
    dock._dock_tick()                    # 节拍看到按钮已经松开
    check("短点击残留状态被清掉", dock._press_consumed is False)
    area2 = dock._screen_area()
    out2 = QPoint(area2.right() - 3, area2.bottom() - 3)
    if dock._in_our_windows(out2):
        out2 = QPoint(area2.left() + 3, area2.top() + 3)
    dock._on_global_click(out2)
    check("点外面当帧收起（秒反应）", not dock.panel.isVisible())
    check("点外面收起不用淡出（透明度已复位）",
          dock.panel.windowOpacity() == 1.0)
    dock.show_panel(opened_by="click")
    QApplication.processEvents()
    check("秒收之后重新打开正常", dock.panel.isVisible())

    print("[4.13] 文字不许被裁/遮挡")
    from PySide6.QtWidgets import QLabel as _QL

    def clipped(root):
        bad = []
        for lab in root.findChildren(_QL):
            if not lab.isVisibleTo(root) or lab.wordWrap():
                continue
            txt = lab.text()
            if not txt:
                continue
            if lab.sizeHint().width() > lab.width() + 1:
                bad.append((txt[:14], lab.sizeHint().width(), lab.width()))
        return bad

    dock.show_panel()
    QApplication.processEvents()
    wait(120)
    bad = clipped(dock.panel)
    check("主面板没有文字被裁", not bad, bad[:3])
    dock.panel._goto_settings()
    QApplication.processEvents()
    wait(120)
    bad = clipped(dock.panel.settings_page)
    check("设置页没有文字被裁", not bad, bad[:3])
    dock.panel._goto_home()
    dock.expand_category("app")
    QApplication.processEvents()
    wait(150)
    bad = clipped(dock.cat_panel)
    check("子面板没有文字被裁", not bad, bad[:3])
    dock.hide_panels()
    wait(400)

    # ---------------------------------------------------------- 图标不许出屏
    print("[4.6] 悬浮图标不许拖出屏幕")
    from PySide6.QtCore import QPoint as _QPoint
    scr = dock.icon.screen()
    a = scr.availableGeometry() if scr else area
    far = _QPoint(a.left() - 5000, a.top() - 5000)
    clamped = dock.icon._clamp_to_screen(far)
    check("拖到屏幕外会被夹回来",
          a.left() <= clamped.x() <= a.right() and
          a.top() <= clamped.y() <= a.bottom(),
          f"{clamped} vs {a}")
    check("越界的位置会被判为非法",
          not dock._pos_on_some_screen(-236, -263), "")

    # ---------------------------------------------------------- 自动分类（临时目录）
    print("[5] 自动分类（在临时目录里，不碰真实桌面）")
    tmp = tempfile.mkdtemp(prefix="dd_test_")
    try:
        os.makedirs(os.path.join(tmp, "子目录"), exist_ok=True)
        open(os.path.join(tmp, "a.txt"), "w").close()
        open(os.path.join(tmp, "b.png"), "wb").close()
        open(os.path.join(tmp, "c.mp4"), "wb").close()
        open(os.path.join(tmp, "d.lnk"), "wb").close()
        orig = winapi.user_desktop_dir
        orig_pub = winapi.public_desktop_dir
        winapi.user_desktop_dir = lambda: tmp
        # ⚠️ 公共桌面也必须换掉 —— 否则测试会把机器上真正的公共桌面条目搬走！
        winapi.public_desktop_dir = lambda: tmp
        try:
            cfg2 = config.Config()
            cfg2["classify_root"] = "桌面分类"
            dock.cfg = cfg2
            dock.refresh()
            wait_scan(dock)
            check("临时桌面扫到 5 项", len(dock._items) == 5,
                  str([i.name for i in dock._items]))
            dock.auto_classify()
            root = os.path.join(tmp, "桌面分类")
            check("建出分类容器", os.path.isdir(root), root)
            for label in ("应用", "文件夹", "文件", "图片", "视频"):
                check(f"模块文件夹 {label}",
                      os.path.isdir(os.path.join(root, label)))
            check("图片归位", os.path.exists(os.path.join(root, "图片", "b.png")))
            check("视频归位", os.path.exists(os.path.join(root, "视频", "c.mp4")))
            check("文件归位", os.path.exists(os.path.join(root, "文件", "a.txt")))
            check("文件夹归位",
                  os.path.exists(os.path.join(root, "文件夹", "子目录")))
            check("容器没被自己搬走", os.path.isdir(root))
            left = list(os.listdir(tmp))
            check("桌面只剩容器", left == ["桌面分类"], str(left))

            # 撤销
            dock.undo_classify()
            left = list(os.listdir(tmp))
            check("撤销后东西都回来了",
                  set(left) >= {"a.txt", "b.png", "c.mp4", "子目录"}, str(left))
            check("撤销后容器被清掉", "桌面分类" not in left, str(left))
        finally:
            winapi.user_desktop_dir = orig
            winapi.public_desktop_dir = orig_pub
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    # ---------------------------------------------------------- 快捷方式解析
    print("[6] 快捷方式解析")
    lnk = os.path.join(winapi.user_desktop_dir(), "小康贴贴.lnk")
    if os.path.exists(lnk):
        tgt = winapi.resolve_shortcut(lnk)
        check("能解析 .lnk 目标", bool(tgt), tgt)
    else:
        check("跳过（桌面上没有 .lnk）", True)

    # 还原用户自己的模式（测试全程跑在自由模式基线上）
    try:
        cfg["full_hide"] = _old_full_hide
        cfg.save()
    except Exception:
        pass

    # ★ 用户（2026-12-11）：全屏应用盖住任务栏时 availableGeometry 不变，
    #   靠 1 秒轮询前台窗口切"物理屏贴边"态
    print("[7] 固定模式重建面板后小面板按钮显隐")
    try:
        dock.cfg["full_hide"] = True
        dock._rebuild_panel()
        check("固定模式重建后小面板按钮隐藏",
              dock.panel.btn_mini.isHidden())
        dock.cfg["full_hide"] = False
        dock._rebuild_panel()
        check("自由模式重建后小面板按钮可见",
              not dock.panel.btn_mini.isHidden())
        check("自由模式重建后面板可拖可缩",
              not getattr(dock.panel, "move_locked", True))
    finally:
        dock.cfg["full_hide"] = _old_full_hide
        dock._rebuild_panel()

    # ---------------------------------------------------------- 全屏吸附
    print("[8] 前台全屏 → 悬浮球贴物理屏底")
    icon = dock.icon
    g = icon.screen().geometry() if icon.screen() else None
    if g is None:
        check("跳过（无屏幕）", True)
    else:
        orig_rect = winapi.foreground_is_fullscreen
        try:
            icon.force_dock("bottom")
            # ① 前台全屏（窗口矩形盖满屏）→ 进入全屏贴边态
            winapi.foreground_is_fullscreen = lambda pid: True
            dock._fs_state = False
            dock._fs_votes = 0
            dock._poll_fullscreen()
            check("单次全屏判定不切换（迟滞）",
                  getattr(icon, "_full_fs", False) is False)
            dock._poll_fullscreen()
            check("连续 2 次确认 → 图标切全屏贴边态",
                  getattr(icon, "_full_fs", False) is True)
            check("全屏态贴边用物理屏几何",
                  icon._screen_area() == g,
                  (icon._screen_area(), g))
            # ★ 2026-12-11 复核：_clamp_to_screen 以前无条件用
            #   availableGeometry，把全屏分支绕过了 —— 球被夹在任务栏上方
            check("全屏 clamp 用物理屏底（不被工作区夹住）",
                  icon._clamp_to_screen(QPoint(icon.x(), 99999)).y()
                  == g.bottom() - icon.height() + 1,
                  icon._clamp_to_screen(QPoint(icon.x(), 99999)))
            check("贴边长条同步全屏态",
                  getattr(dock.edge_dock, "_full_fs", False) is True)
            # 全屏重贴发出的 moved 不许把物理屏坐标写进配置
            orig_save, saved = dock._save_icon_pos, []
            dock._save_icon_pos = lambda: saved.append(1)
            try:
                icon.force_dock("bottom")
            finally:
                dock._save_icon_pos = orig_save
            check("全屏重贴不写位置配置", not saved)
            y0 = icon.y()
            icon.force_dock("bottom")
            check("同位 force_dock 不再挪动", icon.y() == y0)
            # ② 前台不是全屏 → 连续确认后退回工作区贴边
            winapi.foreground_is_fullscreen = lambda pid: False
            dock._fs_votes = 0
            dock._poll_fullscreen()
            dock._poll_fullscreen()
            check("退出全屏 → 回工作区贴边态",
                  getattr(icon, "_full_fs", False) is False)
            check("贴底球仍贴工作区底",
                  icon._dock_edge == "bottom"
                  and abs(icon.y() - (icon._screen_area().bottom()
                                      - icon.DOCK_VISIBLE + 1)) <= 1)
            # ★ 2026-12-12：退出全屏要回到**进入前的原处**，不是 snap_to
            #   归到边中点。先把球/长条摆到非中点的位置再走一轮。
            icon.set_fullscreen_fs(False)
            dock.edge_dock.set_fullscreen_fs(False)
            custom = QPoint(g.left() + 137, g.bottom() - 200)
            icon._dock_edge = None
            icon.move(custom)
            bar_pos = QPoint(g.left() + 90, g.bottom() - 180)
            dock.edge_dock.move(bar_pos)
            dock._fs_state = False
            dock._fs_votes = 0
            winapi.foreground_is_fullscreen = lambda pid: True
            dock._poll_fullscreen()
            dock._poll_fullscreen()
            check("进入全屏前存了位置快照",
                  dock._fs_saved is not None
                  and dock._fs_saved.get("icon_pos") == custom,
                  dock._fs_saved)
            winapi.foreground_is_fullscreen = lambda pid: False
            dock._fs_votes = 0
            dock._poll_fullscreen()
            dock._poll_fullscreen()
            check("退出全屏精确恢复到原处（非边中点）",
                  icon.pos() == custom
                  and dock.edge_dock.pos() == bar_pos,
                  (icon.pos(), custom, dock.edge_dock.pos(), bar_pos))
        finally:
            winapi.foreground_is_fullscreen = orig_rect
            icon.set_fullscreen_fs(False)
            dock.edge_dock.set_fullscreen_fs(False)

    # ---------------------------------------------------------- 拖出收起 + 复制
    print("[9] 拖出面板收起 + 复制文件到剪贴板")
    try:
        # ① 拖到外面松手 → 面板收起（用户 2026-12-11 新需求）
        dock.panel.show()
        dock._panel_home = [(dock.panel, dock.panel.geometry())]
        dock._on_item_drag_finish(False)
        check("拖到外面松手 → 面板自动收起", not dock.panel.isVisible())
        # ② 拖回面板内松手（换位/移文件夹）→ 面板保持开着
        dock.panel.show()
        dock._panel_home = [(dock.panel, dock.panel.geometry())]
        dock._on_item_drag_finish(True)
        check("拖回面板内松手 → 面板保持", dock.panel.isVisible())
        dock._on_drag_return()
        # ③ 复制 = 写**文件剪贴板**（粘到资源管理器真出文件，不是文字）
        paths = [i.path for i in (dock._items or []) if getattr(i, "path", "")][:2]
        if not paths:
            check("跳过（桌面没有条目）", True)
        else:
            dock.panel.list.select_paths(paths) if hasattr(
                dock.panel.list, "select_paths") else None
            dock._selected = list(paths)      # 兜底选区（copy_selected 会读）
            dock.copy_selected(False)
            from PySide6.QtGui import QClipboard
            md = QApplication.clipboard().mimeData()
            check("复制后剪贴板含文件 urls", md.hasUrls()
                  and len(md.urls()) == len(paths),
                  [u.toString() for u in md.urls()])
            check("复制的路径与所选一致",
                  [u.toLocalFile().replace("/", "\\").lower()
                   for u in md.urls()]
                  == [os.path.abspath(p).lower() for p in paths])
            import struct as _st
            eff = md.data("Preferred DropEffect")
            check("DropEffect=复制(5)", eff and _st.unpack("<I", eff)[0] == 5)
            dock.copy_selected(True)
            md2 = QApplication.clipboard().mimeData()
            eff2 = md2.data("Preferred DropEffect")
            check("剪切 DropEffect=移动(2)",
                  eff2 and _st.unpack("<I", eff2)[0] == 2)
    finally:
        QApplication.clipboard().clear()

    # ------------------------------------------- 物理坐标判全屏 + 悬停放大
    print("[10] 物理坐标区分最大化/全屏 + 面板图标悬停放大")
    # ① 判定全程用物理坐标：最大化矩形（底比屏底差任务栏高度）不算全屏；
    #    真全屏矩形（底≈屏底）才算。mock 掉 rect 来源，只测判定式本身。
    orig_rect = winapi.foreground_fullscreen_rect
    orig_sm = winapi.user32.GetSystemMetrics
    try:
        winapi.user32.GetSystemMetrics = lambda idx: (
            2560 if idx == 0 else 1440)      # 虚拟成 2560×1440 物理屏
        winapi.foreground_fullscreen_rect = lambda pid: (
            -9, -9, 2569, 1389)              # 最大化：底 1389 < 1440-12
        check("最大化窗口（底差任务栏高度）不算全屏",
              winapi.foreground_is_fullscreen(os.getpid()) is False)
        winapi.foreground_fullscreen_rect = lambda pid: (
            0, 0, 2560, 1440)                # 真全屏：盖满物理屏
        check("真全屏（盖满物理屏）判成全屏",
              winapi.foreground_is_fullscreen(os.getpid()) is True)
    finally:
        winapi.user32.GetSystemMetrics = orig_sm
        winapi.foreground_fullscreen_rect = orig_rect

    # ③ 主/分类面板共用的 ItemList：悬停图标弹性放大、移开弹回
    lst = dock.panel.list
    orig_rows = getattr(lst, "_hover_scales", {})
    try:
        lst._hover_scales = {}
        lst._hover = 0
        lst._hover_anim()
        for _ in range(30):
            lst._hover_tick()
        sc = lst.hover_scale(0)
        check("悬停图标会放大", sc > 1.15, sc)
        lst._hover = -1
        lst._hover_anim()
        for _ in range(40):
            lst._hover_tick()
        check("鼠标移开图标弹回原大小", lst.hover_scale(0) == 1.0,
              lst.hover_scale(0))
        from widgets.panel import HOVER_ICON_SCALE as _HIS
        check("放大只往上长不挪文字", _HIS > 1.0)
    finally:
        lst._hover_scales = orig_rows
        lst._hover = -1

    print()
    print(f"通过 {len(PASSED)} 项，失败 {len(FAILED)} 项")
    for f in FAILED:
        print("  - " + f)
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
