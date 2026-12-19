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
