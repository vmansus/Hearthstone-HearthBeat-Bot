from pathlib import Path
from queue import Empty,Queue
from io import StringIO
import unittest
from unittest.mock import Mock,patch

from src.native_message_input import NativeMessageInput
from src.window_geometry import WindowUnavailable


class NativeInputRecoveryTests(unittest.TestCase):
    def make_bridge(self,warm=True):
        bridge=NativeMessageInput(Path('native'))
        bridge._startup_completed=warm
        bridge.worker=Mock(pid=123)
        bridge.responses=Mock()
        return bridge

    def test_established_input_does_not_wait_35_seconds_or_repeat_unknown_click(self):
        bridge=self.make_bridge();bridge.responses.get.side_effect=Empty
        with patch.object(bridge,'_start_worker',return_value=False),patch.object(bridge,'_close_worker',return_value=-1) as close:
            with self.assertRaisesRegex(WindowUnavailable,'5 秒'):
                bridge.click(1,(100,200),'left')
            bridge.responses.get.assert_called_once_with(timeout=5)
            bridge.worker.stdin.write.assert_called_once()
            close.assert_called_once()

    def test_initial_connection_and_recovery_have_separate_budgets(self):
        for warm,timeout in ((False,35),(True,8)):
            bridge=self.make_bridge(warm);bridge.responses.get.return_value={'ok':True}
            with patch.object(bridge,'_start_worker',return_value=True):
                bridge.click(1,(100,200),'left')
            bridge.responses.get.assert_called_once_with(timeout=timeout)
            self.assertTrue(bridge._startup_completed)

    def test_crash_exit_code_is_preserved(self):
        bridge=self.make_bridge();bridge.responses.get.return_value={'ok':False,'error':'worker_exited'}
        with patch.object(bridge,'_start_worker',return_value=False),patch.object(bridge,'_close_worker',return_value=-1073741819):
            with self.assertRaisesRegex(WindowUnavailable,'-1073741819'):
                bridge.click(1,(100,200),'left')

    def test_old_reader_exit_does_not_poison_new_workers_queue(self):
        bridge=self.make_bridge();old_queue=Queue();new_queue=Queue();bridge.responses=new_queue
        bridge._read_responses(StringIO(''),old_queue)
        self.assertEqual(old_queue.get_nowait()['error'],'worker_exited')
        self.assertTrue(new_queue.empty())
