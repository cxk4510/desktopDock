// C++ / Qt / MFC 接入示例（运行时加载，不需要 .lib）
#include <windows.h>
#include <cstdio>

typedef int (*fn2s)(const char*, const char*, char*, int);   // hub_open
typedef int (*fn1s)(const char*, char*, int);                 // hub_state
typedef int (*fn_h)(char*, int);                              // hub_health

int main() {
    HMODULE h = LoadLibraryW(L"hub_bridge64.dll");
    if (!h) { printf("缺 hub_bridge64.dll\n"); return 1; }
    auto open_  = (fn2s)GetProcAddress(h, "hub_open");
    auto state  = (fn1s)GetProcAddress(h, "hub_state");
    auto health = (fn_h)GetProcAddress(h, "hub_health");

    char buf[8192];
    printf("health rc=%d %s\n", health(buf, sizeof(buf)), buf);
    printf("open   rc=%d %s\n", open_("desktopdock", "main", buf, sizeof(buf)), buf);
    printf("state  rc=%d %s\n", state("desktopdock", buf, sizeof(buf)), buf);

    FreeLibrary(h);
    return 0;
}
