import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4

import desktop


class MemoryVault:
    token = None

    def read(self):
        return self.token

    def write(self, token):
        self.token = token

    def delete(self):
        self.token = None


class DesktopTests(unittest.TestCase):
    def test_windows_startup_preference(self):
        from unittest.mock import MagicMock
        registry=MagicMock()
        registry.QueryValueEx.side_effect=FileNotFoundError
        with patch.dict(sys.modules,winreg=registry),patch.object(sys,'platform','win32'):
            self.assertFalse(desktop.windows_startup())
            registry.SetValueEx.assert_not_called()
            desktop.windows_startup(True)
            cmd=registry.SetValueEx.call_args.args[-1]
            self.assertIn('pythonw.exe"',cmd)
            self.assertTrue(cmd.endswith('launch.py" --background'))
            registry.QueryValueEx.side_effect=None
            registry.QueryValueEx.return_value=(cmd,registry.REG_SZ)
            self.assertTrue(desktop.windows_startup())
            desktop.windows_startup(False)
            registry.DeleteValue.assert_called_once()
            with patch.object(sys,'frozen',True,create=True):
                self.assertEqual(desktop.startup_command(),f'"{sys.executable}" --background')

    def test_background_start(self):
        import asyncio
        import launch
        from fastapi import FastAPI
        site=FastAPI()
        with patch.object(launch,'app',site),patch.object(launch,'open_dashboard') as opened,patch.object(
                launch,'start_tray') as tray,patch.object(launch.uvicorn.Server,'startup'):
            server=launch.BrowserServer(launch.uvicorn.Config(site,log_config=None))
            server.background=True
            server.started=True
            asyncio.run(server.startup())
            tray.assert_called_once_with('http://127.0.0.1:8765/',server.request_exit)
            opened.assert_not_called()

    def test_relaunch_opens_only_sentinel(self):
        import threading
        import launch
        from fastapi import FastAPI
        from fastapi.responses import HTMLResponse

        site=FastAPI()
        page=(desktop.RESOURCES/'web/index.html').read_text(encoding='utf-8')

        @site.get('/')
        def index():
            return HTMLResponse(page)

        ready=threading.Event()
        with patch.object(launch,'app',site),patch.object(launch,'PORT',0),patch.object(launch,'start_tray') as tray,patch.object(
                launch,'open_dashboard',side_effect=lambda *a,**kw: ready.set() or True) as opened:
            worker=threading.Thread(target=launch.launch,daemon=True)
            worker.start()
            self.assertTrue(ready.wait(5))
            server=site.state.request_exit.__self__
            try:
                port=server.servers[0].sockets[0].getsockname()[1]
                with patch.object(launch,'PORT',port),patch.object(launch,'BrowserServer') as duplicate:
                    launch.launch(background=True)
                    opened.assert_called_once()
                    launch.launch()
                    opened.assert_called_with(f'http://127.0.0.1:{port}/',wait=True)
                    page='<title>Other service</title>'
                    self.assertFalse(launch.dashboard_running())
                    duplicate.assert_not_called()
            finally:
                site.state.request_exit()
                worker.join(5)
            self.assertFalse(worker.is_alive())
            tray.assert_called_once()
            tray.return_value.close.assert_called_once()

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.legacy = Path(tmp.name) / 'token.dpapi'
        self.legacy.write_bytes(b'fixture')
        self.vault = MemoryVault()
        self.store = desktop.Credentials(self.legacy, lambda: self.vault)

    def test_paths(self):
        with patch.object(sys, 'platform', 'darwin'):
            self.assertEqual(desktop.data_dir(), Path.home()/'Library'/'Application Support'/'POD Sentinel')
        with patch.object(sys, 'platform', 'win32'), patch.dict(os.environ, LOCALAPPDATA='local'):
            self.assertEqual(desktop.data_dir(), Path('local')/'POD Sentinel')

    @patch('desktop.decrypt_legacy', return_value='synthetic')
    def test_migrate_once(self, decrypt):
        self.store.initialize()
        self.store.initialize()
        decrypt.assert_called_once()
        self.assertFalse(self.legacy.exists())
        self.assertEqual(self.store.read(), 'synthetic')
        self.store.delete()
        self.assertIsNone(self.store.read())

    @patch('desktop.decrypt_legacy', return_value='synthetic')
    def test_failed_verification_retains_original(self, decrypt):
        with patch.object(self.vault, 'read', return_value=None):
            self.store.initialize()
            self.assertTrue(self.legacy.exists())
            self.assertEqual(self.store.read(), 'synthetic')
            self.assertTrue(self.store.warning)

    @patch('desktop.decrypt_legacy', return_value='older')
    def test_existing_vault_wins(self, decrypt):
        self.vault.token = 'current'
        self.store.initialize()
        self.assertEqual(self.store.read(), 'current')
        self.assertTrue(self.legacy.exists())

    @unittest.skipUnless(sys.platform=='darwin', 'macOS backend import')
    def test_mac_backend(self):
        self.assertIsInstance(desktop.native_vault(), desktop.MacVault)

    @unittest.skipUnless(os.getenv('POD_NATIVE_TEST')=='1', 'opt-in OS credential test')
    def test_native(self):
        target = 'POD Sentinel Test/' + uuid4().hex
        if sys.platform == 'win32':
            import win32crypt
            vault = desktop.WindowsVault(target)
            self.legacy.write_bytes(win32crypt.CryptProtectData(b'synthetic', None, None, None, None, 1))
            store = desktop.Credentials(self.legacy, lambda: vault)
        else:
            vault = desktop.MacVault(target)
            store = desktop.Credentials(factory=lambda: vault)
        self.assertIsNone(vault.read())
        self.addCleanup(vault.delete)
        if sys.platform == 'win32':
            store.initialize()
            self.assertFalse(self.legacy.exists())
        else:
            store.save('synthetic')
        self.assertEqual(store.read(), 'synthetic')
        store.save('x' * 1800)
        self.assertEqual(len(store.read()), 1800)
        store.delete()
        self.assertIsNone(vault.read())
