'use strict';
/* hub/entry-url.js —— 管控中心安装包的下载地址解析（**不做版本比较**）
 *
 * 2026-12-13 用户定稿：软件侧只做「检测→没装就提示下载→装了唤起」，版本更新放在管控中心。
 * 这里只负责回答"该从哪下"：
 *   1. env XIAOKANG_HUB_PORTABLE_URL —— 测试用（本地 http 服务）；
 *   2. 后台「版本发布」里 softwareCode=xkhub 的最新记录（公开接口，发布即生效）；
 *   3. env XIAOKANG_HUB_STATIC_URL —— 离线兜底直链。
 * 之前 main.js 里写死 http://127.0.0.1:8077/...（开发机本地打包服务），正式环境必然 ECONNREFUSED。
 */
const HUB_RELEASE_API = (process.env.XIAOKANG_HUB_RELEASE_API || '').trim()
  || 'https://1498060077-gwz846b726.ap-shanghai.tencentscf.com/api/v1/app/version?softwareCode=xkhub';

/* 拉一个 https/http JSON（跟随重定向，8 秒超时）——只用于"有没有发布管控中心包" */
function fetchJsonOnce(url, timeoutMs = 8000) {
  return new Promise((resolve, reject) => {
    let done = false;
    const finish = (fn, v) => { if (done) return; done = true; fn(v); };
    try {
      const lib = String(url).startsWith('https:') ? require('https') : require('http');
      const req = lib.get(url, (r) => {
        if (r.statusCode >= 300 && r.statusCode < 400 && r.headers.location) {
          r.resume(); try { req.destroy(); } catch { /* 忽略 */ }
          return fetchJsonOnce(new URL(r.headers.location, url).toString(), timeoutMs).then(
            (x) => finish(resolve, x), (e) => finish(reject, e));
        }
        if (r.statusCode !== 200) { r.resume(); return finish(reject, new Error('http_' + r.statusCode)); }
        let buf = '';
        r.setEncoding('utf8');
        r.on('data', (c) => { buf += c; if (buf.length > 512 * 1024) { try { req.destroy(); } catch { /* 忽略 */ } finish(reject, new Error('json_too_large')); } });
        r.on('end', () => { try { finish(resolve, JSON.parse(buf)); } catch { finish(reject, new Error('json_bad')); } });
        r.on('error', (e) => finish(reject, e));
      });
      req.on('error', (e) => finish(reject, e));
      req.setTimeout(timeoutMs, () => { try { req.destroy(); } catch { /* 忽略 */ } finish(reject, new Error('timeout')); });
    } catch (e) { finish(reject, e); }
  });
}

/** 解析本机该下载哪个管控中心包：环境变量 > 后台发布记录 > 离线直链（都不做版本比较） */
async function resolveHubPortableUrl() {
  const env = String(process.env.XIAOKANG_HUB_PORTABLE_URL || '').trim();
  if (env) return env;
  try {
    const r = await fetchJsonOnce(HUB_RELEASE_API);
    const d = (r && r.data) || null;
    const url = String((d && (d.downloadUrl || d.packageUrl)) || '').trim();
    if (url) return url;
  } catch (e) { /* 断网/接口异常 → 走离线兜底 */ }
  const fallback = String(process.env.XIAOKANG_HUB_STATIC_URL || '').trim();
  if (fallback) return fallback;
  throw new Error('hub_release_missing');   // 后台还没发布 xkhub 版本，或断网
}
module.exports = { fetchJsonOnce, resolveHubPortableUrl, HUB_RELEASE_API };
