"""Build a native macOS installer after running build.py."""
import platform
import shutil
import subprocess
import tempfile
from pathlib import Path

if platform.system() != 'Darwin':
    raise SystemExit('Run on a Mac with pkgbuild.')
arch = platform.machine()
if arch not in ('arm64', 'x86_64'):
    raise SystemExit('Expected Apple Silicon or Intel.')
dist = Path(__file__).resolve().parents[1] / 'dist'
output = dist / f'POD-Sentinel-1.0.2-macOS-{arch}.pkg'
with tempfile.TemporaryDirectory() as tmp:
    root = Path(tmp) / 'payload'
    runtime = root / 'Runtime'
    shutil.copytree(dist / 'POD Sentinel', runtime, symlinks=True)
    binary = runtime / 'POD Sentinel'
    subprocess.run(['lipo', str(binary), '-verify_arch', arch], check=True)
    launcher = root / 'POD Sentinel.command'
    launcher.write_text('#!/bin/sh\nset -eu\ncd "$(dirname "$0")"\nexec "./Runtime/POD Sentinel" "$@"\n')
    launcher.chmod(0o755)
    subprocess.run([str(launcher), '--self-test'], check=True, timeout=60)
    subprocess.run(['pkgbuild', '--root', str(root), '--identifier',
                    'app.podsentinel.desktop', '--version', '1.0.2',
                    '--install-location', '/Applications/POD Sentinel',
                    '--ownership', 'recommended', str(output)], check=True)
    subprocess.run(['pkgutil', '--expand', str(output), str(Path(tmp) / 'check')], check=True)
print(output)
