; ─────────────────────────────────────────────────────────────
; 【已弃用 / DEPRECATED】仅作历史遗留保留，不在自动发布链路内。
;
; 当前唯一分发形态是 CI 产出的便携包 osgb2tiles-win64.zip：
;   https://github.com/HNQX/osgb2tiles/releases/latest/download/osgb2tiles-win64.zip
; 包内已内置便携 Python 3.12.10（含 tkinter / pyproj），解压后双击
; 「启动PythonGUI.cmd」即可运行完整 GUI：无需安装器、无需管理员权限、
; 无需另装 Python 或 VC++ 运行库。
;
; 本脚本当前不可复现，阻塞点：
;   1. GUI 入口依赖 osgb2tiles_gui.exe（PyInstaller 产物），
;      但 osgb2tiles_gui.spec 从未提交入库，无法生成该 exe
;   2. 第 [Files] 段必需 build\bin\vcredist_x64.exe，
;      该文件不在仓库、CI 也不产出，ISCC 会因缺源文件报错
;   3. 全部源路径指向 build\bin\，需先在本机完成 C++ 编译
;   4. 图标期望在 build\bin\，实际位于仓库根目录
;   5. CI 从不调用 ISCC，安装包不是 Release 附件
; 版本号已统一为 2.2（与 README / CLI / GUI 一致），不再是阻塞点。
; 说明见 DEV_ENV.md 的「已弃用」章节。
; ─────────────────────────────────────────────────────────────
; OSGB to 3D Tiles Tool  -  Inno Setup Script
; ─────────────────────────────────────────────────────────────
#define AppName    "OSGB 2 3DTiles"
#define AppVersion "2.2"
#define AppPublisher "AntiGravity GIS"
#define AppExeGUI  "osgb2tiles_gui.exe"
#define AppExeCLI  "osgb2tiles.exe"
#define SrcDir     "build\bin"

[Setup]
AppId={{B3A7C2F1-8E4D-4A6B-9C3E-2F1D8A5B7E9C}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher={#AppPublisher}
DefaultDirName={autopf}\OSGB2Tiles
DefaultGroupName={#AppName}
AllowNoIcons=yes
OutputDir=dist
OutputBaseFilename=OSGB2Tiles_v{#AppVersion}_Setup
SetupIconFile={#SrcDir}\osgb2tiles_gui.ico
Compression=lzma2/ultra64
SolidCompression=yes
LZMAUseSeparateProcess=yes
PrivilegesRequired=admin
WizardStyle=modern
WizardSizePercent=120
MinVersion=10.0
ArchitecturesInstallIn64BitMode=x64compatible

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Create &desktop shortcut (GUI)"; GroupDescription: "Additional:"; Flags: unchecked

[Files]
Source: "{#SrcDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "{#SrcDir}\vcredist_x64.exe"; DestDir: "{tmp}"; Flags: deleteafterinstall

[Icons]
Name: "{group}\OSGB2Tiles GUI"; Filename: "{app}\{#AppExeGUI}"; WorkingDir: "{app}"; IconFilename: "{app}\osgb2tiles_gui.ico"
Name: "{group}\OSGB2Tiles CLI (readme)"; Filename: "{app}\{#AppExeCLI}"; Parameters: "--help"; WorkingDir: "{app}"
Name: "{group}\Uninstall {#AppName}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\OSGB2Tiles"; Filename: "{app}\{#AppExeGUI}"; WorkingDir: "{app}"; IconFilename: "{app}\osgb2tiles_gui.ico"; Tasks: desktopicon

[Run]
Filename: "{tmp}\vcredist_x64.exe"; Parameters: "/install /quiet /norestart"; StatusMsg: "Installing Visual C++ Redistributable..."; Flags: waituntilterminated runhidden; Check: VCRedistNeedsInstall
Filename: "{app}\{#AppExeGUI}"; Description: "Launch OSGB2Tiles GUI now"; Flags: nowait postinstall skipifsilent

[Code]
function VCRedistNeedsInstall: Boolean;
var
  sVersion: String;
  iMajor: Integer;
begin
  Result := True;
  if RegQueryStringValue(HKEY_LOCAL_MACHINE,
    'SOFTWARE\Microsoft\VisualStudio\14.0\VC\Runtimes\x64',
    'Version', sVersion) then
  begin
    iMajor := StrToIntDef(Copy(sVersion, 2, 2), 0);
    if iMajor >= 14 then
    begin
      Result := False;
      Log('VC++ already installed: ' + sVersion);
    end;
  end;
end;
