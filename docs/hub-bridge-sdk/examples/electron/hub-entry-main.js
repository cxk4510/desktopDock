/* hub/hub-entry-main.js —— 管控中心「未安装/下载」入口窗：Electron 主进程通用模块（2026-12-21 抽出）
 *
 * 归属：嵌入桥/嵌入文件模板（hub/ 随软件分发的通用代码）。任何 Electron 软件接管控中心照下面接：
 *   const { registerHubEntry } = require('./hub/hub-entry-main');
 *   const hubEntry = registerHubEntry({
 *     app, ipcMain, BrowserWindow,
 *     resolveHubPortableUrl,   // ./entry-url.js：默认下载地址（env/后台发布记录/兜底）
 *     extractZip,              // 解压 zip 到目录的 Promise 函数（主进程已有）
 *     hubInstallDir,           // 返回安装根（<软件目录上一级>\XiaoKangHub）
 *     hubClient,               // ./hub.js：DLL 桥封装
 *     SOFTWARE_CODE,           // 本软件码（如 filekeeper）
 *   });
 *   hubEntry.open(BrowserWindow.getFocusedWindow());   // 检测到未安装/唤起失败时调用
 *
 * 功能（通用，不含任何软件业务文案）：
 *   · 默认下载地址自动填进卡片输入框（可改任意 http/https 地址）；只接受合法 URL；
 *   · 下载进度条 + 百分比 + 已下/总 MB；暂停/继续（HTTP Range 断点续传，服务端不支持自动重下）；
 *   · 下载完解压 → 写 hub.json install_dir → 拉起 → 自动打开；失败/完成时返回卡片显示结果；
 *   · × 收缩成小竖条：**吸附在宿主（文件管家）窗口右边缘**，跟随宿主移动/缩放/最小化/关闭；
 *     点击小条展开还原；收缩期间下载继续、小条显示百分比。没宿主窗口时兜底贴当前屏幕右边缘。
 */
'use strict';
const fs = require('fs');
const path = require('path');

