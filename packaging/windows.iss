[Setup]
AppId=PodSentinel.Desktop
AppName=POD Sentinel
AppVersion=1.2.0
DefaultDirName={localappdata}\Programs\POD Sentinel
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
DisableProgramGroupPage=yes
OutputDir=..\dist
OutputBaseFilename=POD-Sentinel-1.2.0-Windows-x64-Setup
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

[Code]
function AppBusy: Boolean;
var
  Path: String;
  Stream: TFileStream;
begin
  Result := FindWindowByClassName('PODSentinelTray') <> 0;
  Path := ExpandConstant('{app}\POD Sentinel.exe');
  if Result or not FileExists(Path) then Exit;
  { Older installations have no tray window. Check for a locked executable. }
  try
    Stream := TFileStream.Create(Path, fmOpenReadWrite or fmShareExclusive);
    Stream.Free;
  except
    Result := True;
  end;
end;

function WaitForExit: Boolean;
begin
  Result := False;
  while AppBusy do
    if SuppressibleMsgBox('POD Sentinel is running or its files are in use. Choose Exit from the tray icon or dashboard, then click Retry. Closing the browser alone leaves monitoring active. For older versions, press Ctrl+C in the app console.',
      mbError, MB_RETRYCANCEL, IDCANCEL) <> IDRETRY then Exit;
  Result := True;
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  Result := '';
  if not WaitForExit then Result := 'Close POD Sentinel before updating.';
end;

function InitializeUninstall: Boolean;
begin
  Result := WaitForExit;
end;
