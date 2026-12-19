@echo off
cd /d "%~dp0"
py -3 -m venv .venv || python -m venv .venv || goto fail
".venv\Scripts\python.exe" -c "import sys; assert sys.version_info >= (3,12)" || goto fail
".venv\Scripts\python.exe" -m pip install -r requirements.txt || goto fail
choice /m "Create desktop shortcut"
if errorlevel 2 goto launch
powershell -NoProfile -Command "$w=New-Object -ComObject WScript.Shell; $s=$w.CreateShortcut([Environment]::GetFolderPath('Desktop')+'\POD Sentinel.lnk'); $s.TargetPath=(Resolve-Path '.\Launch.cmd').Path; $s.IconLocation=(Resolve-Path '.\assets\POD-Sentinel.ico').Path+',0'; $s.Save()"
:launch
Launch.cmd
:fail
echo Install Python 3.12 or newer and check your internet connection.
pause
