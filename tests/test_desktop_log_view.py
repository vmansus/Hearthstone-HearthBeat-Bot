import sys
import unittest
from collections import deque
from unittest.mock import Mock, patch

from desktop_app import DesktopApp
from src.log_policy import DISPLAY_LEVELS, LogFilter


@unittest.skipUnless(sys.platform == "win32", "Windows desktop")
class DesktopLogTests(unittest.TestCase):
    def setUp(self):
        import tkinter as tk

        root = tk.Tk()
        root.withdraw()
        self.addCleanup(root.destroy)
        self.app = app = DesktopApp.__new__(DesktopApp)
        app.log = tk.Text(root, state="disabled")
        app.log_level = tk.StringVar(root, "INFO")
        app._log_filter = LogFilter()
        app._log_history = {level: deque(maxlen=3) for level in DISPLAY_LEVELS}
        app._telegram_call = Mock()
        self.enterContext(patch("web_ui.load_config", return_value={}))
        self.save = self.enterContext(patch("web_ui.save_config"))

    def select(self, level):
        self.app.log_level.set(level)
        self.app._change_log_level()
        self.assertEqual(self.save.call_args.args[0]["log_level"], level)
        self.assertEqual(self.app.log["state"], "disabled")

    def lines(self):
        return self.app.log.get("1.0", "end-1c").splitlines()

    def test_refilter_and_append_without_replaying_events(self):
        append = self.app._append
        append("[DEBUG] hidden")
        append("@event:internal")
        append("普通运行日志")
        append("[WARN] warning")
        append("[ERROR] one")
        self.assertEqual(
            self.lines(), ["普通运行日志", "[WARN] warning", "[ERROR] one"]
        )
        self.select("ERROR")
        self.assertEqual(self.lines(), ["[ERROR] one"])
        append("[INFO] ordinary")
        append("[WARNING] next")
        self.assertEqual(self.lines(), ["[ERROR] one"])
        append("启动失败：two")
        self.assertEqual(self.lines(), ["[ERROR] one", "启动失败：two"])
        self.select("WARNING")
        self.assertEqual(
            self.lines(), ["[ERROR] one", "[WARNING] next", "启动失败：two"]
        )
        self.select("INFO")
        self.assertEqual(
            self.lines(), ["[INFO] ordinary", "[WARNING] next", "启动失败：two"]
        )
        self.assertEqual(self.app._telegram_call.call_count, 8)
        self.assertIn("error", self.app.log.tag_names("3.0"))

    def test_empty_history_traceback_and_eviction(self):
        append = self.app._append
        append("ordinary")
        self.select("ERROR")
        self.assertEqual(self.lines(), [])
        append("Traceback (most recent call last):")
        self.select("INFO")
        append("  File test.py")
        append("ValueError: bad")
        for _ in range(5):
            append("routine")
        self.select("ERROR")
        self.assertEqual(
            self.lines(),
            ["Traceback (most recent call last):", "  File test.py", "ValueError: bad"],
        )
        append("[ERROR] next")
        self.assertEqual(
            self.lines(), ["  File test.py", "ValueError: bad", "[ERROR] next"]
        )
