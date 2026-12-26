#define V GetEnv("POGO_VERSION")
[Setup]
AppId={{7C1E5B0A-52D7-4C0B-9E0B-3B7B0C6A4F11}
AppName=Pogo
AppVersion={#V}
AppPublisher=Üsame Yusufoğlu
AppPublisherURL=https://github.com/usoGT/pogo
DefaultDirName={autopf}\Pogo
DefaultGroupName=Pogo
DisableProgramGroupPage=yes
DisableDirPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=..\out
OutputBaseFilename=Pogo-Setup
SetupIconFile=..\assets\icon.ico
UninstallDisplayIcon={app}\Pogo.exe
WizardStyle=modern
Compression=lzma2
SolidCompression=yes

[Languages]
Name: "tr"; MessagesFile: "compiler:Languages\Turkish.isl"

[Tasks]
Name: "desktop"; Description: "Masaüstüne kısayol koy"
Name: "startup"; Description: "Bilgisayar açılınca Pogo'yu başlat"; Flags: unchecked

[InstallDelete]
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "..\dist\Pogo\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

[Icons]
Name: "{autoprograms}\Pogo"; Filename: "{app}\Pogo.exe"
Name: "{autodesktop}\Pogo"; Filename: "{app}\Pogo.exe"; Tasks: desktop
Name: "{userstartup}\Pogo"; Filename: "{app}\Pogo.exe"; Tasks: startup

[Run]
Filename: "{app}\Pogo.exe"; Description: "Pogo'yu aç"; Flags: nowait postinstall skipifsilent
Filename: "{app}\Pogo.exe"; Flags: nowait; Check: WizardSilent

[Code]
procedure ClosePogo;
var R: Integer;
begin
  Exec(ExpandConstant('{sys}\taskkill.exe'), '/im Pogo.exe /f', '', SW_HIDE, ewWaitUntilTerminated, R);
  Sleep(500);
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  ClosePogo;
  Result := '';
end;

procedure CurUninstallStepChanged(Step: TUninstallStep);
begin
  if Step = usUninstall then ClosePogo;
end;
