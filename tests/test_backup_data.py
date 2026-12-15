import tempfile
import unittest
from pathlib import Path

from cryptography.fernet import InvalidToken
import numpy as np
from lockapp.core import Store
from scripts.backup_data import backup, restore


class BackupTests(unittest.TestCase):
    def test_roundtrip_and_wrong_password(self):
        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            store = Store(root / "source")
            v = np.zeros(128, dtype=np.float32)
            v[0] = 1
            ident = store.add_person("Pessoa Teste", v)
            store.set_password("Senha administrativa 123")
            archive = root / "backup.enc"
            backup(store.folder, archive, "Senha de backup 123")
            self.assertNotIn(b"Pessoa Teste", archive.read_bytes())
            with self.assertRaises(InvalidToken):
                restore(archive, root / "wrong", "Senha incorreta 123")
            self.assertFalse((root / "wrong").exists())
            restore(archive, root / "restored", "Senha de backup 123")
            restored = Store(root / "restored")
            try:
                self.assertEqual(restored.templates()[0][0], ident)
                self.assertTrue(restored.verify_password("Senha administrativa 123"))
                self.assertNotEqual(store.session_key, restored.session_key)
                with self.assertRaises(FileExistsError):
                    restore(archive, root / "restored", "Senha de backup 123")
            finally:
                restored.db.close()
                store.db.close()
