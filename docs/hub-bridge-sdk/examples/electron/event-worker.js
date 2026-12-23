'use strict';
/* hub/event-worker.js —— /events 长轮询放 worker 线程（ffi 的 load 是同步阻塞调用，
 * 放主进程会把整个 App 卡住：2026-12-13 实测"进程活着但窗口起不来"就是它）。
 *
 * 父进程传 { dll, code }；收到 changed=true 就 postMessage 上去。
 * 节奏：正常一拍 ≈ 6 秒（服务端 hold 住）+ 毫秒级处理；
 *       失败（管控中心没装/没起）→ 指数退避 3s→6s→…→30s 封顶，
 *       绝不全速空转（否则一个核 100%，还反复触发 DLL 拉起尝试）。
 * 全部走 127.0.0.1 本机，不产生任何云库调用。
 */
const { parentPort, workerData } = require('worker_threads');
const { open, load, DataType } = require('ffi-rs');

const LIB = 'xiaokang_hub_bridge';
const BUF = 8192;
const WAIT_S = 6;            // 服务端 hold 秒数（必须 < DLL 的 8s HTTP 超时）
const BACKOFF_MIN = 3000;    // 失败起步退避
const BACKOFF_MAX = 30000;   // 退避封顶

function once() {
  const buf = Buffer.alloc(BUF);
  load({
    library: LIB, funcName: 'hub_call', retType: DataType.I32,
    paramsType: [DataType.String, DataType.String, DataType.String, DataType.U8Array, DataType.I32],
    paramsValue: ['GET', '/events?code=' + encodeURIComponent(workerData.code) + '&wait=' + WAIT_S, '', buf, BUF],
  });
  const text = buf.toString('utf8').replace(/\u0000[\s\S]*$/, '').trim();
  try { return JSON.parse(text) || {}; } catch { return {}; }
}

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function main() {
  open({ library: LIB, path: workerData.dll });
  let backoff = 0;
  while (true) {
    let kind = '';
    try {
      const ev = once();
      if (ev && ev.changed) { kind = ev.kind || 'entitlement'; backoff = 0; }
      else backoff = 0;                             // 通了但没变化：恢复正常节奏（服务端 hold 6s）
    } catch {
      backoff = backoff ? Math.min(BACKOFF_MAX, backoff * 2) : BACKOFF_MIN;
    }
    if (kind) parentPort.postMessage({ kind });
    if (backoff) await sleep(backoff);
  }
}

main().catch(() => { /* 线程异常退出由主进程 on('error') 兜底 */ });
