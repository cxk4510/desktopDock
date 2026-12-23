/* 管控中心嵌入式入口 UI 的 IPC 桥（2026-12-09；2026-12-21 加可编辑下载地址/暂停继续/收缩到右侧边栏）
 * 归属：hub/ 嵌入文件（随软件分发）。软件侧只负责"打开它"，
 * 与管控中心相关的交互（下载/暂停/继续/进度/收缩展开/完成）全部由嵌入文件承担。 */
const { contextBridge, ipcRenderer } = require('electron');

contextBridge.exposeInMainWorld('hubEntry', {
  download: (opts) => ipcRenderer.invoke('hub-entry:download', opts || {}),
  pause: () => ipcRenderer.invoke('hub-entry:pause'),
  resume: () => ipcRenderer.invoke('hub-entry:resume'),
  cancel: () => ipcRenderer.send('hub-entry:cancel'),
  collapse: () => ipcRenderer.send('hub-entry:collapse'),
  expand: () => ipcRenderer.send('hub-entry:expand'),
  getDefaultUrl: () => ipcRenderer.invoke('hub-entry:default-url'),
  // 安装位置（2026-12-21 用户定稿：安装地址可自选，默认沿用原落位逻辑）
  getDefaultDir: () => ipcRenderer.invoke('hub-entry:default-dir'),
  pickDir: (cur) => ipcRenderer.invoke('hub-entry:pick-dir', cur || ''),
  onProgress: (cb) => {
    ipcRenderer.on('hub-entry:progress', (_e, p) => { try { cb(p); } catch { /* 忽略 */ } });
  },
  onCollapsed: (cb) => {
    ipcRenderer.on('hub-entry:collapsed', (_e, flag) => { try { cb(!!flag); } catch { /* 忽略 */ } });
  },
});
