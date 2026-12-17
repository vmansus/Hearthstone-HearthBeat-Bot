import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from src.box_component_collector import resolve_box_process

def process(pid,name='HSAng.exe',exe='C:/box/HSAng.exe'):
    return SimpleNamespace(pid=pid,info={'name':name},exe=lambda:exe)

class BoxReconnectTests(unittest.TestCase):
    def test_restarted_box_replaces_dead_preferred_pid(self):
        with patch('psutil.process_iter',return_value=[process(20)]):
            self.assertEqual(resolve_box_process(10)[0],20)
    def test_reused_pid_with_another_name_is_not_accepted(self):
        with patch('psutil.process_iter',return_value=[process(10,'Other.exe')]):
            with self.assertRaises(RuntimeError):resolve_box_process(10)
    def test_multiple_boxes_require_unambiguous_binding(self):
        with patch('psutil.process_iter',return_value=[process(10),process(20)]):
            with self.assertRaises(RuntimeError):resolve_box_process(10)
    def test_reconnect_preserves_executable_binding(self):
        with patch('psutil.process_iter',return_value=[process(20,exe='C:/other/HSAng.exe')]):
            with self.assertRaises(RuntimeError):resolve_box_process(10,Path('C:/box/HSAng.exe'))
