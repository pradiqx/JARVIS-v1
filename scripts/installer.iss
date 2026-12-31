; JARVIS v1 Inno Setup Installer (WDAC-Safe Native Launcher Package)
; Launches verified .venv\Scripts\pythonw.exe -m jarvis.main --app to avoid unsigned PyInstaller DLL blocks.

#define MyAppName "JARVIS Control Panel"
#define MyAppVersion "1.0.0"
#define MyAppPublisher "JARVIS Studio"
#define MyAppExe "{app}\.venv\Scripts\pythonw.exe"

[Setup]
AppId={{8E7B9C1A-4D23-4C5E-9A71-2F93D8F0C421}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
DefaultDirName={localappdata}\JARVIS
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir=dist
OutputBaseFilename=JARVIS-Setup
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
UninstallDisplayIcon={app}\data\jarvis_orb.ico

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Create a Desktop shortcut (Desktop Studio --app)"; GroupDescription: "Additional shortcuts:"
Name: "autostart"; Description: "Start JARVIS quietly on Windows sign-in"; GroupDescription: "Additional shortcuts:"; Flags: unchecked

[Files]
Source: "..\src\*"; DestDir: "{app}\src"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\config\*"; DestDir: "{app}\config"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\scripts\*"; DestDir: "{app}\scripts"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\pyproject.toml"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\uv.lock"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{autoprograms}\JARVIS"; Filename: "{#MyAppExe}"; Parameters: "-m jarvis.main --app"; WorkingDir: "{app}"; IconFilename: "{app}\data\jarvis_orb.ico"
Name: "{autodesktop}\JARVIS"; Filename: "{#MyAppExe}"; Parameters: "-m jarvis.main --app"; WorkingDir: "{app}"; IconFilename: "{app}\data\jarvis_orb.ico"; Tasks: desktopicon

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "JARVIS"; ValueData: """{#MyAppExe}"" -m jarvis.main --app --start-sleeping"; Flags: uninsdeletevalue; Tasks: autostart

[Run]
Filename: "powershell.exe"; Parameters: "-NoProfile -ExecutionPolicy Bypass -File ""{app}\scripts\bootstrap_windows.ps1"" -Mode app"; WorkingDir: "{app}"; StatusMsg: "Bootstrapping JARVIS Python environment..."; Flags: runhidden waituntilterminated
Filename: "{#MyAppExe}"; Parameters: "-m jarvis.main --app"; Description: "Launch JARVIS Control Panel"; Flags: nowait postinstall skipifsilent
