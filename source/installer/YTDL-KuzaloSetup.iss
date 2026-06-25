; ============================================================================
;  YTDL-Kuzalo — Inno Setup script
;  Builds installer\YTDL-KuzaloSetup.exe from the PyInstaller output and the
;  bundled binaries. Adapt only via the #define block right below.
; ============================================================================

#define MyAppName        "YTDL-Kuzalo"
#define MyAppVersion     "1.2.0"
#define MyAppPublisher   "Kuzalo"
#define MyAppExeName     "ytdl-kuzalo-server.exe"
#define MyAppCliName     "ytdl-kuzalo.exe"
#define MyAppWizardName  "ytdl-kuzalo-wizard.exe"
#define TaskName         "YTDL-Kuzalo Daemon"
#define LegacyVbsName    "ytdl-kuzalo.vbs"
#define ExtensionXpi     "ytdl-kuzalo.xpi"
#define ExtensionId      "ytdl-kuzalo@local"
#define CwsUrl           "https://chromewebstore.google.com/detail/ytdl-kuzalo/PLACEHOLDER"

[Setup]
AppId={{C7BABF5C-DD6F-47EE-9B35-E42E18ECF739}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
PrivilegesRequired=lowest
DefaultDirName={localappdata}\{#MyAppName}
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
DisableFinishedPage=no
DisableDirPage=yes
DisableReadyPage=no
OutputDir=.
OutputBaseFilename=YTDL-KuzaloSetup
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
SetupIconFile=..\assets\logo.ico
UninstallDisplayIcon={app}\{#MyAppCliName}
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"
Name: "french";  MessagesFile: "compiler:Languages\French.isl"
Name: "spanish"; MessagesFile: "compiler:Languages\Spanish.isl"

[Files]
; PyInstaller output (CLI + server exes + _internal/)
Source: "..\dist\ytdl-kuzalo\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
; Bundled native binaries (ffmpeg, ffprobe, deno)
Source: "..\third_party\bin\*"; DestDir: "{app}\bin"; Flags: ignoreversion
; Signed Firefox extension (build_installer.py drops the signed copy here)
Source: "..\dist\{#ExtensionXpi}"; DestDir: "{app}\extension"; Flags: ignoreversion
; Uninstall helper for the extension
Source: "remove_extension.ps1"; DestDir: "{app}"; Flags: ignoreversion
; Autostart task (un)register helpers (PS Register-ScheduledTask works for
; non-admin installs; the legacy schtasks.exe /Create silently fails with
; "Access is denied" under PrivilegesRequired=lowest).
Source: "register-task.ps1"; DestDir: "{app}"; Flags: ignoreversion
Source: "unregister-task.ps1"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
; Re-runs the wizard so the user can change folder / port / language later.
Name: "{app}\Edit {#MyAppName} settings"; Filename: "{app}\{#MyAppWizardName}"
Name: "{group}\Edit {#MyAppName} settings"; Filename: "{app}\{#MyAppWizardName}"
Name: "{app}\Uninstall {#MyAppName}"; Filename: "{uninstallexe}"
Name: "{group}\Uninstall {#MyAppName}"; Filename: "{uninstallexe}"

; NOTE: the post-install "Install for Chrome / Edge / Brave" prompt was
; removed. Only the Firefox extension ships today, and the Chrome Web Store
; URL (CwsUrl above) is still a placeholder, so the checkbox would have opened
; a broken page. Re-add a [Run]/[CustomMessages] block here once the Chromium
; extension is actually published and CwsUrl points at a real listing.

[Code]
function GetUninstallString(): String;
var
  Key, Value: String;
begin
  Key := 'Software\Microsoft\Windows\CurrentVersion\Uninstall\{#SetupSetting("AppId")}_is1';
  Value := '';
  if not RegQueryStringValue(HKCU, Key, 'UninstallString', Value) then
    RegQueryStringValue(HKLM, Key, 'UninstallString', Value);
  Result := Value;
end;

function IsServerRunning(): Boolean;
var
  ResultCode: Integer;
begin
  // curl is shipped with Win10/11. Exit code 0 = HTTP 200 OK on /health.
  Result := Exec(ExpandConstant('{cmd}'),
    '/c curl -sf http://127.0.0.1:7531/health >nul 2>&1',
    '', SW_HIDE, ewWaitUntilTerminated, ResultCode) and (ResultCode = 0);
end;

procedure StopRunningServer();
var
  ResultCode: Integer;
begin
  // Graceful: tells the Flask server to exit (works for both legacy VBS-launched
  // pythonw.exe and new ytdl-kuzalo-server.exe).
  Exec(ExpandConstant('{cmd}'),
    '/c curl -s -X POST http://127.0.0.1:7531/shutdown >nul 2>&1',
    '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
  // Hard kill as a fallback (in case the API never came up).
  Exec('taskkill.exe', '/F /IM ytdl-kuzalo-server.exe', '',
    SW_HIDE, ewWaitUntilTerminated, ResultCode);
  // Give the OS a beat to release file locks.
  Sleep(500);
end;

procedure RemoveLegacyAutostart();
var
  VbsPath: String;
begin
  VbsPath := ExpandConstant('{userappdata}\Microsoft\Windows\Start Menu\Programs\Startup\{#LegacyVbsName}');
  if FileExists(VbsPath) then
    DeleteFile(VbsPath);
end;

function InitializeSetup(): Boolean;
var
  Uninst, Cmd: String;
  ResultCode: Integer;
begin
  Result := True;

  // 1) If a running daemon (legacy or current) is on port 7531, ask the user
  //    if we should stop it. Either way we proceed to clean up.
  if IsServerRunning() then
    StopRunningServer();

  // 2) Remove any leftover VBS in Startup (from the dev / pip flow).
  RemoveLegacyAutostart();

  // 3) If a previous installer-managed install exists, run its silent uninstaller.
  Uninst := GetUninstallString();
  if Uninst = '' then Exit;

  if MsgBox('{#MyAppName} is already installed. Setup will remove the existing ' +
            'version and install a fresh copy. Continue?',
            mbConfirmation, MB_YESNO) <> IDYES then
  begin
    Result := False;
    Exit;
  end;

  Uninst := RemoveQuotes(Uninst);
  Cmd := '/VERYSILENT /SUPPRESSMSGBOXES /NORESTART';
  Exec(Uninst, Cmd, '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
end;

function GetFirefoxPath(): String;
var
  Path: String;
begin
  Result := '';
  if RegQueryStringValue(HKLM, 'SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\firefox.exe', '', Path) then
    Result := Path
  else if RegQueryStringValue(HKLM, 'SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\App Paths\firefox.exe', '', Path) then
    Result := Path
  else if RegQueryStringValue(HKCU, 'SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\firefox.exe', '', Path) then
    Result := Path
  else if FileExists(ExpandConstant('{commonpf}\Mozilla Firefox\firefox.exe')) then
    Result := ExpandConstant('{commonpf}\Mozilla Firefox\firefox.exe');
end;

procedure RollbackInstall();
var
  Uninst, CmdParams: String;
  ResultCode: Integer;
begin
  // Defer the silent uninstaller via cmd /c (ping ...) & uninstall — Setup.exe
  // is still holding files open at ssPostInstall, so a direct call would fail
  // to delete some of them. Pinging ~5 s is long enough for Setup to exit and
  // release its locks. See WINDOWS-INSTALLER-PLAYBOOK gotcha #8.
  Uninst := GetUninstallString();
  if Uninst = '' then Exit;
  Uninst := RemoveQuotes(Uninst);
  CmdParams := '/c (ping -n 5 127.0.0.1 >nul) & "' + Uninst +
               '" /VERYSILENT /SUPPRESSMSGBOXES /NORESTART';
  Exec('cmd.exe', CmdParams, '', SW_HIDE, ewNoWait, ResultCode);
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  ResultCode: Integer;
  ExecOK: Boolean;
  AppDir, ServerExe, WizardExe, ConfigPath, XpiPath, FirefoxPath: String;
begin
  if CurStep <> ssPostInstall then Exit;

  AppDir     := ExpandConstant('{app}');
  ServerExe  := AppDir + '\{#MyAppExeName}';
  WizardExe  := AppDir + '\{#MyAppWizardName}';
  ConfigPath := AppDir + '\config.py';
  XpiPath    := AppDir + '\extension\ytdl-kuzalo.xpi';

  // 1) Run the configuration wizard. Cancel / X / non-zero exit → rollback.
  WizardForm.StatusLabel.Caption := 'Configuring...';
  Exec(WizardExe, '', '', SW_SHOW, ewWaitUntilTerminated, ResultCode);
  if (ResultCode <> 0) or (not FileExists(ConfigPath)) then
  begin
    MsgBox('Configuration cancelled. Setup will roll back the installation ' +
           'in the background after exit.',
           mbInformation, MB_OK);
    RollbackInstall();
    Exit;
  end;

  // 2) Register the ONLOGON Task Scheduler entry via PowerShell's
  //    Register-ScheduledTask (Task Scheduler v2 COM API). The legacy
  //    schtasks.exe path fails with "Access is denied" under
  //    PrivilegesRequired=lowest because /Create on schtasks.exe always
  //    requires admin, regardless of /RU /RL /IT flags. Register-ScheduledTask
  //    honors the per-user task-creation right and works without elevation.
  //    The daemon reads <app>/config.py at startup, so no port/output args needed.
  WizardForm.StatusLabel.Caption := 'Registering autostart...';
  ExecOK := Exec('powershell.exe',
       '-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File "' +
         AppDir + '\register-task.ps1"',
       '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
  if (not ExecOK) or (ResultCode <> 0) then
  begin
    MsgBox('Failed to register the YTDL-Kuzalo autostart task. ' +
           'The app will still run when launched manually from the Start menu, ' +
           'but it will not start automatically at the next login.' + #13#10 + #13#10 +
           'Exit code: ' + IntToStr(ResultCode),
           mbError, MB_OK);
  end;

  // 3) Start the daemon now (so the user doesn't have to log out and back in).
  WizardForm.StatusLabel.Caption := 'Starting server...';
  Exec(ExpandConstant('{cmd}'),
       '/c start "" "' + ServerExe + '"', '',
       SW_HIDE, ewNoWait, ResultCode);

  // 4) Open Firefox with the .xpi for the user to confirm install.
  FirefoxPath := GetFirefoxPath();
  if (FirefoxPath <> '') and FileExists(XpiPath) then
  begin
    WizardForm.StatusLabel.Caption := 'Opening Firefox to install the extension...';
    Exec(FirefoxPath, '"' + XpiPath + '"', '',
         SW_SHOW, ewNoWait, ResultCode);
  end;
end;

[UninstallRun]
; Stop the daemon before deleting files (avoids file-in-use errors).
Filename: "{cmd}"; Parameters: "/c curl -s -X POST http://127.0.0.1:7531/shutdown >nul 2>&1"; Flags: runhidden; RunOnceId: "Shutdown"
Filename: "taskkill.exe"; Parameters: "/F /IM ytdl-kuzalo-server.exe"; Flags: runhidden; RunOnceId: "Kill"
; Remove the Task Scheduler entry (PS path mirrors the install side).
Filename: "powershell.exe"; \
  Parameters: "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File ""{app}\unregister-task.ps1"""; \
  Flags: runhidden; RunOnceId: "Task"
; Best-effort extension cleanup across Firefox profiles.
Filename: "powershell.exe"; \
  Parameters: "-ExecutionPolicy Bypass -WindowStyle Hidden -File ""{app}\remove_extension.ps1"""; \
  Flags: runhidden; RunOnceId: "ExtClean"

[UninstallDelete]
; Generated at runtime, not in [Files] manifest.
Type: filesandordirs; Name: "{app}\logs"
Type: filesandordirs; Name: "{app}\__pycache__"
Type: files; Name: "{app}\config.py"
