; Makes TyTon-Browser-Setup.exe with Inno Setup 6, from the program Cargo built:
;   cargo build --release
;   ISCC.exe installer\tyton-browser.iss
;
; It installs for the current Windows user, without administrator rights, because the browser
; has to be able to replace its own program when it updates itself (src/updates.rs).

; The tests install under another name and Id, next to the real browser.
#ifndef Name
  #define Name "TyTon Browser"
#endif
#ifndef Id
  #define Id "A81BDCBD-9B5A-4F0E-9A5C-6D0C4E5C1F37"
#endif
#ifndef Mutex
  #define Mutex "TyTonBrowserIsRunning"
#endif
#ifndef Program
  #define Program "..\target\release\tyton-browser.exe"
#endif
#ifndef Output
  #define Output "..\target\release"
#endif

[Setup]
; Never change this: it is how Windows and later installers recognise the browser.
AppId={{{#Id}}
AppName={#Name}
; No version here. The browser updates itself, so the one in Windows' app list would be wrong.
AppVerName={#Name}
AppPublisher=TyTonTech
AppPublisherURL=https://github.com/TyTonTech/tyton-browser
AppSupportURL=https://github.com/TyTonTech/tyton-browser/issues
VersionInfoVersion={#GetVersionNumbersString(Program)}
VersionInfoDescription={#Name} Setup
PrivilegesRequired=lowest
DefaultDirName={localappdata}\Programs\{#Name}
DisableProgramGroupPage=yes
DisableDirPage=auto
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
; The browser makes this while it runs (src/browser.rs). Setup then asks to close it.
AppMutex={#Mutex}
CloseApplications=yes
RestartApplications=no
OutputDir={#Output}
OutputBaseFilename=TyTon-Browser-Setup
SetupIconFile=..\assets\icon.ico
UninstallDisplayIcon={app}\tyton-browser.exe
WizardStyle=modern
Compression=lzma2/max
SolidCompression=yes

[Tasks]
Name: desktop; Description: "Put an icon on the desktop"; Flags: unchecked

[Files]
Source: "{#Program}"; DestDir: "{app}"; DestName: "tyton-browser.exe"; Flags: ignoreversion

[Icons]
Name: "{userprograms}\{#Name}"; Filename: "{app}\tyton-browser.exe"; WorkingDir: "{app}"
Name: "{userdesktop}\{#Name}"; Filename: "{app}\tyton-browser.exe"; WorkingDir: "{app}"; Tasks: desktop

[Run]
Filename: "{app}\tyton-browser.exe"; Description: "Open {#Name}"; Flags: nowait postinstall skipifsilent

; What updates leave behind. Logins and bookmarks are in another folder, and are kept.
[UninstallDelete]
Type: files; Name: "{app}\tyton-browser.old-*"
Type: files; Name: "{app}\tyton-browser.new-*"