function registerHubEntry(opts) {
  const { app, ipcMain, BrowserWindow, resolveHubPortableUrl, extractZip, hubInstallDir, hubClient, SOFTWARE_CODE } = opts;
  /* 选安装位置的回调由**软件侧**提供（要调 Electron 的目录选择框，模板不直接依赖它） */
  const pickDir = typeof opts.pickDir === 'function' ? opts.pickDir : null;
  // 同一主进程里重复 require 本模块会二次注册同名 IPC → Electron 直接抛错。
  // 这里复用第一次注册的控制器（不抛错、不崩软件），重复 require 直接拿回去用。
  if (ipcMain.__xkHubEntryCtl) return ipcMain.__xkHubEntryCtl;
  /* 高度：只留「安装位置」一行（下载地址按用户要求不显示了） */
  const ENTRY_SIZE = { width: 430, height: 258 };
  const DOCK_SIZE = { width: 40, height: 160 };

  let win = null;
  let expandedBounds = null;        // 展开态 bounds（收缩前记住，展开还原）
  let collapsed = false;
  let owner = null;                 // 宿主窗口（文件管家主窗口）：收缩时吸附它的右边缘
  let trackers = [];                // 宿主窗口事件监听（收缩时挂、展开/销毁时摘）
  let downloadJob = null;           // 当前下载任务（支持暂停/继续/取消）

  function _ownerAlive() {
    try { return !!(owner && typeof owner.isDestroyed === 'function' && !owner.isDestroyed()); } catch { return false; }
  }
  function _setBoundsForce(w, bounds) {
    try {
      let wasResizable = true;
      try { wasResizable = w.isResizable(); w.setResizable(true); } catch { /* 忽略 */ }
      w.setBounds(bounds);
      try { w.setResizable(wasResizable); } catch { /* 忽略 */ }
    } catch { /* 忽略 */ }
  }
  function _workAreaFor(bounds) {
    try {
      // screen 模块必须 app ready 后才能访问 → 调用时再取
      const { screen } = require('electron');
      const d = bounds ? screen.getDisplayMatching(bounds) : screen.getPrimaryDisplay();
      if (d && d.workArea) return d.workArea;
    } catch { /* 忽略 */ }
    return { x: 0, y: 0, width: 1280, height: 800 };
  }
  /* 收缩态位置：吸附到宿主窗口右边缘（竖直居中）。
   *   优先贴在窗口右侧外缘（左缘压住窗口边 2px，不挡内容）；屏幕右边没空间（如最大化）就贴到内侧； */
  function _dockBounds() {
    const w = DOCK_SIZE.width, h = DOCK_SIZE.height;
    if (_ownerAlive()) {
      const ob = owner.getBounds();
      const area = _workAreaFor(ob);
      let x = ob.x + ob.width - 2;
      if (x + w > area.x + area.width - 1) x = ob.x + ob.width - w;
      if (x < area.x) x = area.x;
      let y = ob.y + Math.round((ob.height - h) / 2);
      y = Math.max(area.y, Math.min(area.y + area.height - h, y));
      return { x, y, width: w, height: h };
    }
    const area = _workAreaFor(null);
    return {
      x: area.x + area.width - w - 2,
      y: area.y + Math.max(0, Math.round((area.height - h) / 2)),
      width: w, height: h,
    };
  }
  function _untrackOwner() {
    if (_ownerAlive()) {
      for (const [ev, fn] of trackers) { try { owner.removeListener(ev, fn); } catch { /* 忽略 */ } }
    }
    trackers = [];
  }
  function _trackOwner() {
    _untrackOwner();
    if (!_ownerAlive()) return;
    const follow = () => {
      if (collapsed && win && !win.isDestroyed()) _setBoundsForce(win, _dockBounds());
    };
    const hideDock = () => { try { if (win && !win.isDestroyed()) win.hide(); } catch { /* 忽略 */ } };
    const showDock = () => {
      try { if (win && !win.isDestroyed() && collapsed) { win.showInactive(); follow(); } } catch { /* 忽略 */ }
    };
    const closeAll = () => { try { if (win && !win.isDestroyed()) win.close(); } catch { /* 忽略 */ } };
    const pairs = [
      ['move', follow], ['resize', follow], ['maximize', follow], ['unmaximize', follow],
      ['restore', showDock], ['minimize', hideDock], ['hide', hideDock], ['show', showDock], ['closed', closeAll],
    ];
    for (const [ev, fn] of pairs) { try { owner.on(ev, fn); trackers.push([ev, fn]); } catch { /* 忽略 */ } }
  }

  function collapse() {
    if (!win || win.isDestroyed() || collapsed) return;
    try {
      expandedBounds = win.getBounds();
      collapsed = true;
      _setBoundsForce(win, _dockBounds());
      try { win.setAlwaysOnTop(true, 'floating'); } catch { /* 忽略 */ }
      _trackOwner();
      try { win.webContents.send('hub-entry:collapsed', true); } catch { /* 忽略 */ }
    } catch { /* 忽略 */ }
  }
  function expand() {
    if (!win || win.isDestroyed() || !collapsed) return;
    try {
      collapsed = false;
      _untrackOwner();
      try { win.setAlwaysOnTop(false); } catch { /* 忽略 */ }
      let b = expandedBounds;
      if (!b || b.width < 300) {
        const base = _ownerAlive() ? owner.getBounds() : _workAreaFor(null);
        b = {
          x: base.x + Math.round((base.width - ENTRY_SIZE.width) / 2),
          y: base.y + Math.round((base.height - ENTRY_SIZE.height) / 2),
        };
      }
      _setBoundsForce(win, { x: b.x, y: b.y, width: ENTRY_SIZE.width, height: ENTRY_SIZE.height });
      try { win.webContents.send('hub-entry:collapsed', false); } catch { /* 忽略 */ }
      try { if (!win.isVisible()) win.show(); } catch { /* 忽略 */ }
      try { win.focus(); } catch { /* 忽略 */ }
    } catch { /* 忽略 */ }
  }

  function open(parent) {
    const p = (parent && typeof parent.isDestroyed === 'function' && !parent.isDestroyed()) ? parent : null;
    if (win && !win.isDestroyed()) {
      // 窗口已存在：只在它还没有宿主时才认新的宿主（避免从另一个窗口点进来把吸附目标换掉）
      if (!owner && p) owner = p;
      try { if (collapsed) expand(); win.show(); win.focus(); } catch { /* 忽略 */ }
      return win;
    }
    owner = p;
    collapsed = false;
    expandedBounds = null;
    win = new BrowserWindow({
      width: ENTRY_SIZE.width, height: ENTRY_SIZE.height, parent: owner || undefined, modal: false,
      frame: false, resizable: false, maximizable: false, fullscreenable: false, show: false,
      backgroundColor: '#ffffff',
      webPreferences: {
        preload: path.join(__dirname, 'hub-entry-preload.js'),
        contextIsolation: true, nodeIntegration: false,
      },
    });
    win.loadFile(path.join(__dirname, 'hub-entry.html'));
    win.once('ready-to-show', () => { try { win.show(); } catch { /* 忽略 */ } });
    win.on('closed', () => {
      _untrackOwner();
      win = null; collapsed = false; expandedBounds = null; owner = null;
    });
    return win;
  }

  /* ---------------- 可暂停/继续的下载（HTTP Range 断点续传） ---------------- */
  function createControlledDownload(url, dest, onProgress) {
    let received = 0, total = 0, paused = false, aborted = false, finished = false;
    let req = null, res = null;
    let resolveP, rejectP;
    const promise = new Promise((resolve, reject) => { resolveP = resolve; rejectP = reject; });
    try { fs.mkdirSync(path.dirname(dest), { recursive: true }); } catch { /* 忽略 */ }
    const send = (extra) => {
      try {
        const pct = total > 0 ? Math.min(100, Math.round(received / total * 1000) / 10) : 0;
        onProgress(Object.assign({ phase: 'download', pct, received, total, paused }, extra || {}));
      } catch { /* 忽略 */ }
    };
    const cleanup = () => {
      try { if (res) res.destroy(); } catch { /* 忽略 */ }
      try { if (req) req.destroy(); } catch { /* 忽略 */ }
      res = null; req = null;
    };
    const finishErr = (err) => { if (finished) return; finished = true; cleanup(); rejectP(err); };
    const finishOk = () => { if (finished) return; finished = true; cleanup(); resolveP(received); };
    function start() {
      if (finished || aborted) return;
      const begin = (u) => {
        try {
          const lib = String(u).startsWith('https:') ? require('https') : require('http');
          const headers = {};
          if (received > 0) headers.Range = 'bytes=' + received + '-';
          req = lib.get(u, { headers, timeout: 30000 }, (r) => {
            res = r;
            if (paused || aborted) { try { r.destroy(); } catch { /* 忽略 */ } return; }
            if (r.statusCode >= 300 && r.statusCode < 400 && r.headers.location) {
              r.resume(); cleanup();
              const next = new URL(r.headers.location, u).toString();
              begin(next);
              return;
            }
            if (r.statusCode === 416) { r.resume(); finishErr(new Error('http_416')); return; }
            if (r.statusCode !== 200 && r.statusCode !== 206) { r.resume(); finishErr(new Error('http_' + r.statusCode)); return; }
            if (r.statusCode === 200) {
              received = 0;                     // 服务端不支持断点 → 从头下
              try { fs.writeFileSync(dest, Buffer.alloc(0)); } catch { /* 忽略 */ }
              total = Number(r.headers['content-length'] || 0);
            } else {
              const m = String(r.headers['content-range'] || '').match(/\/(\d+)\s*$/);
              if (m) total = Number(m[1]);
              else if (r.headers['content-length']) total = received + Number(r.headers['content-length']);
            }
            send();
            r.on('data', (chunk) => {
              if (paused || aborted || finished) return;
              received += chunk.length;
              try { fs.appendFileSync(dest, chunk); } catch (e) { finishErr(e); return; }
              send();
            });
            r.on('end', () => {
              if (paused || aborted || finished) return;
              if (total > 0 && received < total) { finishErr(new Error('incomplete')); return; }
              try { onProgress({ phase: 'download', pct: 100, received, total, paused: false }); } catch { /* 忽略 */ }
              finishOk();
            });
            r.on('error', (e) => { if (paused || aborted || finished) return; finishErr(e); });
          });
          req.on('timeout', () => { if (!paused && !aborted && !finished) finishErr(new Error('timeout')); });
          req.on('error', (e) => { if (paused || aborted || finished) return; finishErr(e); });
        } catch (e) { finishErr(e); }
      };
      begin(url);
    }
    start();
    return {
      promise,
      pause() { if (finished || paused || aborted) return; paused = true; cleanup(); send(); },
      resume() { if (finished || aborted || !paused) return; paused = false; send(); start(); },
      abort() {
        if (finished || aborted) return;
        aborted = true; cleanup();
        const e = new Error('已取消'); e.aborted = true;
        rejectP(e);
      },
    };
  }

  /* ---------------- 注册表通道（与管控中心 xkhub/registry.py 同一个键） ---------------- */
  /* 键名可用环境变量 XIAOKANG_HUB_REGISTRY_KEY 覆盖 —— 与 Python 侧一致，测试时用它隔离，
     免得往真机的 HKCU\Software\XiaoKang\Hub 里写测试值。 */
  function hubRegistryKey() {
    return String(process.env.XIAOKANG_HUB_REGISTRY_KEY || 'Software\\XiaoKang\\Hub');
  }

  async function writeHubRegistry(installDir, version, dataDir) {
    try {
      const { execFile } = require('child_process');
      const regExe = path.join(process.env.SystemRoot || 'C:\\Windows', 'System32', 'reg.exe');
      if (!fs.existsSync(regExe)) return false;
      const key = hubRegistryKey();
      const sets = [
        ['InstallDir', 'REG_SZ', installDir],
        ['DataDir', 'REG_SZ', dataDir],
        ['Version', 'REG_SZ', version],
        ['ProtocolVersion', 'REG_DWORD', '1'],
      ];
      // 并行写：4 个值串行最坏要 20s，不能让用户干等
      await Promise.all(sets.map(([name, type, value]) => {
        if (!value) return Promise.resolve();
        return new Promise((resolve) => {
          try {
            execFile(regExe, ['add', key, '/v', name, '/t', type, '/d', String(value), '/f'],
              { windowsHide: true, timeout: 3000 }, () => resolve());
          } catch (e) { resolve(); }
        });
      }));
      return true;
    } catch (e) {
      return false;
    }
  }

  /* ---------------- IPC ---------------- */
  ipcMain.on('hub-entry:collapse', () => collapse());
  ipcMain.on('hub-entry:expand', () => expand());

  ipcMain.handle('hub-entry:default-url', async () => {
    try {
      return { ok: true, url: await resolveHubPortableUrl() };
    } catch (e) {
      const raw = String((e && e.message) || e);
      return { ok: false, url: '', error: raw === 'hub_release_missing' ? '还没发布管控中心安装包' : '获取默认下载地址失败' };
    }
  });

  /* ---- 安装位置（2026-12-21 用户定稿：可自选，默认沿用原落位逻辑） ---- */
  ipcMain.handle('hub-entry:default-dir', () => {
    try {
      return { ok: true, dir: hubInstallDir() };
    } catch (e) {
      return { ok: false, dir: '', error: '获取默认安装位置失败' };
    }
  });

  ipcMain.handle('hub-entry:pick-dir', async (_e, cur) => {
    try {
      if (!pickDir) return { ok: false, dir: '', error: '当前软件不支持选择安装位置' };
      const dir = await pickDir(String(cur || ''));
      return { ok: !!dir, dir: dir || '' };
    } catch (e) {
      return { ok: false, dir: '', error: '选目录失败：' + String((e && e.message) || e) };
    }
  });

  ipcMain.handle('hub-entry:pause', () => {    if (downloadJob && downloadJob.pause) { downloadJob.pause(); return { ok: true, paused: true }; }
    return { ok: false };
  });
  ipcMain.handle('hub-entry:resume', () => {
    if (downloadJob && downloadJob.resume) { downloadJob.resume(); return { ok: true, paused: false }; }
    return { ok: false };
  });

  ipcMain.handle('hub-entry:download', async (_e, o) => {
    let job = null;
    const sendProgress = (p) => {
      try { win && !win.isDestroyed() && win.webContents.send('hub-entry:progress', p); } catch { /* 忽略 */ }
    };
    try {
      let url = String((o && o.url) || '').trim();
      if (!url) url = await resolveHubPortableUrl();
      if (!/^https?:\/\//i.test(url)) {
        return { ok: false, error: '下载地址格式不正确（需 http:// 或 https:// 开头）' };
      }
      /* 安装位置：用户自选（留空 = 默认 = 原来的落位逻辑：软件目录上一级\XiaoKangHub） */
      let dir = String((o && o.dir) || '').trim();
      /* 从资源管理器地址栏复制来的路径常带一对引号，先剥掉 */
      dir = dir.replace(/^"(.*)"$/, '$1').trim();
      if (!dir) dir = hubInstallDir();
      /* ⚠ 必须**先**判绝对路径再 resolve：path.resolve 会把相对路径按 cwd 补成绝对路径，
         之后再判 isAbsolute 就永远为真 → 校验形同虚设（用户输个 "hub" 会装到奇怪的目录）。 */
      if (!/^[a-zA-Z]:[\\/]/.test(dir) && !/^\\\\/.test(dir)) {
        return { ok: false, error: '安装位置必须是绝对路径（例如 D:\\APP\\XiaoKangHub）' };
      }
      try {
        dir = path.resolve(dir);       // 去掉尾部反斜杠等，统一成规范路径
      } catch { /* 忽略 */ }
      if (!path.isAbsolute(dir)) {
        return { ok: false, error: '安装位置必须是绝对路径（例如 D:\\APP\\XiaoKangHub）' };
      }
      /* 先探能不能写：别等 40MB 下完才发现装不进去 */
      try {
        fs.mkdirSync(dir, { recursive: true });
        const probe = path.join(dir, '.xkhub-write-test');
        fs.writeFileSync(probe, '1');
        fs.unlinkSync(probe);
      } catch (e) {
        return { ok: false, error: '安装位置写不进去：' + dir + '（换个目录试试）' };
      }
      const zip = path.join(app.getPath('temp'), 'XiaoKangHub-portable.zip');
      try { if (fs.existsSync(zip)) fs.unlinkSync(zip); } catch { /* 忽略 */ }
      job = createControlledDownload(url, zip, sendProgress);
      downloadJob = job;
      try {
        await job.promise;
      } catch (e) {
        if (downloadJob === job) downloadJob = null;
        if (e && e.aborted) return { ok: false, error: '已取消' };
        try { expand(); } catch { /* 忽略 */ }
        const raw = String((e && e.message) || e);
        const friendly = /ECONNREFUSED|ENOTFOUND|EAI_AGAIN|ETIMEDOUT|timeout|socket hang/i.test(raw)
          ? '连不上下载服务，请检查下载地址或网络后重试' : raw;
        return { ok: false, error: friendly };
      }
      if (downloadJob === job) downloadJob = null;
      sendProgress({ phase: 'extract' });
      // zip 根 = 安装内容（exe 版: XiaoKangHub.exe/_internal）→ 解压到 <软件上级>\XiaoKangHub\bin
      await extractZip(zip, path.join(dir, 'bin'));
      try { fs.unlink(zip, () => {}); } catch { /* 忽略 */ }
      // 登记安装信息到 hub.json —— 发现链路第一步就读它；解压后以本目录为准刷新
      // ⚠ hubVer / hubDataDir 声明在 try 块**外面**（下面注册表同步还要用）
      let hubVer = '';
      let hubDataDir = path.join(process.env.LOCALAPPDATA || app.getPath('home'), 'XiaoKang', 'XiaoKangHub', 'data');
      try {
        const hp = path.join(process.env.LOCALAPPDATA || app.getPath('home'), 'XiaoKang', 'XiaoKangHub', 'hub.json');
        let meta = {};
        try { meta = JSON.parse(fs.readFileSync(hp, 'utf8')) || {}; } catch { /* 首次安装：还没有 */ }
        let ver = '';
        try { ver = String((JSON.parse(fs.readFileSync(path.join(dir, 'bin', 'version.json'), 'utf8')) || {}).version || ''); } catch { /* 忽略 */ }
        meta.install_dir = dir;
        if (!meta.data_dir) meta.data_dir = hubDataDir;
        if (ver) meta.version = ver;
        meta.protocolVersion = 1;
        hubVer = ver || '';
        hubDataDir = meta.data_dir || hubDataDir;
        fs.mkdirSync(path.dirname(hp), { recursive: true });
        const tmpHp = hp + '.tmp';
        fs.writeFileSync(tmpHp, JSON.stringify(meta, null, 2), 'utf8');
        fs.renameSync(tmpHp, hp);
      } catch { /* 忽略 */ }
      /* 双通道发现要**一起**更新：管控中心侧 ensure_installed 是「注册表优先、hub.json 其次」
         （xkhub/installer.py）。只写 hub.json 的话，若这台机器注册表里还留着旧位置，
         用户自选的新位置就会被旧值盖掉 → 装了跟没装一样。这里把注册表一并写成同一个目录。
         ⚠ 不 await（fire-and-forget）：注册表只是兜底通道，不能让用户多等几秒；
           函数内部已全包 try/catch，不会产生 unhandledRejection。 */
      try {
        writeHubRegistry(dir, hubVer, hubDataDir);
      } catch { /* 忽略：写不进去不影响主流程（Electron 侧 hub.json 是第一优先级） */ }
      // 解压完主动拉起一次（首启写 hub.json 端口/token，DLL 发现链路才能找到它）
      const exe = path.join(dir, 'bin', 'XiaoKangHub.exe');
      if (fs.existsSync(exe)) {
        try {
          const { spawn } = require('child_process');
          spawn(exe, ['--app=' + SOFTWARE_CODE], { detached: true, stdio: 'ignore', windowsHide: true }).unref();
          await new Promise((r) => setTimeout(r, 2500));
        } catch { /* 拉起失败 → 交给后面的 open 兜底 */ }
      }
      sendProgress({ phase: 'opening' });
      try {
        const r = await hubClient.open('main');
        if (r && r.ok !== false) {
          try { setTimeout(() => { try { win && !win.isDestroyed() && win.close(); } catch { /* 忽略 */ } }, 350); } catch { /* 忽略 */ }
          return { ok: true, opened: true, dir };
        }
      } catch { /* 打开失败 → 展开卡片给 UI 兜底提示 */ }
      try { expand(); } catch { /* 忽略 */ }
      return { ok: true, opened: false, dir };
    } catch (e) {
      if (job && downloadJob === job) downloadJob = null;
      try { expand(); } catch { /* 忽略 */ }
      const raw = String((e && e.message) || e);
      const friendly = /ECONNREFUSED|ENOTFOUND|EAI_AGAIN|timeout|network/i.test(raw)
        ? '连不上下载服务，请检查下载地址或网络后重试'
        : (raw === 'hub_release_missing' ? '还没发布管控中心安装包（请联系管理员）' : raw);
      return { ok: false, error: friendly };
    }
  });

  ipcMain.on('hub-entry:cancel', () => {
    try { if (downloadJob && downloadJob.abort) downloadJob.abort(); } catch { /* 忽略 */ }
    downloadJob = null;
    try { win && !win.isDestroyed() && win.close(); } catch { /* 忽略 */ }
  });

  const ctl = {
    open, collapse, expand,
    isCollapsed: () => collapsed,
    getWindow: () => win,
  };
  ipcMain.__xkHubEntryCtl = ctl;
  return ctl;
}

module.exports = { registerHubEntry };
