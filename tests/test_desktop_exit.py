"""Exercise the real desktop event loop without starting a worker or Tk."""
import io
import queue
import unittest
from unittest.mock import Mock

from desktop_app import DesktopApp


class DesktopExitTests(unittest.TestCase):
    def setUp(self):
        app = self.app = DesktopApp.__new__(DesktopApp)
        app.events = queue.Queue()
        app.process = self.worker = Mock()
        self.worker.stdout = io.StringIO("automation_exit:SystemExit:0\n")
        self.worker.poll.return_value = None
        app._worker_job = self.job = Mock()
        app._append = Mock()
        app._tick_recovery = Mock()
        app.updates = Mock()
        app.root = Mock()
        app.status = Mock()
        app.after_button = Mock()
        app._stop_after_game()
        app.status.set.reset_mock()
        app._set_buttons = Mock()
        app.stop_requested_at = None
        app.closing = app.stop_for_schedule = False

    def test_eof_before_exit_does_not_kill_worker_or_report_failure(self):
        app = self.app
        app._read_output(self.worker)
        app._poll()
        self.assertIs(app.process, self.worker)
        self.job.close.assert_not_called()
        app.updates.worker_exited.assert_not_called()
        app.status.set.assert_not_called()
        app._set_buttons.assert_not_called()
        self.worker.poll.return_value = 0
        app._poll()
        app._poll()
        self.job.close.assert_called_once()
        app.updates.worker_exited.assert_called_once_with(0)
        app.status.set.assert_called_once_with("本局结束，已停止")
        app._append.assert_called_with("自动对战进程已退出（代码 0）。")
        self.assertIsNone(app.process)

    def test_early_or_stale_events_and_real_failure(self):
        app = self.app
        app.events.put(("exit", Mock()))
        app.events.put(("exit", self.worker))
        app._poll()
        self.job.close.assert_not_called()
        self.worker.poll.return_value = 1
        app._poll()
        app.updates.worker_exited.assert_called_once_with(1)
        app.status.set.assert_called_once_with("异常退出")

    def test_unconfirmed_input_remains_paused(self):
        self.worker.poll.return_value = 3
        self.app._poll()
        self.app.status.set.assert_called_with("操作回执未确认，已暂停")

    def test_ordinary_exit_without_eof(self):
        self.app.applied_schedule_enabled = self.app.launch_pending = False
        self.app.schedule_running_key = None
        self.app.stop_button = Mock()
        self.app._stop_now()
        self.app.status.set.reset_mock()
        self.worker.poll.return_value = 0
        self.app._poll()
        self.app.status.set.assert_called_once_with("已停止")
