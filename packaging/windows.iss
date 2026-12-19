[Setup]
AppId=PodSentinel.Desktop
AppName=POD Sentinel
AppVersion=1.0.1
DefaultDirName={localappdata}\Programs\POD Sentinel
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
DisableProgramGroupPage=yes
OutputDir=..\dist
OutputBaseFilename=POD-Sentinel-1.0.1-Windows-x64-Setup
SetupIconFile=..\assets\POD-Sentinel.ico
UninstallDisplayIcon={app}\POD Sentinel.exe
WizardStyle=modern
Compression=lzma2
SolidCompression=yes
CloseApplications=no
[Files]
Source: "..\dist\POD Sentinel\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion
[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; Flags: unchecked
[Icons]
Name: "{userprograms}\POD Sentinel"; Filename: "{app}\POD Sentinel.exe"; WorkingDir: "{app}"
Name: "{userdesktop}\POD Sentinel (Installed)"; Filename: "{app}\POD Sentinel.exe"; WorkingDir: "{app}"; Tasks: desktopicon
