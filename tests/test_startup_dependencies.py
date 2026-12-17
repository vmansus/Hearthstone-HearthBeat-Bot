import unittest
from types import SimpleNamespace as NS
from unittest.mock import patch,Mock
from src.startup_dependencies import component_box_pid,StartupDependencyError
import desktop_app

class StartupDependencyTests(unittest.TestCase):
 def test_missing_box_gives_actionable_error(self):
  with patch('psutil.process_iter',return_value=[]):
   with self.assertRaisesRegex(StartupDependencyError,'未检测到炉石盒子'):component_box_pid()
 def test_multiple_boxes_do_not_bind_arbitrarily(self):
  boxes=[NS(pid=i,info={'name':'HSAng.exe'}) for i in (1,2)]
  with patch('psutil.process_iter',return_value=boxes):
   with self.assertRaisesRegex(StartupDependencyError,'2 个'):component_box_pid()
 def test_single_box_is_selected_among_other_processes(self):
  with patch('psutil.process_iter',return_value=[NS(pid=3,info={'name':'HSANG.EXE'}),NS(pid=4,info={'name':None})]):
   self.assertEqual(component_box_pid(),3)
 def test_gui_does_not_launch_worker_or_modal_when_box_missing(self):
  app=Mock(start_source='component')
  with patch('psutil.process_iter',return_value=[]),patch('desktop_app.subprocess.Popen') as spawn:
   desktop_app.DesktopApp._start_worker(app,NS(pid=12,executable='game'))
  spawn.assert_not_called();app.messagebox.showerror.assert_not_called()
  self.assertFalse(app.automation_requested);app.status.set.assert_called_with('等待炉石盒子')
