// C# 接入示例（P/Invoke，不用 NuGet）
using System;
using System.Runtime.InteropServices;
using System.Text;

static class Hub {
    [DllImport("hub_bridge64.dll", CharSet = CharSet.Ansi, CallingConvention = CallingConvention.Cdecl)]
    static extern int hub_open(string app, string action, StringBuilder buf, int cap);
    [DllImport("hub_bridge64.dll", CharSet = CharSet.Ansi, CallingConvention = CallingConvention.Cdecl)]
    static extern int hub_state(string app, StringBuilder buf, int cap);
    [DllImport("hub_bridge64.dll", CharSet = CharSet.Ansi, CallingConvention = CallingConvention.Cdecl)]
    static extern int hub_health(StringBuilder buf, int cap);

    static string Json(Action<StringBuilder> call) {
        var sb = new StringBuilder(8192);
        call(sb);
        return sb.ToString();
    }

    static void Main() {
        Console.WriteLine(Json(b => Console.WriteLine("rc=" + hub_health(b, b.Capacity))));
        Console.WriteLine(Json(b => Console.WriteLine("rc=" + hub_open("desktopdock", "main", b, b.Capacity))));
        Console.WriteLine(Json(b => Console.WriteLine("rc=" + hub_state("desktopdock", b, b.Capacity))));
    }
}
