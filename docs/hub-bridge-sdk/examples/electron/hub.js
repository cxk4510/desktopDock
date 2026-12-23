'use strict';
/* hub/hub.js —— 文件管家的**嵌入桥**（C ABI 动态库版，2026-12-12 用户定稿）
 *
 * 为什么换：桥本质是「发现 + HTTP + token」，之前用 JS 实现（hub-client.js）。
 * 现在统一成**一个 672KB 的 DLL**（native/hub_bridge64.dll），通过 ffi-rs 在**主进程内**
 * 直接调用：不 spawn 额外进程、不解析 hub.json、不自己拼 HTTP，单次 0.1ms 级。
 * 同一份 DLL 也能给 C++/C#/Delphi/易语言 用（见 xk-center/clients/dll）。
 *
 * 对外 API（与旧 JS 桥保持一致，main.js 不用改调用方式）：
 *   setSoftwareCode(code) / SOFTWARE_CODE
 *   open(action, code) / openFast(action, code) / getState(code) / pollEvent(code, wait)
 *   ensureRunning() / health() / shutdown()
 *
 * 说明：登录缓存读取、license-server 直连（catalog / 邀请码缓存）不属于桥，
 * 在 hub/auth.js；交易（买断/充值/邀请/余额）只在管控中心，软件侧没有。
 */
const path = require('path');
const fs = require('fs');
const { execSync, spawn } = require('child_process');

const LIB = 'xiaokang_hub_bridge';
const BUF_SIZE = 8192;
let SOFTWARE_CODE = 'filekeeper';
let _ffi = null;          // { open, load, DataType }
let _opened = false;
let _dllPath = '';

function ffi() {
  if (_ffi) return _ffi;
  // ffi-rs 是预编译 N-API 模块（含 win32-x64 预编译包），Electron 主进程可直接 require
  // eslint-disable-next-line global-require
  _ffi = require('ffi-rs');
  return _ffi;
}

/* DLL 查找顺序（⚠ 2026-12-21 修复：打包版打开管控中心卡 ~30s 后报"未找到/下载"）：
 *   打包后 __dirname 在 app.asar 里，`__dirname/../native/hub_bridge64.dll` 走 asar 虚拟文件系统
 *   fs.existsSync() 返回 true，但 **Windows LoadLibrary 不能从 asar 里加载原生 DLL** →
 *   ffi.open 抛错 → 所有 DLL 调用（health/open/state）全挂 → 主进程走 discoverAndSpawn 兜底、
 *   干等 25s 后弹下载卡。开发模式（源码 node / electron .）__dirname 是真实目录，自测永远正常，
 *   只有打包才复发。
 *   现在的顺序：env →【未打包】源码 native/ →【打包】resources/native（make-portable 会拷出来）
 *   → exe 同级 native（老安装布局）→ app.asar.unpacked/native → 开发兜底绝对路径。
 *   任何落在 *.asar\ 里的候选一律跳过（dllPath 里再兜一道）。 */
function candidates(opts) {
  const o = opts || {};
  let isPkg = false, exeDir = '', resources = '';
  if (o.packaged !== undefined) {
    isPkg = !!o.packaged;
    resources = o.resourcesPath || '';
    exeDir = o.exeDir || '';
  } else {
    try {
      // eslint-disable-next-line global-require
      const { app } = require('electron');
      if (app && app.isPackaged) {
        isPkg = true;
        resources = process.resourcesPath || '';
        exeDir = path.dirname(app.getPath('exe'));
      }
    } catch { /* 非 Electron 环境（自测）忽略 */ }
  }
  const out = [];
  const env = (process.env.XIAOKANG_HUB_DLL || '').trim();
  if (env) out.push(env);
  const here = o.dirname || __dirname;
  const srcDll = path.join(here, '..', 'native', 'hub_bridge64.dll');
  if (!isPkg && !/\.asar[\\/]/i.test(srcDll)) out.push(srcDll);
  if (isPkg) {
    if (resources) out.push(path.join(resources, 'native', 'hub_bridge64.dll'));
    if (exeDir) out.push(path.join(exeDir, 'native', 'hub_bridge64.dll'));
    if (resources) out.push(path.join(resources, 'app.asar.unpacked', 'native', 'hub_bridge64.dll'));
  }
  out.push(path.join('D:', 'myselfCode', 'xk-center', 'clients', 'dll', 'hub_bridge64.dll'));   // 开发兜底
  return out;
}

