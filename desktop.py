"""Operating system boundaries for POD Sentinel. No store access at import time."""
import os
from pathlib import Path
import sys
import threading
import webbrowser

RESOURCES = Path(__file__).resolve().parent
SERVICE = 'POD Sentinel/Printify'
ACCOUNT = 'personal-access-token'


def startup_command():
    if getattr(sys,'frozen',False):
        return f'"{sys.executable}" --background'
    pythonw=Path(sys.executable).with_name('pythonw.exe')
    return f'"{pythonw}" "{RESOURCES / "launch.py"}" --background'


def windows_startup(enabled=None):
    """Read or change this user's sign-in entry, independently of snapshots."""
    if sys.platform!='win32':
        return None
    import winreg
    path=r'Software\Microsoft\Windows\CurrentVersion\Run'
    name='POD Sentinel'
    command=startup_command()
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,path) as key:
            current=winreg.QueryValueEx(key,name)[0]
    except FileNotFoundError:
        current=None
    if enabled is None or enabled==(current==command):
        return current==command
    if enabled and len(command)>260:
        raise OSError('Startup command too long')
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER,path,0,winreg.KEY_SET_VALUE) as key:
        if enabled:
            winreg.SetValueEx(key,name,0,winreg.REG_SZ,command)
        else:
            winreg.DeleteValue(key,name)
    return enabled


def background_start():
    if sys.platform=='win32' and getattr(sys,'frozen',False):
        import ctypes
        ctypes.windll.kernel32.FreeConsole()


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


def open_dashboard(url, *, wait=False):
    if wait:
        # A second launcher exits as soon as the browser handoff completes.
        return webbrowser.open(url)
    threading.Thread(target=webbrowser.open, args=(url,), daemon=True).start()


def notify_urgent(count,tray=None):
    message=('1 order has' if count==1 else f'{count} orders have')+' new urgent issues. Open the dashboard to review.'
    return send_notification(message,tray)


def notify_followups(count,tray=None):
    message=('1 follow-up is' if count==1 else f'{count} follow-ups are')+' due. Open Follow-Up Manager to review.'
    return send_notification(message,tray,'#followups')


def send_notification(message,tray,fragment=''):
    if sys.platform=='win32' and tray:
        return tray.notify(message,fragment)
    elif sys.platform=='darwin':
        import subprocess
        script='on run argv\n display notification (item 1 of argv) with title "POD Sentinel"\nend run'
        try:
            subprocess.run(['/usr/bin/osascript','-e',script,message],timeout=5,
                           stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,check=True)
            return True
        except (OSError,subprocess.SubprocessError):
            return False
    return False


class WindowsTray:
    """Own the notification icon and its hidden window on one message thread."""
    def __init__(self,url,request_exit):
        self.url=url
        self.notification_url=url
        self.request_exit=request_exit
        self.hwnd=None
        self.stop=threading.Event()
        self.thread=threading.Thread(target=self.run,name='POD Sentinel tray',daemon=True)
        self.thread.start()

    def notify(self,message,fragment=''):
        import win32gui as gui
        if self.hwnd and not self.stop.is_set():
            try:
                gui.Shell_NotifyIcon(gui.NIM_MODIFY,(self.hwnd,1,gui.NIF_INFO,0,0,'',
                                     message,10000,'POD Sentinel',gui.NIIF_INFO if fragment else gui.NIIF_WARNING))
                self.notification_url=self.url+fragment
                return True
            except gui.error:
                pass
        return False

    def close(self):
        self.stop.set()
        self.thread.join(timeout=2)

    def run(self):
        import win32api as api, win32con as con, win32gui as gui
        callback=con.WM_APP+1
        balloon_click=con.WM_USER+5  # NIN_BALLOONUSERCLICK
        restart=gui.RegisterWindowMessage('TaskbarCreated')
        added=False
        def show_icon(hwnd):
            nonlocal added
            flags=gui.NIF_ICON|gui.NIF_MESSAGE|gui.NIF_TIP
            try:
                gui.Shell_NotifyIcon(gui.NIM_ADD,(hwnd,1,flags,callback,icon,'POD Sentinel is running'))
                added=True
                self.hwnd=hwnd
            except gui.error:
                added=False  # Explorer may still be starting.

        def handle(hwnd,msg,wparam,lparam):
            if msg==restart:
                show_icon(hwnd)
            elif msg==callback and lparam in (con.WM_LBUTTONUP,balloon_click):
                open_dashboard(self.notification_url if lparam==balloon_click else self.url)
            elif msg==callback and lparam==con.WM_RBUTTONUP:
                menu=gui.CreatePopupMenu()
                try:
                    gui.AppendMenu(menu,con.MF_STRING,1,'Open dashboard')
                    gui.AppendMenu(menu,con.MF_SEPARATOR,0,'')
                    gui.AppendMenu(menu,con.MF_STRING,2,'Exit POD Sentinel…')
                    gui.SetForegroundWindow(hwnd)
                    x,y=gui.GetCursorPos()
                    choice=gui.TrackPopupMenu(menu,con.TPM_RETURNCMD|con.TPM_RIGHTBUTTON,x,y,0,hwnd,None)
                    gui.PostMessage(hwnd,con.WM_NULL,0,0)
                finally:
                    gui.DestroyMenu(menu)
                if choice==1:
                    open_dashboard(self.url)
                elif choice==2:
                    answer=gui.MessageBox(hwnd,'To keep POD Sentinel running in the background and continue receiving notifications, close only the browser window.',
                        'Exit POD Sentinel?',con.MB_OKCANCEL|con.MB_DEFBUTTON2|con.MB_ICONQUESTION)
                    if answer==con.IDOK:
                        self.request_exit()
            elif msg==con.WM_CLOSE:
                self.stop.set()
            else:
                return gui.DefWindowProc(hwnd,msg,wparam,lparam)
            return 0

        wc=gui.WNDCLASS()
        wc.hInstance=gui.GetModuleHandle(None)
        wc.lpszClassName='PODSentinelTray'
        wc.lpfnWndProc=handle
        hwnd=icon=atom=None
        try:
            icon=gui.LoadImage(0,str(RESOURCES/'assets'/'POD-Sentinel.ico'),con.IMAGE_ICON,
                api.GetSystemMetrics(con.SM_CXSMICON),api.GetSystemMetrics(con.SM_CYSMICON),con.LR_LOADFROMFILE)
            atom=gui.RegisterClass(wc)
            hwnd=gui.CreateWindow(atom,'POD Sentinel',0,0,0,0,0,0,0,wc.hInstance,None)
            show_icon(hwnd)
            while not self.stop.wait(0.08 if added else 2):
                if gui.PumpWaitingMessages():
                    break
                if not added:
                    show_icon(hwnd)
        finally:
            self.hwnd=None
            if hwnd:
                if added:
                    try:
                        gui.Shell_NotifyIcon(gui.NIM_DELETE,(hwnd,1))
                    except gui.error:
                        pass  # Explorer already exited.
                gui.DestroyWindow(hwnd)
            if atom:
                gui.UnregisterClass(wc.lpszClassName,wc.hInstance)
            if icon:
                gui.DestroyIcon(icon)


def start_tray(url,request_exit):
    if sys.platform=='win32':
        return WindowsTray(url,request_exit)


def startup_error():
    if sys.platform=='win32' and sys.stderr is None:
        import ctypes
        ctypes.windll.user32.MessageBoxW(None,
            'Could not open POD Sentinel. Check that port 8765 is available. '
            'For diagnostics, run .venv\\Scripts\\python.exe launch.py from the project folder.',
            'POD Sentinel',0x10)

