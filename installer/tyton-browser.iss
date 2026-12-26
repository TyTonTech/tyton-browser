; Makes TyTon-Browser-Setup.exe with Inno Setup 6. tools/make-release.ps1 calls it.
;
; It installs for the current Windows user, without administrator rights, because the browser
; brings its own updates in: launcher/ describes what is where. The same folder and Id as the
; first TyTon Browser (up to 0.4), so that this one takes its place.

; The tests install under another name and Id, next to the real browser.
#ifndef Name
  #define Name "TyTon Browser"
#endif
#ifndef Id
  #define Id "A81BDCBD-9B5A-4F0E-9A5C-6D0C4E5C1F37"
#endif
; The finished files: the starter, the folder of the browser, and its version.
#ifndef Starter
  #define Starter "..\launcher\target\release\tyton-browser.exe"
#endif
#ifndef Engine
  #error Say where the browser is, for example /DEngine=C:\tyton-obj\release\dist\tyton
#endif
#ifndef Version
  #error Say which version it is, for example /DVersion=0.5.0
#endif
#ifndef Branding
  #define Branding "..\tyton\branding"
#endif
#ifndef Output
  #define Output "..\release"
#endif
; What Windows calls the browser in its settings for links and files.
#define Client "Software\Clients\StartMenuInternet\" + Name
#define Document StringChange(Name, " ", "") + "HTML"