function dllPath() {
  if (_dllPath) return _dllPath;
  for (const p of candidates()) {
    try {
      if (!p || /\.asar[\\/]/i.test(p)) continue;      // asar 里的原生 DLL 不能 LoadLibrary
      if (fs.existsSync(p)) { _dllPath = p; return p; }
    } catch { /* 忽略 */ }
  }
  throw new Error('找不到 hub_bridge64.dll（native/ 下应随包分发）');
}

function ensureOpen() {
  if (_opened) return;
  const f = ffi();
  f.open({ library: LIB, path: dllPath() });
  _opened = true;
}

/* 统一调用：DLL 的导出都是 int(..., char* out, int cap)，UTF-8 JSON 写进 out */
function invoke(funcName, paramsType, paramsValue) {
  ensureOpen();
  const f = ffi();
  const buf = Buffer.alloc(BUF_SIZE);
  const fn = (n) => (n === 'hub_open' ? 'hub_open' : n);
  const rc = f.load({
    library: LIB,
    funcName: fn(funcName),
    retType: f.DataType.I32,
    paramsType,
    paramsValue,
  });
  const text = buf.toString('utf8').replace(/\u0000[\s\S]*$/, '').trim();
  let payload = null;
  try { payload = text ? JSON.parse(text) : null; } catch { payload = { ok: rc === 0, raw: text }; }
  if (rc !== 0) {
    const err = new Error((payload && (payload.err || payload.message)) || ('bridge_rc_' + rc));
    err.rc = rc;
    err.err = (payload && payload.err) || 'bridge_error';
    err.payload = payload;
    throw err;
  }
  return payload || { ok: true };
}

function callStr2(funcName, a, b) {
  const f = ffi();
  const buf = Buffer.alloc(BUF_SIZE);
  ensureOpen();
  const rc = f.load({
    library: LIB,
    funcName,
    retType: f.DataType.I32,
    paramsType: [f.DataType.String, f.DataType.String, f.DataType.U8Array, f.DataType.I32],
    paramsValue: [String(a || ''), String(b || ''), buf, BUF_SIZE],
  });
  const text = buf.toString('utf8').replace(/\u0000[\s\S]*$/, '').trim();
  let payload = null;
  try { payload = text ? JSON.parse(text) : null; } catch { payload = { ok: rc === 0, raw: text }; }
  if (rc !== 0) {
    const err = new Error((payload && (payload.err || payload.message)) || ('bridge_rc_' + rc));
    err.rc = rc;
    err.err = (payload && payload.err) || 'bridge_error';
    err.payload = payload;
    throw err;
  }
  return payload || { ok: true };
}

function callStr1(funcName, a) {
  const f = ffi();
  const buf = Buffer.alloc(BUF_SIZE);
  ensureOpen();
  const rc = f.load({
    library: LIB,
    funcName,
    retType: f.DataType.I32,
    paramsType: [f.DataType.String, f.DataType.U8Array, f.DataType.I32],
    paramsValue: [String(a || ''), buf, BUF_SIZE],
  });
  const text = buf.toString('utf8').replace(/\u0000[\s\S]*$/, '').trim();
  let payload = null;
  try { payload = text ? JSON.parse(text) : null; } catch { payload = { ok: rc === 0, raw: text }; }
  if (rc !== 0) {
    const err = new Error((payload && (payload.err || payload.message)) || ('bridge_rc_' + rc));
    err.rc = rc;
    err.err = (payload && payload.err) || 'bridge_error';
    err.payload = payload;
    throw err;
  }
  return payload || { ok: true };
}

