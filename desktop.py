"""Operating system boundaries for POD Sentinel. No store access at import time."""
import os
from pathlib import Path
import sys
import threading
import webbrowser

RESOURCES = Path(__file__).resolve().parent
SERVICE = 'POD Sentinel/Printify'
ACCOUNT = 'personal-access-token'


def data_dir():
    if sys.platform == 'win32':
        return Path(os.environ['LOCALAPPDATA']) / 'POD Sentinel'
    if sys.platform == 'darwin':
        return Path.home() / 'Library' / 'Application Support' / 'POD Sentinel'
    # Allows development and isolated test runs without enabling another credential backend.
    return Path.home() / '.local' / 'share' / 'pod-sentinel'


class CredentialError(Exception):
    pass


class WindowsVault:
    def __init__(self, target=SERVICE):
        import win32cred, pywintypes
        self.error = pywintypes.error
        self.api = win32cred
        self.target = target

    def read(self):
        try:
            entry = self.api.CredRead(self.target, self.api.CRED_TYPE_GENERIC, 0)
        except self.error as exc:
            if exc.winerror == 1168:  # ERROR_NOT_FOUND
                return None
            raise
        return entry['CredentialBlob'].decode('utf-8')

    def write(self, token):
        # pywin32's writer doubles ASCII token size by forcing UTF-16.
        # CredWriteW accepts a raw byte blob, which CredRead returns unchanged.
        import ctypes as ct
        from ctypes import wintypes as w

        class Credential(ct.Structure):
            _fields_ = [
                ('Flags', w.DWORD), ('Type', w.DWORD), ('TargetName', w.LPWSTR),
                ('Comment', w.LPWSTR), ('LastWritten', w.FILETIME),
                ('CredentialBlobSize', w.DWORD), ('CredentialBlob', ct.c_void_p),
                ('Persist', w.DWORD), ('AttributeCount', w.DWORD),
                ('Attributes', ct.c_void_p), ('TargetAlias', w.LPWSTR),
                ('UserName', w.LPWSTR)]

        data = token.encode('utf-8')
        if not 0 < len(data) <= 2560:
            raise CredentialError('Invalid credential size.')
        blob = ct.create_string_buffer(data)
        entry = Credential(Type=self.api.CRED_TYPE_GENERIC, TargetName=self.target,
                           CredentialBlobSize=len(data), CredentialBlob=ct.addressof(blob),
                           Persist=self.api.CRED_PERSIST_LOCAL_MACHINE, UserName=ACCOUNT)
        write = ct.WinDLL('Advapi32.dll', use_last_error=True).CredWriteW
        write.argtypes = [ct.POINTER(Credential), w.DWORD]
        write.restype = w.BOOL
        if not write(ct.byref(entry), 0):
            raise ct.WinError(ct.get_last_error())

    def delete(self):
        try:
            self.api.CredDelete(self.target, self.api.CRED_TYPE_GENERIC, 0)
        except self.error as exc:
            if exc.winerror != 1168:
                raise


class MacVault:
    def __init__(self, target=SERVICE):
        from keyring.backends.macOS import Keyring
        self.keychain = Keyring()
        self.target = target

    def read(self):
        return self.keychain.get_password(self.target, ACCOUNT)

    def write(self, token):
        self.keychain.set_password(self.target, ACCOUNT, token)

    def delete(self):
        if self.read() is not None:
            self.keychain.delete_password(self.target, ACCOUNT)


def native_vault(target=SERVICE):
    if sys.platform == 'win32':
        return WindowsVault(target)
    if sys.platform == 'darwin':
        return MacVault(target)
    raise CredentialError('Credential storage requires Windows or macOS.')


def decrypt_legacy(path):
    import win32crypt
    return win32crypt.CryptUnprotectData(path.read_bytes(), None, None, None, 1)[1].decode()


class Credentials:
    def __init__(self, legacy=None, factory=native_vault):
        self.legacy = legacy
        self.factory = factory
        self.available = False
        self.warning = ''

    def initialize(self):
        self.warning = ''
        try:
            token = self.factory().read()
            self.available = bool(token)
            if self.legacy and self.legacy.exists():
                old = decrypt_legacy(self.legacy)
                if token and token != old:
                    self.warning = 'Saved credentials differ. Using Credential Manager. Test and save your preferred token in Settings.'
                    return
                self.save(old)
        except Exception:
            self.warning = 'Could not initialize secure storage. Check your OS credential store and test the connection in Settings.'
            if self.legacy and self.legacy.exists():
                self.available = True

    def read(self):
        try:
            token = self.factory().read()
            if token:
                return token
        except Exception:
            if not (self.legacy and self.legacy.exists()):
                raise CredentialError('Unlock your operating system credential store and retry.') from None
        if self.legacy and self.legacy.exists():
            try:
                return decrypt_legacy(self.legacy)
            except Exception:
                raise CredentialError('Unable to read the existing Windows credential.') from None
        return None

    def save(self, token):
        try:
            vault = self.factory()
            vault.write(token)
            if vault.read() != token:
                raise CredentialError()
            self.available = True
            if self.legacy:
                self.legacy.unlink(missing_ok=True)
            self.warning = ''
        except Exception:
            raise CredentialError('Could not verify secure storage. Check credential permissions and token size.') from None

    def delete(self):
        try:
            self.factory().delete()
            if self.legacy:
                self.legacy.unlink(missing_ok=True)
                self.legacy.with_suffix('.tmp').unlink(missing_ok=True)
            self.available = False
            self.warning = ''
        except Exception:
            raise CredentialError('Could not clear credentials. Check OS credential permissions.') from None


def credentials():
    return Credentials(data_dir() / 'token.dpapi' if sys.platform == 'win32' else None)


def open_dashboard(url):
    threading.Thread(target=webbrowser.open, args=(url,), daemon=True).start()

