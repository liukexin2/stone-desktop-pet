; Stone 桌面宠物 V1.4.0 —— Windows 安装包脚本（Inno Setup 6）
;
; 编译（ISCC 相对路径以本文件所在目录为基准）：
;     ISCC.exe Stone.iss
;
; 产物：release/Stone_Setup.exe
;
; 设计要点（与需求逐条对应）：
;   * 默认装到 %LOCALAPPDATA%\Programs\Stone，可自选路径，不需要管理员权限
;     （PrivilegesRequired=lowest；用户主动选系统目录时由 Windows 处理权限）；
;   * 桌面 / 开始菜单快捷方式、开机自启动都是可选任务，自启动默认关闭；
;   * 覆盖升级不会清空用户的 config 与 data（onlyifdoesntexist）；
;   * 卸载时清理自启动项与便携引导器，并询问是否保留用户数据。

#define MyAppName "Stone"
#define MyAppVersion "1.4.0"
#define MyAppExeName "Stone.exe"
#define MyAppPublisher "Stone Desktop Pet"
#define MyAppURL "https://github.com/liukexin2/stone-desktop-pet"

[Setup]
; 固定 AppId：覆盖升级时识别为同一个程序
AppId={{7C2E9F41-3B8A-4D56-9E17-2A6F5C8D4B93}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppVerName={#MyAppName} V{#MyAppVersion}
AppPublisher={#MyAppPublisher}
AppPublisherURL={#MyAppURL}
AppSupportURL={#MyAppURL}
AppUpdatesURL={#MyAppURL}
; {userpf} = %LOCALAPPDATA%\Programs
DefaultDirName={userpf}\{#MyAppName}
DefaultGroupName={#MyAppName}
UninstallDisplayName={#MyAppName} V{#MyAppVersion}
UninstallDisplayIcon={app}\{#MyAppExeName}
; 不强制管理员；用户若主动选系统目录，向导会提示需要提权
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=..\release
OutputBaseFilename=Stone_Setup
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
DisableProgramGroupPage=yes
CloseApplications=yes
RestartApplications=no
ShowLanguageDialog=no
SetupLogging=yes

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "创建桌面快捷方式"; GroupDescription: "快捷方式"; Flags: checkedonce
Name: "startmenuicon"; Description: "创建开始菜单快捷方式"; GroupDescription: "快捷方式"; Flags: checkedonce
; 开机自启动默认关闭，由用户主动勾选
Name: "autostart"; Description: "开机自动启动 Stone（登录 Windows 后）"; GroupDescription: "启动方式"; Flags: unchecked

[Files]
Source: "..\release\Stone_Portable\Stone.exe"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\release\Stone_Portable\_internal\*"; DestDir: "{app}\_internal"; Flags: ignoreversion recursesubdirs createallsubdirs; Excludes: "logs\*"
Source: "..\release\Stone_Portable\docs\*"; DestDir: "{app}\docs"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\release\Stone_Portable\README.txt"; DestDir: "{app}"; Flags: ignoreversion
; 用户数据：只在不存在时写入，升级不覆盖，卸载默认保留
Source: "..\release\Stone_Portable\config\settings.json"; DestDir: "{app}\config"; Flags: onlyifdoesntexist uninsneveruninstall
Source: "..\release\Stone_Portable\data\*"; DestDir: "{app}\data"; Flags: onlyifdoesntexist uninsneveruninstall recursesubdirs createallsubdirs skipifsourcedoesntexist

[Icons]
Name: "{autoprograms}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: startmenuicon
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon

[Registry]
; 本地安装模式的自启动：直接指向安装路径的 exe；卸载时删除该值
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "Stone"; ValueData: """{app}\{#MyAppExeName}"" --autostart"; Flags: uninsdeletevalue; Tasks: autostart

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "立即启动 {#MyAppName}"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
; 便携模式自启动引导器（如果用户曾用便携版开过自启动），卸载时一并清掉
Type: files; Name: "{localappdata}\Stone\stone_autostart.vbs"
Type: files; Name: "{localappdata}\Stone\autostart.json"
Type: files; Name: "{localappdata}\Stone\stop.flag"
Type: dirifempty; Name: "{localappdata}\Stone"

[Code]
function IsSilentUninstall(): Boolean;
var
  i: Integer;
begin
  Result := False;
  for i := 1 to ParamCount do
  begin
    if (CompareText(ParamStr(i), '/VERYSILENT') = 0) or
       (CompareText(ParamStr(i), '/SILENT') = 0) then
      Result := True;
  end;
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  DataDir: String;
  ConfigDir: String;
begin
  if CurUninstallStep = usPostUninstall then
  begin
    DataDir := ExpandConstant('{app}\data');
    ConfigDir := ExpandConstant('{app}\config');
    if DirExists(DataDir) or DirExists(ConfigDir) then
    begin
      // 静默卸载（自动化测试 / 批量部署）不弹框，默认保留用户数据
      if IsSilentUninstall() then
        Exit;
      if MsgBox('是否保留您的设置、提醒、备忘录和待办数据？' + #13#10 + #13#10 +
                '是：保留数据，下次安装后可以继续使用' + #13#10 +
                '否：彻底删除这些数据',
                mbConfirmation, MB_YESNO or MB_DEFBUTTON1) = IDNO then
      begin
        DelTree(DataDir, True, True, True);
        DelTree(ConfigDir, True, True, True);
      end;
    end;
  end;
end;