function callNoArg() {
  const f = ffi();
  const buf = Buffer.alloc(BUF_SIZE);
  ensureOpen();
  const rc = f.load({
    library: LIB,
    funcName: 'hub_health',
    retType: f.DataType.I32,
    paramsType: [f.DataType.U8Array, f.DataType.I32],
    paramsValue: [buf, BUF_SIZE],
  });
  const text = buf.toString('utf8').replace(/\u0000[\s\S]*$/, '').trim();
  let payload = null;
  try { payload = text ? JSON.parse(text) : null; } catch { payload = { ok: rc === 0 }; }
  return { ok: rc === 0, rc, payload };
}

/* ---------------- 对外 API ---------------- */

function setSoftwareCode(code) { SOFTWARE_CODE = String(code || SOFTWARE_CODE); }

function health() { return callNoArg(); }

/* ---------- 全面发现安装位置（2026-12-17 用户要求：不能只固定查一个位置） ----------
 * DLL 的发现顺序是：runtime 端口 → 注册表 InstallDir → 软件同目录兄弟 XiaoKangHub。
 * 用户自己换地方装（如 D://APP//XiaoKangHub）就不在上面任何一处 → 弹"未安装请下载"。
 * 这里在 JS 层补全：多位置搜索 → 命中就拉起 exe（hub 起来后会刷新 hub.json 的
 * runtime 段，DLL 后续调用自然连上，不需要改 DLL）。15 秒内不重复扫描。 */
let _discoveredRoot = '';

function _hubJsonCandidates() {
  const lad = process.env.LOCALAPPDATA || '';
  return [lad + '\\XiaoKang\\Hub\\hub.json', lad + '\\XiaoKang\\XiaoKangHub\\hub.json',
          lad + '\\XiaoKangCenter\\hub.json'].filter((p) => p.length > 20);
}

function _exeOk(root) {
  try { return root && fs.existsSync(path.join(root, 'bin', 'XiaoKangHub.exe')); } catch { return false; }
}

function findHubInstallRoot() {
  if (_discoveredRoot && _exeOk(_discoveredRoot)) return _discoveredRoot;
  // ① hub.json 的 install_dir（登记过的真实安装位置，含用户自选目录）
  for (const hp of _hubJsonCandidates()) {
    try {
      if (!fs.existsSync(hp)) continue;
      const j = JSON.parse(fs.readFileSync(hp, 'utf8'));
      const dir = String(j.install_dir || '').trim();
      if (_exeOk(dir)) return dir;
    } catch { /* 忽略坏 json */ }
  }
  // ② 注册表卸载项（Inno 安装器写的 InstallLocation）
  const regKeys = ['HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\XiaoKangHub_is1',
                   'HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\XiaoKangHub'];
  for (const rk of regKeys) {
    try {
      const out = execSync('reg query "' + rk + '" /v InstallLocation', { timeout: 1500, windowsHide: true }).toString();
      const m = out.match(/InstallLocation\s+REG_SZ\s+(.+)/);
      if (m && _exeOk(m[1].trim())) return m[1].trim();
    } catch { /* 键不存在/超时：忽略 */ }
  }
  // ③ 常见默认位置：LOCALAPPDATA\Programs + 各固定盘的 APP\XiaoKangHub、XiaoKangHub
  const lad = process.env.LOCALAPPDATA || '';
  const roots = [lad ? path.join(lad, 'Programs', 'XiaoKangHub') : ''];
  try {
    for (let i = 65; i <= 90; ++i) {
      const drive = String.fromCharCode(i) + ':';
      try { if (fs.existsSync(drive + '\\')) { roots.push(drive + '\\APP\\XiaoKangHub', drive + '\\XiaoKangHub'); } } catch { /* 忽略 */ }
    }
  } catch { /* 忽略 */ }
  for (const r of roots) { try { if (_exeOk(r)) return r; } catch { /* 忽略 */ } }
  // ④ 软件同目录的兄弟 XiaoKangHub（DLL 原有逻辑的 JS 版）
  try {
    const host = path.dirname(process.execPath);
    const sib = path.join(path.dirname(host), 'XiaoKangHub');
    if (_exeOk(sib)) return sib;
  } catch { /* 忽略 */ }
  return '';
}

