[Setup]
AppId=RAVEN.fuscher.Hunt
AppName=RAVEN
AppVersion={#Version}
DefaultDirName={localappdata}\Programs\RAVEN
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
AppMutex=Local\RAVEN.fuscher.desktop.1
SetupIconFile=..\raven\assets\raven-relief.ico
UninstallDisplayIcon={app}\RAVEN.exe
OutputDir=..\dist
OutputBaseFilename=RAVEN-{#Version}-Setup
Compression=lzma2/fast
SolidCompression=yes
DisableProgramGroupPage=yes
WizardStyle=modern

[Languages]
Name: "zh"; MessagesFile: "compiler:Languages\ChineseSimplified.isl"
Name: "en"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; Flags: unchecked

[Files]
Source: "{#SourceRoot}\RAVEN.exe"; DestDir: "{app}"; Flags: ignoreversion
Source: "{#SourceRoot}\Rust-LICENSES.txt"; DestDir: "{app}"; Flags: ignoreversion
Source: "{#SourceRoot}\启动帮助.txt"; DestDir: "{app}"; Flags: ignoreversion
Source: "{#SourceRoot}\versions\*"; DestDir: "{app}\versions"; Flags: ignoreversion recursesubdirs uninsneveruninstall
Source: "{#SourceRoot}\current.json"; DestDir: "{app}"; Flags: onlyifdoesntexist

[Icons]
Name: "{autoprograms}\RAVEN"; Filename: "{app}\RAVEN.exe"
Name: "{autodesktop}\RAVEN"; Filename: "{app}\RAVEN.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\RAVEN.exe"; Parameters: "--install {#Version}"; Flags: waituntilterminated
Filename: "{app}\RAVEN.exe"; Description: "{cm:LaunchProgram,RAVEN}"; Flags: nowait postinstall skipifsilent

[UninstallRun]
Filename: "{app}\RAVEN.exe"; Parameters: "--cleanup"; Flags: waituntilterminated; RunOnceId: "ManagedVersions"

[UninstallDelete]
Type: files; Name: "{app}\.launcher.lock"
Type: files; Name: "{app}\.started"
Type: files; Name: "{app}\.current.tmp"
Type: files; Name: "{app}\logs\update-*.log"
Type: dirifempty; Name: "{app}\logs"

[Code]
// Setup evaluates [UninstallRun] checks while writing the uninstall log.
// Ask about personal data only once the user actually starts uninstalling.
procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  ExitCode: Integer;
  Launcher: String;
begin
  if CurUninstallStep <> usUninstall then Exit;
  if UninstallSilent then Exit;
  Launcher := ExpandConstant('{app}\RAVEN.exe');
  if FileExists(Launcher) then
    Exec(Launcher, '--uninstall', ExpandConstant('{app}'), SW_SHOWNORMAL,
         ewWaitUntilTerminated, ExitCode);
end;
