# 小康管控中心 · 嵌入桥 SDK 1.2.1

一个 DLL（683KB，全静态）让**任何语言**的软件接上管控中心：发现、唤起、取登录态、连后端全在里面。
不装运行时、不起常驻进程、单次调用 0.1ms 级。

```
bin/hub_bridge64.dll     64 位 · 8 个导出 · 只依赖系统 WINHTTP/ADVAPI32（1.2.1：发现兜底/失效 runtime 自愈/hub_focus）
include/hub_bridge.h     C/C++ 声明
hub_bridge.def           MSVC 导出表
examples/                C++ / C# / Python / Delphi / 易语言 / Electron
tools/verify_bridge.py   接入自检（跑到 VERIFY_ALL_PASS 即接好）
VERSION                  版本与编译信息
```

**哪些要进软件安装包？只有 `bin/hub_bridge64.dll` 一个。** 其余都是开发期资料：

| 文件 | 用途 | 随软件分发？ |
|---|---|---|
| `bin/hub_bridge64.dll` | 唯一的运行时依赖 | ✅ **必须**（放 `native/`） |
| `include/hub_bridge.h`、`hub_bridge.def` | C/C++ 头文件与 MSVC 导出表 | ❌ 只在重编 DLL 时用 |
| `examples/*` | 各语言调用示例（Electron 的可直接拷） | ❌ 抄代码用 |
| `tools/verify_bridge.py` | 接入验收自检 | ❌ 开发/验收用 |
| `README.md`、`VERSION` | 文档与版本信息 | ❌ |

---

## -1. 接入前的后台准备（不做这些，代码接上也是空壳）

在后台管理（license-server 管理端）逐项配置，**顺序即依赖**：

| # | 后台动作 | 不做的后果 |
|---|---|---|
| 1 | 「软件管理」登记新软件：softwareCode（全局唯一，如 `desktopdock`）、名称、图标 | catalog 没有它的条目 → 目录/权益/皮肤全空，`guest/hello` 的 softwareCode 也无意义 |
| 2 | 配收费开关 chargeEnabled + 软件条目（价格、试用天数 trial_days） | 六态判定无从谈起：收费/限免/试用/买断全部缺省 |
| 3 | 配推荐位（recommend）+ 下载奖励绒点数 recPoints | 下载奖励发 0 绒点、推荐卡片不显示 |
| 4 | 「版本发布」登记 first release：版本号 + COS 安装包 zip（同 `XiaoKangHub-exe-版本.zip` 规则） | `/api/v1/app/version` 查不到 → 没有升级链路 |
| 5 | （可选）交流群 / 公告 settings | 对应页面空 |

> 软件码（softwareCode）是贯穿后台、catalog、guest、日志的唯一主键 —— **定了就别改**。

## 0. 三步接入

```plaintext
1. 解压本包到新项目（推荐 docs/hub-bridge/），DLL 另拷一份到软件包 native/
2. 让 AI 读本文件（或直接说："按 README 把本软件接上管控中心；**接之前先问我要不要接皮肤权益**"）——
   AI 若不问就做了皮肤权益档，按第 2 节红线返工
3. 跑 python tools/verify_bridge.py --no-open，看到 VERIFY_ALL_PASS 再交付
```

---

## 1. 接入分两档：**基础档（默认） / 皮肤权益档（先问再做）**

> 2026-12-15 用户定稿：新软件接入**默认只做基础档**。是否接皮肤权益，
> **必须先问用户"本软件是否需要接入后端皮肤权益？"**，得到肯定答复后才允许做皮肤权益档
> （参考范本 = 文件管家 filekeeper 的现状，见本节末尾）。

### 基础档（默认，所有软件都做）
| 要做 | 怎么做 |
|---|---|
| 一个「管控中心」按钮 | `hub_open(app, "main")` —— 用户点了就跳到管控中心首页。**就这一个按钮** |
| （可选）登录态 gate | `hub_auth(buf, 65536)` 看 `logged` / `entitlements` 字段，决定某功能要不要先去管控中心开通 |

**基础档禁止出现**：收费/权益字样（买断、充值、邀请奖励、解锁）、「解锁」「充值」按钮、
权益徽标、皮肤列表 —— 这些**全部只在管控中心里**，软件侧一律不出现。