[Setup]
; Never change this: it is how Windows and later installers recognise the browser.
AppId={{{#Id}}
AppName={#Name}
; No version here. The browser updates itself, so the one in Windows' app list would be wrong.
AppVerName={#Name}
AppPublisher=TyTonTech
AppPublisherURL=https://github.com/TyTonTech/tyton-browser
AppSupportURL=https://github.com/TyTonTech/tyton-browser/issues
VersionInfoVersion={#Version}
VersionInfoDescription={#Name} Setup
PrivilegesRequired=lowest
DefaultDirName={localappdata}\Programs\{#Name}
DisableProgramGroupPage=yes
DisableDirPage=auto
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
; The first TyTon Browser makes this while it runs. Setup then asks to close it.
AppMutex=TyTonBrowserIsRunning
CloseApplications=yes
RestartApplications=no
ChangesAssociations=yes
OutputDir={#Output}
OutputBaseFilename=TyTon-Browser-Setup
SetupIconFile=..\launcher\assets\icon.ico
UninstallDisplayIcon={app}\tyton-browser.exe
WizardStyle=modern
Compression=lzma2/max
SolidCompression=yes
LZMAUseSeparateProcess=yes

[Tasks]
Name: desktop; Description: "Put an icon on the desktop"; Flags: unchecked

[Files]
Source: "{#Starter}"; DestDir: "{app}"; DestName: "tyton-browser.exe"; Flags: ignoreversion
Source: "{#Engine}\*"; DestDir: "{app}\engine-{#Version}"; Flags: ignoreversion recursesubdirs
Source: "{#Branding}\content\icon128.png"; DestDir: "{app}"; DestName: "tyton-browser.png"; Flags: ignoreversion

; The Id is the one that the starter gives every version, so that the window of a new version
; still belongs to an icon on the taskbar.
[Icons]
Name: "{userprograms}\{#Name}"; Filename: "{app}\tyton-browser.exe"; WorkingDir: "{app}"; AppUserModelID: "TyTonTech.TyTonBrowser"
Name: "{userdesktop}\{#Name}"; Filename: "{app}\tyton-browser.exe"; WorkingDir: "{app}"; AppUserModelID: "TyTonTech.TyTonBrowser"; Tasks: desktop

[Registry]
; How websites' notifications look in Windows. Without this, each version of the browser would
; be another program there, with settings of its own, and a click would lead nowhere. The name
; is the one of the icons above, so a test doesn't touch it.
#if Name == "TyTon Browser"
  #define Notifications "Software\Classes\AppUserModelId\TyTonTech.TyTonBrowser"
Root: HKCU; Subkey: "{#Notifications}"; ValueType: string; ValueName: "DisplayName"; ValueData: "{#Name}"; Flags: uninsdeletekey
Root: HKCU; Subkey: "{#Notifications}"; ValueType: string; ValueName: "IconUri"; ValueData: "{app}\tyton-browser.png"
; What the browser itself keeps there.
Root: HKCU; Subkey: "Software\Mozilla\TyTonBrowser"; Flags: dontcreatekey uninsdeletekey
#endif
; Lets the user choose TyTon for links and files in Windows' settings, under "Default apps".
Root: HKCU; Subkey: "Software\Classes\{#Document}"; ValueType: string; ValueData: "{#Name} Document"; Flags: uninsdeletekey
Root: HKCU; Subkey: "Software\Classes\{#Document}\DefaultIcon"; ValueType: string; ValueData: "{app}\tyton-browser.exe,0"
Root: HKCU; Subkey: "Software\Classes\{#Document}\shell\open\command"; ValueType: string; ValueData: """{app}\tyton-browser.exe"" -osint -url ""%1"""
Root: HKCU; Subkey: "{#Client}"; ValueType: string; ValueData: "{#Name}"; Flags: uninsdeletekey
Root: HKCU; Subkey: "{#Client}\DefaultIcon"; ValueType: string; ValueData: "{app}\tyton-browser.exe,0"
Root: HKCU; Subkey: "{#Client}\shell\open\command"; ValueType: string; ValueData: """{app}\tyton-browser.exe"""
Root: HKCU; Subkey: "{#Client}\Capabilities"; ValueType: string; ValueName: "ApplicationName"; ValueData: "{#Name}"
Root: HKCU; Subkey: "{#Client}\Capabilities"; ValueType: string; ValueName: "ApplicationIcon"; ValueData: "{app}\tyton-browser.exe,0"
Root: HKCU; Subkey: "{#Client}\Capabilities"; ValueType: string; ValueName: "ApplicationDescription"; ValueData: "A light web browser with a built-in ad blocker."
Root: HKCU; Subkey: "{#Client}\Capabilities\StartMenu"; ValueType: string; ValueName: "StartMenuInternet"; ValueData: "{#Name}"
Root: HKCU; Subkey: "{#Client}\Capabilities\URLAssociations"; ValueType: string; ValueName: "http"; ValueData: "{#Document}"
Root: HKCU; Subkey: "{#Client}\Capabilities\URLAssociations"; ValueType: string; ValueName: "https"; ValueData: "{#Document}"
#define Ending(str Name) "Root: HKCU; Subkey: """ + Client + "\Capabilities\FileAssociations""; ValueType: string; ValueName: """ + Name + """; ValueData: """ + Document + """"
{#Ending(".htm")}
{#Ending(".html")}
{#Ending(".xhtml")}
{#Ending(".svg")}
{#Ending(".pdf")}
Root: HKCU; Subkey: "Software\RegisteredApplications"; ValueType: string; ValueName: "{#Name}"; ValueData: "{#Client}\Capabilities"; Flags: uninsdeletevalue

[Run]
Filename: "{app}\tyton-browser.exe"; Description: "Open {#Name}"; Flags: nowait postinstall skipifsilent
; An update of the first TyTon Browser starts this installer with /SILENT /OPEN=<website or nothing>.
Filename: "{app}\tyton-browser.exe"; Parameters: "{code:Website}"; Flags: nowait; Check: OpensBrowser

[Code]
function OpensBrowser: Boolean;
begin
  Result := WizardSilent and (ExpandConstant('{param:OPEN|-}') <> '-');
end;

function Website(Param: String): String;
begin
  Result := ExpandConstant('{param:OPEN}');
  if Result <> '' then
    Result := '"' + Result + '"';
end;

[InstallDelete]
; What the first TyTon Browser's updates left behind.
Type: files; Name: "{app}\tyton-browser.old-*"
Type: files; Name: "{app}\tyton-browser.new-*"

; What updates brought. Logins and bookmarks are in another folder, and are kept.
[UninstallDelete]
Type: files; Name: "{app}\tyton-browser.old-*"
Type: files; Name: "{app}\tyton-browser.new-*"
Type: files; Name: "{app}\update.lock"
Type: files; Name: "{app}\download.tmp"
Type: files; Name: "{app}\given-up"
Type: filesandordirs; Name: "{app}\engine-*"
