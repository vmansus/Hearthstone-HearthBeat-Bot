import unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import Mock,patch
from src.client_session_tools import ClientSessionTools
class SessionReconnectTests(unittest.TestCase):
 def test_rpc_error_discards_detached_session_for_next_attempt(self):
  executable=Path('Hearthstone.exe').resolve();r=ClientSessionTools(123,str(executable),'unused.dll')
  script=Mock();script.exports_sync.snapshot.side_effect=RuntimeError('RPC disconnected');session=Mock();r.script=script;r.session=session
  with patch('psutil.Process',return_value=NS(exe=lambda:str(executable))):
   with self.assertRaisesRegex(RuntimeError,'RPC disconnected'):r.execute()
  session.detach.assert_called_once();self.assertIsNone(r.session);self.assertIsNone(r.script)
