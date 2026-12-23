/* hub_bridge.h —— 小康管控中心「嵌入桥」动态库（C ABI，32/64 位各编一份）
 *
 * 为什么是 DLL：想要"一个文件、任何语言直接接入、不用常驻进程、毫秒级"，
 * 只有进程内二进制（C ABI）能做到。C / C++ / C# / Delphi / 易语言 / Python(ctypes) / Node(ffi)
 * 都是 LoadLibrary + 调函数。
 *
 * 约定
 *   · 所有字符串都是 **UTF-8**（不接收 wchar_t）；
 *   · 输出用调用方给的缓冲区：成功返回 0，out 里是服务端原样 JSON；
 *     缓冲区不够返回 -2（out 置空），请换 >= 8192 字节的缓冲区；
 *   · 失败返回负数，out 里是 {"ok":false,"err":"..."}（若 cap>0）；
 *   · 线程安全：无全局可变状态（每次调用独立），可在任意线程调用；不要在多线程里共享同一个 out 缓冲。
 *
 * 用法（C++）：
 *    HMODULE h = LoadLibraryW(L"hub_bridge.dll");
 *    auto fn = (int(*)(const char*, const char*, char*, int))GetProcAddress(h, "hub_open");
 *    char buf[8192] = {0};
 *    int rc = fn("desktopdock", "main", buf, sizeof(buf));
 *    // rc == 0 → buf 里是 {"ok":true,...}
 */
#ifndef HUB_BRIDGE_H
#define HUB_BRIDGE_H

#ifdef HUB_BRIDGE_BUILD
#  define HUB_API __declspec(dllexport)
#else
#  define HUB_API __declspec(dllimport)
#endif

#ifdef __cplusplus
extern "C" {
#endif

/* 唤起管控中心并切到指定页面。
 * app    : 软件码（"desktopdock"），可传 "" 
 * action : "main" / "login" / "skin" / "unlock" / "announce" / "recharge" / "recommend"
 * 返回 0=成功；-1=参数错；-3=管控中心未安装/拉不起来；-4=请求失败；-2=缓冲不够 */
HUB_API int hub_open(const char *app, const char *action, char *out, int cap);

/* 取登录态/权益/皮肤（相当于 GET /state?code=app）。
 * 返回同上；成功时 out 里是
 * {"ok":true,"logged":true,"capsule":"限免","nickname":"小康","token":"...","bought":false,...} */
HUB_API int hub_state(const char *app, char *out, int cap);

/* 探活：1=管控中心在跑；0=没跑（不会自动拉起）。out 可传 NULL。 */
HUB_API int hub_health(char *out, int cap);

/* 关闭管控中心（调试/收尾用；正式软件不要调）。 */
HUB_API int hub_shutdown(char *out, int cap);

/* 读登录态/余额/已购：直接把 %LOCALAPPDATA%\XiaoKangCenter\state.json 原样返回（UTF-8 JSON）。
 * 返回 -6 = 这个文件还不存在（用户从没在管控中心登录过）。 */
HUB_API int hub_auth(char *out, int cap);

/* 直连后端 license-server（自动带 state.json 里的 token，https 走系统 schannel）。
 * method: "GET" / "POST"；path: "/api/v1/catalog"；body: POST 的 JSON（GET 传 NULL）。
 * 返回 -5 = 没登录（state.json 里没 token）；base 可用环境变量 XIAOKANG_API_BASE 覆盖。 */
HUB_API int hub_backend(const char *method, const char *path, const char *json_body, char *out, int cap);

/* 通用调用：直接打管控中心的任意端点（**未来新增接口不用重编 DLL**）。
 * method : "GET" / "POST"
 * path   : "/state?code=desktopdock" / "/open" / "/events?code=x&wait=20" ...
 * body   : POST 的 JSON（GET 传 NULL）
 * 例：hub_call("GET", "/state?code=desktopdock", NULL, buf, sizeof(buf)); */
HUB_API int hub_call(const char *method, const char *path, const char *json_body, char *out, int cap);

/* 版本串，例如 "hub_bridge/1.0.0"。 */
HUB_API const char *hub_version(void);

#ifdef __cplusplus
}
#endif

#endif /* HUB_BRIDGE_H */
