; -*- coding: utf-8 -*-
; 浮桌岛 安装包脚本（Inno Setup 6）
;
; 设计要点（照小康微管家的安装包口径）：
; · **按当前用户安装**（PrivilegesRequired=lowest，装到 %LOCALAPPDATA%\Programs），
;   全程不弹 UAC；配置在 %APPDATA%\DesktopDock 里，装/卸/升级都不碰。
; · AppId 固定 —— Windows 靠它认"同一个软件"，升级会沿用上次的安装目录。
; · 安装/卸载前先结束还在跑的浮桌岛，避免"文件被占用"装不上。
; · 卸载只删程序本身，用户配置（皮肤/布局）保留，重装不丢东西。
;
; 版本号唯一来源是 config.APP_VERSION，打包时用
;   ISCC.exe /DMyAppVersion=1.0.0.0 installer.iss
; 传进来；下面的默认值只是"直接双击编译"时的兜底。

#define MyAppName "浮桌岛"
#define MyAppExe "浮桌岛.exe"
#ifndef MyAppVersion
  #define MyAppVersion "1.0.0.0"
#endif

[Setup]
; ⚠️ AppId 固定不动：改了会装出两个卸载项
AppId={{8C1E6D42-3B7A-4E19-9F52-6D0A2C74E913}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppVerName={#MyAppName} v{#MyAppVersion}
AppPublisher={#MyAppName}
UninstallDisplayName={#MyAppName}
; 安装包 / 卸载列表里的图标（和 exe、托盘同一个小岛）
SetupIconFile=app.ico
UninstallDisplayIcon={app}\{#MyAppExe}
WizardSmallImageFile=wizard_small.png
DefaultDirName={localappdata}\Programs\{#MyAppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir=release
; ★ 用户（2026-12-06 09:36）：安装包文件名用英文 + 版本号，不要"安装包"字样
OutputBaseFilename=desktopDock_{#MyAppVersion}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
CloseApplications=no
UsePreviousAppDir=yes
UsePreviousTasks=yes

[Languages]
; Inno 不自带简体中文，用项目里随带的官方语言文件
Name: "chinese"; MessagesFile: "installer_zh.isl"

[Tasks]
Name: "desktopicon"; Description: "创建桌面快捷方式(&D)"; GroupDescription: "附加任务："

[Files]
; 目录版（onedir）：整个 dist\浮桌岛\ 都要装（浮桌岛.exe + _internal\）
Source: "dist\浮桌岛\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Registry]
; ★ 用户（2026-12-10）：**安装时就直接注册开机自启**，不用等程序首次启动再补写。
;   与程序内 config.set_autostart 同一处 Run 键、同一个值名「浮桌岛」。
;   · uninsdeletevalue：卸载时自动删掉这条 Run 项，不留垃圾；
;   · BeforeInstall=AutostartWanted：老用户如果在设置里关过自启
;     （settings.json 里 autostart=false），升级安装时不强行打开。
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; \
    ValueType: string; ValueName: "{#MyAppName}"; \
    ValueData: """{app}\{#MyAppExe}"" --tray"; \
    Flags: uninsdeletevalue; Check: AutostartWanted

[Icons]
Name: "{autoprograms}\{#MyAppName}"; Filename: "{app}\{#MyAppExe}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExe}"; Tasks: desktopicon

[Run]
; 装完勾选启动；静默安装（自动更新）不启动，交给 updater 的脚本收尾
Filename: "{app}\{#MyAppExe}"; Description: "立即体验 {#MyAppName}"; \
    Flags: nowait postinstall skipifsilent

[UninstallRun]
; 先结束还在跑的浮桌岛再删文件（用户配置不在安装目录，不受影响）
Filename: "taskkill"; Parameters: "/F /IM {#MyAppExe} /T"; Flags: runhidden; \
    RunOnceId: "KillAppBeforeUninstall"

[Code]
// 安装时就写开机自启；但老用户在设置里关过自启的，升级时不强行打开。
// settings.json 是 config.py json.dump(indent=2) 存的，「"autostart": 行独立成行；
// "autostart_touched" 含 "autostart" 子串，所以匹配时必须带上冒号。
function AutostartWanted(): Boolean;
var
  F: String;
  Lines: TStringList;
  I: Integer;
begin
  Result := True;                       // 新装（还没有配置文件）默认注册自启
  F := ExpandConstant('{userappdata}\DesktopDock\settings.json');
  if not FileExists(F) then
    exit;
  Lines := TStringList.Create;
  try
    Lines.LoadFromFile(F);
    for I := 0 to Lines.Count - 1 do
      if Pos('"autostart":', LowerCase(Lines.Strings[I])) > 0 then begin
        if Pos('false', LowerCase(Lines.Strings[I])) > 0 then
          Result := False;              // 用户明确关过 → 升级时不再注册
        break;
      end;
  finally
    Lines.Free;
  end;
end;

// 安装前：结束还在跑的浮桌岛
//
// ⚠️ 浮桌岛的单实例用的是 QLockFile（%TEMP%\desktopdock.instance.lock），
//    不是命名互斥体，CheckForMutexes 检测不到 —— 所以这里直接按进程名结束。
//    静默安装（自动更新）时同样不能弹框，直接杀。
procedure KillRunningApp();
var
  RC: Integer;
begin
  Exec('taskkill.exe', '/F /IM {#MyAppExe} /T', '',
       SW_HIDE, ewWaitUntilTerminated, RC);
  Sleep(700);
end;

// ---------------------------------------------------------------- 目录识别
// ★ 用户（2026-12-06 09:24）：已经装过浮桌岛时，安装包要**自动认出装在哪**，
//   目录页默认就是那个目录，别再让用户重新选。
//
// 两条检测链（按优先级）：
//  ① 注册表里上次的 InstallLocation —— 之前用安装包装过的（Inno 的
//     UsePreviousAppDir 也会用它，这里是为了统一拿到路径做兜底）；
//  ② 没有注册表（比如一直跑的是绿色版）但浮桌岛正在运行 —— 用进程的
//     可执行文件路径反推目录。QLockFile 不是命名互斥体，CheckForMutexes
//     检测不到，所以走 PowerShell 查进程路径。
var
  DetectedDir: String;      // 检测到的已有安装目录（空 = 没检测到）

procedure DetectInstallDir();
var
  Dir, Tmp, Path: String;
  RC: Integer;
  List: TStringList;
  I: Integer;
  ExeName: String;
begin
  DetectedDir := '';
  ExeName := '{#MyAppExe}';

  // ① 注册表：上次安装的目录
  if RegQueryStringValue(HKCU,
      'SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\{#SetupSetting("AppId")}_is1',
      'InstallLocation', Dir) then begin
    Dir := Trim(Dir);
    if Dir <> '' then begin
      DetectedDir := Dir;
      exit;
    end;
  end;

  // ② 正在运行的浮桌岛 → 进程路径反推
  Tmp := ExpandConstant('{tmp}\dd_detect_path.txt');
  Exec(ExpandConstant('{cmd}'),
       '/C powershell -NoProfile -ExecutionPolicy Bypass -Command ' +
       '"(Get-Process -Name ''浮桌岛'' -ErrorAction SilentlyContinue | ' +
       'Select-Object -First 1).Path | Out-File -Encoding unicode ''' + Tmp + '''"',
       '', SW_HIDE, ewWaitUntilTerminated, RC);
  if not FileExists(Tmp) then
    exit;
  List := TStringList.Create;
  try
    List.LoadFromFile(Tmp);
    for I := 0 to List.Count - 1 do begin
      Path := Trim(List.Strings[I]);
      if (Path <> '') and
         (LowerCase(Copy(Path, Length(Path) - Length(ExeName) + 1,
                         Length(ExeName))) = LowerCase(ExeName)) then begin
        DetectedDir := RemoveQuotes(Path);
        DetectedDir := ExtractFileDir(DetectedDir);
        break;
      end;
    end;
  finally
    List.Free;
  end;
  DeleteFile(Tmp);
end;

function InitializeSetup(): Boolean;
begin
  Result := True;
  DetectInstallDir();
end;

// 目录页显示时把检测到的目录顶上去（升级装过的话 Inno 会自动沿用上次目录，
// 那条路不经过这里，也不受影响）。
procedure CurPageChanged(CurPageID: Integer);
begin
  if (CurPageID = wpSelectDir) and (DetectedDir <> '') then begin
    WizardForm.DirEdit.Text := DetectedDir;
  end;
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  Result := '';
  KillRunningApp();
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  RC: Integer;
begin
  if CurUninstallStep = usUninstall then
    Exec('taskkill.exe', '/F /IM {#MyAppExe} /T', '',
         SW_HIDE, ewWaitUntilTerminated, RC);
end;