function spawnHubFromRoot(root, code) {
  try {
    const exe = path.join(root, 'bin', 'XiaoKangHub.exe');
    spawn(exe, ['--app=' + (code || SOFTWARE_CODE)], { detached: true, stdio: 'ignore', windowsHide: true }).unref();
    return true;
  } catch { return false; }
}

/** DLL 报 hub_not_installed 时兜底：全面找 → 找到就拉起 → 等它刷新 runtime */
let _discoverInFlight = null;

/** 全面发现 + 拉起（并发调用共享同一个等待；health 探测最多等 25 秒，
 *  覆盖管控中心冷启动写 runtime 的真实耗时——8 秒不够，实测踩到） */
async function discoverAndSpawn(code) {
  if (_discoverInFlight) return _discoverInFlight;     // 并发共享：多路调用等同一个结果
  _discoverInFlight = (async () => {
    try {
      try { if (health().ok) return _discoveredRoot || 'runtime'; } catch { /* 没在跑：继续发现 */ }
      const root = findHubInstallRoot();
      // 2026-12-17：**没找到安装位置 → 立即返回空串**（调用方快速弹卡，不空转 85 秒）；
      // 找到了（哪怕 hub 还没起来）→ 拉起并等 25 秒（调用方耐心冷启动重试）。
      if (!root) return '';
      _discoveredRoot = root;
      if (!spawnHubFromRoot(root, code)) return root;
      for (let waited = 0; waited < 25000; waited += 400) {
        await new Promise((r) => setTimeout(r, 400));
        try { if (health().ok) return root; } catch { /* 继续等 */ }
      }
      return root;
    } finally {
      _discoverInFlight = null;
    }
  })();
  return _discoverInFlight;
}

/** 探活；没在跑不会拉起（拉起由 open / getState 内部完成） */
function ensureRunning() {
  const h = callNoArg();
  if (h.ok) return { ok: true };
  const err = new Error('hub_not_running');
  err.err = 'hub_not_running';
  throw err;
}

/** 唤起管控中心并切页。action: main/login/skin/unlock/recharge/recommend/announce/... */
async function open(action = 'main', code = SOFTWARE_CODE) {
  try {
    return callStr2('hub_open', code, action);
  } catch (e) {
    if (e.err === 'hub_not_installed' && (await discoverAndSpawn(code))) {
      return callStr2('hub_open', code, action);   // 拉起成功：runtime 已刷新，重试
    }
    throw e;
  }
}

/** 把管控中心窗口带到前台（唤起成功后调用；DLL 1.2.1 的 hub_focus） */
function focus(title) {
  return callStr1('hub_focus', title || '');
}

/** 兼容旧签名（旧桥用它做 4 秒快速唤起；DLL 内部自己等 15 秒就绪） */
async function openFast(action = 'main', code = SOFTWARE_CODE, timeoutMs = 4000) {
  // 2026-12-17：第三参 timeoutMs 以前**根本没被使用**（main.js 传 4000 是无效的）——
  // DLL hub_open 冷启动会阻塞最长 15 秒。这里加真实超时：到点抛 timeout 错误
  // （DLL 内部的 spawn 不会中断，仍在后台跑），调用方走全面发现兜底。
  const call = callStr2('hub_open', code, action);
  let timer = null;
  const timeout = new Promise((_, rej) => {
    timer = setTimeout(() => {
      const e = new Error('openFast timeout');
      e.err = 'hub_not_installed';      // 语义：没连上在跑的 hub → 触发发现兜底
      rej(e);
    }, Math.max(500, Number(timeoutMs) || 4000));
  });
  try {
    return await Promise.race([call, timeout]);
  } finally {
    if (timer) clearTimeout(timer);
  }
}

