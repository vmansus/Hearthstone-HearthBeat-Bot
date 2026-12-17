import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from src.component_packet_store import PacketPublisher, read_packet


class PacketStoreTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.path = Path(self.directory.name) / 'packet.json'
        self.writer = PacketPublisher(self.path)

    def test_missing_packet_is_an_os_error_for_capture_waiting(self):
        with self.assertRaises(OSError):
            read_packet(self.path)

    def test_replace_while_reader_holds_old_snapshot_open(self):
        self.writer.publish({'sequence': 1})
        load = json.load

        def reading(stream):
            self.assertTrue(self.writer.publish({'sequence': 2}))
            return load(stream)

        with patch('src.component_packet_store.json.load', side_effect=reading):
            self.assertEqual(read_packet(self.path), {'sequence': 1})
        self.assertEqual(read_packet(self.path), {'sequence': 2})

    def test_locked_file_retries_without_losing_latest_packet(self):
        self.writer.publish({'sequence': 1})
        with patch('src.component_packet_store.replace_packet', side_effect=PermissionError(5, 'busy')):
            self.assertFalse(self.writer.publish({'sequence': 2}))
            self.assertFalse(self.writer.publish({'sequence': 3}))
        self.assertEqual(read_packet(self.path), {'sequence': 1})
        self.assertTrue(self.writer.flush())
        self.assertEqual(read_packet(self.path), {'sequence': 3})
        self.assertTrue(self.writer.flush())

    def test_replacefile_delete_failure_retains_packet_for_retry(self):
        self.writer.publish({'sequence': 1})
        error=OSError('cannot remove replaced file')
        error.winerror=1175
        with patch('src.component_packet_store.replace_packet',side_effect=error):
            self.assertFalse(self.writer.publish({'sequence': 2}))
        self.assertTrue(self.writer.flush())
        self.assertEqual(read_packet(self.path),{'sequence':2})


if __name__ == '__main__':
    unittest.main()
