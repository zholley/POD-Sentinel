"""Build and validate the native app directory before packaging."""
from pathlib import Path
import subprocess
import sys

root = Path(__file__).resolve().parents[1]
name = 'POD Sentinel'
args = [
    sys.executable, '-m', 'PyInstaller', '--onedir', '--noconfirm',
    '--name', name, '--specpath', 'build', '--collect-all', 'tzdata',
    '--collect-submodules', 'uvicorn', '--add-data', f"{root / 'web'}:web",
    '--add-data', f"{root / 'assets'}:assets",
]
if sys.platform == 'win32':
    from windows_branding import check_branding, version_file
    args.extend(['--windowed', '--version-file', str(version_file(root, name))])
    # CredRead imports win32timezone dynamically to decode LastWritten.
    args.extend(['--icon', str(root / 'assets/POD-Sentinel.ico'), '--exclude-module', 'keyring',
                 '--hidden-import', 'win32timezone'])
elif sys.platform == 'darwin':
    args.extend(['--hidden-import', 'keyring.backends.macOS',
                 '--copy-metadata', 'keyring', '--exclude-module', 'win32cred',
                 '--exclude-module', 'win32crypt'])
else:
    raise SystemExit('Build on Windows or macOS.')
subprocess.run([*args, 'launch.py'], cwd=root, check=True)
binary = root / 'dist' / name / (name + ('.exe' if sys.platform == 'win32' else ''))
if sys.platform == 'win32':
    check_branding(binary, name)
subprocess.run([str(binary), '--self-test'], cwd=binary.parent, check=True, timeout=60)