async function getState(code = SOFTWARE_CODE) {
  return callStr1('hub_state', code);
}

/** 长轮询事件（走通用 hub_call，未来端点也不用重编 DLL） */
async function pollEvent(code = SOFTWARE_CODE, waitS = 0) {
  const f = ffi();
  const buf = Buffer.alloc(BUF_SIZE);
  ensureOpen();
  const rc = f.load({
    library: LIB,
    funcName: 'hub_call',
    retType: f.DataType.I32,
    paramsType: [f.DataType.String, f.DataType.String, f.DataType.String, f.DataType.U8Array, f.DataType.I32],
    paramsValue: ['GET', `/events?code=${encodeURIComponent(code)}&wait=${Number(waitS) || 0}`, '', buf, BUF_SIZE],
  });
  const text = buf.toString('utf8').replace(/\u0000[\s\S]*$/, '').trim();
  if (rc !== 0) { const e = new Error('events_failed'); e.rc = rc; throw e; }
  try { return JSON.parse(text); } catch { return { ok: true, raw: text }; }
}

async function shutdown() {
  try { return callStr1('hub_shutdown', ''); } catch { return { ok: false }; }
}


/* ---------------- v1.1：把「读登录缓存」「连后端」也收进来 ---------------- */

/** 读登录态/余额/已购：DLL 直接读 state.json，返回原始 JSON（同步；-6 = 该文件还不存在） */
function hubAuth() {
  const f = ffi();
  const buf = Buffer.alloc(65536);
  ensureOpen();
  const rc = f.load({
    library: LIB, funcName: 'hub_auth', retType: f.DataType.I32,
    paramsType: [f.DataType.U8Array, f.DataType.I32], paramsValue: [buf, 65536],
  });
  const text = buf.toString('utf8').replace(/\u0000[\s\S]*$/, '').trim();
  let payload = null;
  try { payload = text ? JSON.parse(text) : null; } catch { payload = { raw: text }; }
  if (rc !== 0) {
    const e = new Error((payload && payload.err) || ('auth_rc_' + rc));
    e.rc = rc; e.err = (payload && payload.err) || 'auth_error'; throw e;
  }
  return payload || {};
}

/** 直连 license-server：DLL 用 WinHTTP + 系统 TLS，token 自动带上（-5 = 没登录） */
async function backend(method, pathname, body) {
  const f = ffi();
  const buf = Buffer.alloc(65536);
  ensureOpen();
  const rc = f.load({
    library: LIB, funcName: 'hub_backend', retType: f.DataType.I32,
    paramsType: [f.DataType.String, f.DataType.String, f.DataType.String,
                 f.DataType.U8Array, f.DataType.I32],
    paramsValue: [String(method || 'GET'), String(pathname || '/'),
                  body ? JSON.stringify(body) : '', buf, 65536],
  });
  const text = buf.toString('utf8').replace(/\u0000[\s\S]*$/, '').trim();
  let payload = null;
  try { payload = text ? JSON.parse(text) : null; } catch { payload = { raw: text }; }
  if (rc !== 0) {
    const e = new Error((payload && payload.err) || ('backend_rc_' + rc));
    e.rc = rc; e.err = (payload && payload.err) || 'backend_error'; throw e;
  }
  return payload || {};
}

module.exports = {
  get SOFTWARE_CODE() { return SOFTWARE_CODE; },
  setSoftwareCode,
  open,
  discoverAndSpawn,
  focus,
  openFast,
  getState,
  pollEvent,
  ensureRunning,
  health,
  shutdown,
  hubAuth,          // v1.1：读 state.json（同步）
  hubAuthSync: hubAuth,
  backend,          // v1.1：直连后端（https 由 DLL 处理）
  dllPath,          // 便于自测/排查：实际加载了哪个 DLL
  _dllCandidates: candidates,   // 自测用（验证打包候选不指向 asar 内部）
};