### 皮肤权益档（可选，先问再做）
参考文件管家（filekeeper）的现状范本：
| 要做 | 怎么做 |
|---|---|
| 皮肤/权益列表 | `hub_backend("GET", "/api/v1/catalog", NULL, buf, 65536)`（token 由 DLL 自动带） |
| 六态徽标+按钮 | 免费标签 / 价格 / 试用中·剩N天 / 已试用 / 已拥有（规格与管控中心一致，见下表） |
| 到期自动切默认 | 试用/买断过期 → 本地到点优先判定，切回默认皮肤 |
| 游客报到 | `guest_hello(software_code)`（第 8 节） |

六态规格（与管控中心统一，不得自创）：
```
免费           → [免费]                          （无按钮）
未登录         → [免费/价格]                      （无按钮）
未试用未购买   → [价格]        [开始试用·N天] [购买]
试用中未购买   → [试用中·剩N天]  [试用中·剩N天(灰)] [购买]
试用过期未购买 → [价格]        [已试用(灰)] [购买]
已拥有         → [已拥有]                        （无按钮）
```

## 2. 红线（违者一律返工）

1. **软件里不得出现"买断 / 充值 / 邀请奖励 / 解锁"等收费字样和按钮** —— 交易只在管控中心；
   新软件默认只有一个「管控中心」按钮；
2. **接皮肤权益档之前必须先问用户**"本软件是否需要接入后端皮肤权益？"——没问就做了 = 返工；
3. **不要写 `state.json`**（唯一例外：`invite_codes_cache` 回写，见 `examples/electron/auth-reference.js`）；
4. **软件码只写一处**（如 `filekeeper`），全局一个常量；
5. 不要自己解析 `hub.json`、不要自己拼 HTTP —— 用 DLL。

## 3. 落位

```
<你的软件目录>/
  native/hub_bridge64.dll      ← 从 bin/ 拷来，**必须进安装包**
  hub/hub.js                   ← 仅 Electron 需要（examples/electron/hub.js）
```
- Electron/Node：`npm i ffi-rs @yuuang/ffi-rs-win32-x64-msvc`（Node 不能直接 LoadLibrary）；
- C/C++：`LoadLibraryW` + `GetProcAddress`，或链接 `.lib`；
- C#：`[DllImport("hub_bridge64.dll")]`；
- Python：`ctypes.CDLL(path)`；
- Delphi / 易语言：外部声明（见 `examples/`）。

## 4. 接口（UTF-8，cdecl，返回 0 成功）

```c
int hub_open   (const char* app, const char* action, char* out, int cap);   // 唤起 + 切页
int hub_state  (const char* app, char* out, int cap);                       // {"logged":..,"capsule":..}
int hub_health (char* out, int cap);                                        // 探活（不拉起）
int hub_auth   (char* out, int cap);                                        // 读 state.json
int hub_backend(const char* method, const char* path, const char* body, char* out, int cap); // 直连后端
int hub_call   (const char* method, const char* path, const char* body, char* out, int cap); // 管控中心新端点
int hub_shutdown(char* out, int cap);
const char* hub_version(void);
```

`cap` 给 **8192**（`hub_auth`/`hub_backend` 建议 65536）；`out` 是 UTF-8 JSON。

| 返回 | 含义 | 处理 |
|---|---|---|
| 0 | 成功 | 解析 JSON |
| -1 | 参数错 | 检查 app/action |
| -2 | 缓冲不够 | 换更大缓冲 |
| -3 | 管控中心未安装 / 拉不起 | 提示装管控中心 |
| -4 | 请求失败（超时/拒绝） | `hub_health` 探活后重试一次 |
| -5 | 没登录（`state.json` 无 token） | 引导去管控中心登录 |
| -6 | `state.json` 不存在 | 用户从没登录过，按"未登录"渲染 |

`action` 取值：`main` 主界面 · `login` 登录 · `unlock` 买断页 · `recharge` 充值 · `recommend` 邀请 · `skin` 皮肤 · `announce` 公告 · `group` 交流群 · `feedback` 反馈 · `user` 账号。

## 5. 自检

