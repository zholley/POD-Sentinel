"""Windows executable metadata for Task Manager and Explorer."""
import re
from pathlib import Path


def version_file(root, name):
    from PyInstaller.utils.win32 import versioninfo as vi

    setup = (root / 'packaging/windows.iss').read_text(encoding='utf-8')
    match = re.search(r'^AppVersion=(\d+\.\d+\.\d+)\s*$', setup, re.MULTILINE)
    if not match:
        raise ValueError('Expected a three-part AppVersion in windows.iss')
    version = match[1]
    parts = tuple(map(int, version.split('.'))) + (0,)
    fields = {
        'FileDescription': name,
        'ProductName': name,
        'InternalName': name,
        'OriginalFilename': name + '.exe',
        'FileVersion': version,
        'ProductVersion': version,
        'Comments': 'Printify Order Monitor',
    }
    table = vi.StringTable('040904B0', [vi.StringStruct(k, v) for k, v in fields.items()])
    info = vi.VSVersionInfo(
        ffi=vi.FixedFileInfo(filevers=parts, prodvers=parts),
        kids=[vi.StringFileInfo([table]), vi.VarFileInfo([vi.VarStruct('Translation', [1033, 1200])])],
    )
    path = root / 'build/windows-version.txt'
    path.parent.mkdir(exist_ok=True)
    path.write_text(str(info), encoding='utf-8')
    return path


def check_branding(binary, name):
    import win32api

    for field in ('FileDescription', 'ProductName'):
        value = win32api.GetFileVersionInfo(str(binary), '\\StringFileInfo\\040904B0\\' + field)
        if value != name:
            raise RuntimeError(f'Unexpected Windows {field}: {value!r}')
