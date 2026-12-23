'use strict';
/* hub/auth.js —— 只剩「字段映射 + 邀请码回写」，**不再是桥**
 *
 * 2026-12-12 用户定稿：桥的全部职责（发现/唤起/读 state.json/连后端）都进了
 * native/hub_bridge64.dll（v1.1，经 ffi-rs 主进程内调用）；本文件只做两件 DLL 不该管的事：
 *   1. 把 DLL 返回的 state.json 字段**映射成渲染层用的结构**（logged/token/balance/inviteCodes…）；
 *   2. `ensureInviteCodes()` 补完自己那一行后**回写 state.json 的 invite_codes_cache**
 *      （这是"两边读同一份缓存"的约定，属业务胶水；原子写，只碰这一个字段）。
 *
 * 交易（买断/充值/邀请/余额）不在软件侧，也不在这里。
 */
const fs = require('fs');
const os = require('os');
const path = require('path');

const hub = require('./hub');

const DEFAULT_BASE = 'https://1498060077-gwz846b726.ap-shanghai.tencentscf.com';

function stateFile() {
  const override = (process.env.XIAOKANG_HUB_STATE || '').trim();
  if (override) return override;
  return path.join(process.env.LOCALAPPDATA || os.homedir(), 'XiaoKangCenter', 'state.json');
}

/* 读登录态：**走 DLL**（hub_auth），软件侧只做字段改名 */
function readAuth() {
  let d = null;
  try { d = hub.hubAuth(); } catch (e) { d = null; }     // -6 = 还没登录过，按未登录处理
  if (!d || typeof d !== 'object') {
    return { logged: false, token: '', nickname: '', phone: '', balance: 0,
             entitlements: null, inviteCodes: null };
  }
  const token = String(d.token || '').trim();
  const cache = (d.invite_codes_cache && typeof d.invite_codes_cache === 'object') ? d.invite_codes_cache : {};
  return {
    logged: !!token,
    token,
    nickname: String(d.nickname || ''),
    phone: String(d.phone || ''),
    balance: Number(d.rongdian_balance || 0),
    invite_code: String(d.invite_code || ''),
    entitlements: d.entitlements || null,
    inviteCodes: Array.isArray(cache.codes) ? cache.codes.map((x) => String(x)) : null,
    inviteCodesAt: String(cache.at || ''),
  };
}

/* 回写 invite_codes_cache（只动这一个字段，tmp+rename 原子写） */
function updateInviteCodes(codes) {
  try {
    const list = Array.isArray(codes) ? codes.map((x) => String(x)).filter(Boolean) : [];
    if (!list.length) return false;
    const file = stateFile();
    let d = {};
    try { d = JSON.parse(fs.readFileSync(file, 'utf8')) || {}; } catch (e) { d = {}; }
    if (!d || typeof d !== 'object') d = {};
    const prev = (d.invite_codes_cache && typeof d.invite_codes_cache === 'object') ? d.invite_codes_cache : {};
    const now = new Date();
    const pad = (n) => String(n).padStart(2, '0');
    const at = `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())} `
      + `${pad(now.getHours())}:${pad(now.getMinutes())}:${pad(now.getSeconds())}`;
    d.invite_codes_cache = Object.assign({}, prev, { codes: list, at });
    const tmp = file + '.tmp';
    fs.writeFileSync(tmp, JSON.stringify(d), 'utf8');
    fs.renameSync(tmp, file);
    return true;
  } catch (e) { return false; }
}

function createBridge(softwareCode, apiBase) {
  const BASE = apiBase || DEFAULT_BASE;
  const CODE = String(softwareCode || '');

  function appInfo() { return { softwareCode: CODE, base: BASE }; }

  /* 请求后端：**走 DLL**（hub_backend），token 由 DLL 从 state.json 取，https 由系统 schannel 完成 */
  async function req(method, pathname, body) {
    return hub.backend(method, pathname, body || null);
  }

  async function catalog() {
    const r = await req('GET', '/api/v1/catalog', null);
    const items = (r && r.items) || [];
    const sw = items.find((x) => x && x.code === CODE) || null;
    return { ok: !!sw, software: sw, raw: r };
  }

  /* 邀请档案自愈（三步）：读共享缓存 → 有自己就零请求 → 没有只补自己那一行 → 回写缓存 */
  async function ensureInviteCodes() {
    try {
      const auth = readAuth();
      if (!auth.token) return { ok: false, reason: 'not_logged_in' };
      if (!CODE) return { ok: false, reason: 'no_software_code' };
      const cached = Array.isArray(auth.inviteCodes) ? auth.inviteCodes : null;
      if (cached && cached.indexOf(CODE) >= 0) return { ok: true, skipped: true, codes: cached };

      const r = await req('POST', '/api/v1/hub/invite-codes/init', { softwareCode: CODE });
      const payload = (r && r.data) ? r : ((r && r.items) ? { code: 0, data: r } : r);
      if (payload && payload.code === 0) {
        const list = (payload.data && Array.isArray(payload.data.codes)) ? payload.data.codes : null;
        if (list && list.length) updateInviteCodes(list);
        return { ok: true, created: (payload.data && payload.data.created) || 0, codes: list || [] };
      }
      return { ok: false, code: payload && payload.code, message: (payload && payload.message) || '' };
    } catch (e) {
      return { ok: false, reason: String((e && e.message) || e) };
    }
  }

  return { readAuth, req, catalog, appInfo, ensureInviteCodes, SOFTWARE_CODE: CODE, BASE };
}

module.exports = { readAuth, createBridge, stateFile, updateInviteCodes, DEFAULT_BASE };
