import unittest
from unittest.mock import Mock,patch
from pathlib import Path
from src.client_ui_reader import ClientUiReader

class ReaderRecoveryTests(unittest.TestCase):
    def test_rpc_failure_discards_connection_and_cache_without_repeating_input(self):
        reader=ClientUiReader(44,'C:/Games/Hearthstone.exe','reader.dll')
        session=reader.session=Mock();reader.script=Mock()
        reader.script.exports_sync.snapshot.side_effect=RuntimeError('ui_main_thread_timeout')
        reader.cached={'old':True}
        with patch('psutil.Process') as process:
            process.return_value.exe.return_value=str(reader.executable)
            with self.assertRaisesRegex(RuntimeError,'ui_main_thread_timeout'):reader.snapshot(0)
        session.detach.assert_called_once()
        self.assertIsNone(reader.session);self.assertIsNone(reader.script);self.assertIsNone(reader.cached)

    def test_explicit_close_invalidates_cached_old_choice(self):
        reader=ClientUiReader(44,'C:/Games/Hearthstone.exe','reader.dll')
        reader.cached={'choice':{'id':10}};reader.cached_at=1
        reader.close()
        self.assertIsNone(reader.cached);self.assertEqual(reader.cached_at,0)