```bash
python tools/verify_bridge.py --no-open --app <软件码>
```
```plaintext
PASS DLL 可加载  hub_bridge/1.2.0
PASS hub_health  rc=0 {"ok": true}
PASS hub_state   rc=0 logged=False capsule=未登录
PASS hub_auth    rc=0 phone=… token_len=64
PASS hub_call(/health)  rc=0
VERIFY_ALL_PASS
```
再去软件里点一次「解锁」，确认能弹出管控中心即完成。

## 6. 常见坑

| 现象 | 原因 |
|---|---|
| 源码能跑、装完就崩 | 安装包里漏了 `native/hub_bridge64.dll` |
| `-3` | 管控中心没装，或 DLL 位数不对（32 位宿主加载 64 位 DLL） |
| `-4` 且刚装过 | 残留的 `hub.json` 指向已退出的进程 —— 重启管控中心 |
| 权益/皮肤判定不对 | 传的 `app` 与管控中心登记的软件码不一致 |
| Electron 加载报错 | 没装 `ffi-rs` 两个包，或 DLL 放错目录 |
| 杀软误报 | 未签名 DLL，正式分发前做代码签名 |

## 7. 维护者：重新编译

源码在 `D:\myselfCode\xk-center\clients\dll`（`hub_bridge.cpp` + `.h` + `.def` + 两个构建脚本）：

```bat
build_mingw.bat    :: MinGW-w64 → hub_bridge64.dll（有 i686 工具链时另出 32 位）
build_msvc.bat     :: VS 开发者命令提示符 → hub_bridge64.dll
```
编译要点：`-std=c++17 -O2 -shared -static`，链接 `winhttp` `advapi32`。
**必须 `-static`**，否则会依赖 `libwinpthread-1.dll`，宿主一加载就报"找不到模块或它的依赖"。
导出只增不减；新端点优先用 `hub_call`，不必重编。


## 8. 游客报到（guest_devices，2026-12-13 新增）

后台「游客设备」统计的来源：一行 = 设备 × 软件。**走嵌入桥接入的软件此前一个都没报到**
（只有内置 SDK 的文件管家在报）——接入方需在**软件启动时**调一次游客报到，逻辑与内置 SDK
完全一致（服务端同一设备 60 秒节流，多调无害）：

```
POST {license-server}/api/v1/guest/hello
{"deviceId": "<设备ID>", "softwareCode": "<你的软件码>"}
→ {"ok":true,"deviceId":"...","registered":0}
```

- `deviceId`：生成一次、永久复用（推荐存本地文件）；服务端会按 IP 返回权威 deviceId，
  收到后**回写覆盖本地**（重装系统可找回身份，与内置 SDK 同口径）；
- Python 接入方（1.2.0 起改为 ctypes 样板 + installer.py，py 单文件桥退役）：
      import installer
      installer.installer.ensure_installed(caller_dir=..., payload_dir=...)   # 未装则装/修复
      from ctypes_client import Bridge
      c = Bridge(); c.ensure_running()
      c.open("desktopdock", "main"); st = c.get_state("desktopdock")
      c.guest_hello("desktopdock")   # 游客报到（走管控中心 /guest-hello 转发）
- C++/C# 接入方两条路任选：
  · **`hub_backend("POST", "/api/v1/guest/hello", body, buf, cap)`** —— DLL 自带的直连后端
    通用出口（不用管控中心在线），deviceId 本地生成/持久化 + 服务端权威值回写；
  · `hub_call("POST", "/guest-hello", body, buf, cap)` —— 经管控中心转发（deviceId 由管控
    中心归一，同机多软件更统一），要求管控中心在运行。

---

## 9. Electron 模板（2026-12-21 起，文件管家现状即范本）

`examples/electron/` 里是**可直接拷进 Electron 软件**的通用模板：

