import unittest
from types import SimpleNamespace as NS
from unittest.mock import Mock,patch
import desktop_app
class FatalClientStartupTests(unittest.TestCase):
 def test_fatal_client_does_not_start_collector_or_battle_loop(self):
  health=Mock();health.execute.return_value={'scene':'FATAL_ERROR'}
  with patch('get_screen.bind_game_client',return_value=NS(pid=12,executable='game')),patch('src.client_session_tools.ClientSessionTools',return_value=health),patch('main.run_foreground') as run,patch('desktop_app.subprocess.Popen') as spawn:
   self.assertEqual(desktop_app._bot_process('native',12,'game','deck'),1)
  run.assert_not_called();spawn.assert_not_called();health.close.assert_called_once()
