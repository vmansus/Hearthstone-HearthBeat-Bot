import unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import Mock,patch
from src.desktop_handoff import running_controller,show_controller


class DesktopHandoffTests(unittest.TestCase):
 def test_only_bound_bot_owner_is_returned_not_collector(self):
  other=NS(info=dict(name='EmberArkWorker.exe',cmdline=['worker','--box-collector','1','42'],ppid=12))
  matching=NS(info=dict(name='EmberArkWorker.exe',cmdline=['worker','--bot','native','42',str(Path('game.exe').resolve()),'deck'],ppid=13))
  parent=Mock(pid=13);parent.name.return_value='EmberArk.exe'
  with patch('src.desktop_handoff.psutil.process_iter',return_value=[other,matching]),patch('src.desktop_handoff.psutil.Process',return_value=parent):
   self.assertEqual(running_controller('game.exe'),13)
   self.assertIsNone(running_controller('different.exe'))
 def test_show_never_activates_or_moves_system_mouse(self):
  with patch('win32gui.EnumWindows',side_effect=lambda fn,arg:[fn(x,arg) for x in (1,2)]), \
       patch('win32process.GetWindowThreadProcessId',side_effect=lambda hwnd:(0,13 if hwnd==2 else 99)), \
       patch('win32gui.GetWindowText',return_value='烬舟 EmberArk · 对局工作台'), \
       patch('win32gui.ShowWindow') as show,patch('win32gui.SetForegroundWindow') as activate:
   self.assertTrue(show_controller(13))
   show.assert_called_once_with(2,4);activate.assert_not_called()