| 文件 | 作用 | 随软件分发？ |
|---|---|---|
| `hub.js` | DLL 桥封装：open / openFast / getState / health / focus / hubAuth / backend / pollEvent + 发现兜底（hub.json → 注册表 → 常见位置 → 兄弟目录）+ 失效 runtime 自愈 | ✅ 拷进 `hub/` |
| `auth-reference.js`（= 各软件 `hub/auth.js`） | 读 state.json 登录态/昵称/余额；只回写 invite_codes_cache | ✅ |
| `entry-url.js` | 默认下载地址解析：env → 后台「版本发布」记录 → 离线兜底直链 | ✅ |
| `hub-entry.html` + `hub-entry-preload.js` | 「管控中心未安装」入口卡 UI（管控中心风格）：**安装位置可自选**（默认沿用原落位逻辑，带「浏览…」选目录）/ 暂停·继续·百分比 / × 收缩 / 完成态。**卡片上不显示下载地址**（按用户要求，下载走后台「版本发布」记录里的地址） | ✅ |
| `hub-entry-main.js` | **主进程通用模块**（2026-12-21 新增）：入口窗创建、**安装位置可自选**（`opts.pickDir` 回调 + `hub-entry:default-dir`/`hub-entry:pick-dir` 两个 IPC）、暂停/继续/百分比（HTTP Range 断点续传）、解压→登记 hub.json + **同步注册表**（双通道发现一致）→拉起→自动打开、× 收缩吸附宿主窗口右边缘（跟随宿主移动/缩放/最小化/关闭）、点小条展开。`download({dir})` **不传 url 时自动用默认下载地址** | ✅ |
| `event-worker.js` | `/events` 长轮询 worker（权益变化推送） | ✅ |

主进程接法：

```js
const hubClient = require('./hub/hub');            // DLL 桥
const { registerHubEntry } = require('./hub/hub-entry-main');
const hubEntry = registerHubEntry({
  app, ipcMain, BrowserWindow,
  resolveHubPortableUrl: require('./hub/entry-url').resolveHubPortableUrl,
  extractZip,            // 解压 zip 的 Promise 函数（用系统 tar.exe 即可）
  hubInstallDir,         // 返回 <软件目录上一级>\XiaoKangHub（安装位置的默认值）
  hubClient, SOFTWARE_CODE: 'yourcode',
  // 让用户在入口卡里自选安装位置（软件侧提供；模板不直接依赖 Electron 的目录框）
  pickDir: async (cur) => {
    const r = await dialog.showOpenDialog({ properties: ['openDirectory', 'createDirectory'], defaultPath: cur });
    return r.canceled ? '' : (r.filePaths[0] || '');
  },
});
// 检测到管控中心未安装 / 唤起失败时：
hubEntry.open(BrowserWindow.getFocusedWindow());
```

### 9.1 Electron 打包检查清单（照抄模板就不会踩坑）

1. **原生 DLL 必须在 asar 外**：把 `native/hub_bridge64.dll` 拷到 `resources/native/hub_bridge64.dll`
   （Windows **不能**从 `app.asar` 里 LoadLibrary 原生 DLL）。放在 asar 内 → 打包版所有桥调用静默失败，
   表现为「点管控中心转 30 秒后弹下载卡，管控中心其实已经打开」——2026-12-21 实测踩过两次。
2. `hub.js` 的 DLL 候选顺序已按此修正（打包模式跳过 asar 内路径，优先 `resources/native`）。
3. 组件/资源用 `packAsar` 打进 asar；原生 `.node` / `.dll` 一律放 `resources/` 或 `app.asar.unpacked/`。
4. 装完自检：`python tools/verify_bridge.py --no-open --app <软件码>` → `VERIFY_ALL_PASS`。

### 9.2 用户自定义下载地址 / 安装位置后能被识别吗？（2026-12-21 实测）

能。**安装位置**用户可在入口卡里自选（留空 = 默认沿用原落位逻辑
`<软件目录上一级>\XiaoKangHub`），最终目录写进 `%LOCALAPPDATA%\XiaoKang\XiaoKangHub\hub.json`
的 `install_dir`，并**同步写注册表** `HKCU\Software\XiaoKang\Hub`（管控中心侧 ensure_installed 是
「注册表优先、hub.json 其次」，不一起写的话注册表里的旧位置会把用户自选的新位置盖掉）；
下次唤起时
DLL/JS 都按 `hub.json → 注册表 → 常见位置 → 兄弟目录` 顺序发现它。
实测（隔离环境 + 真实安装包）：自定义地址下载→解压→自动打开 6.4s；再次唤起（运行中）30ms；
停掉管控中心后再次唤起 496ms 从自定义安装位置冷启动拉起 —— 三段都识别成功。
