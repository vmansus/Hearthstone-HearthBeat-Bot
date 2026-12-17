import ast,unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import Mock
class ClientExitTests(unittest.TestCase):
 def test_dead_bound_client_waits_without_input_or_recommendation_retry(self):
  tree=ast.parse((Path(__file__).parents[1]/'FSM_action.py').read_text(encoding='utf8'))
  fn=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=='run_automatic_battle_step')
  refresh=Mock();tick=Mock();report=Mock();sleeper=Mock()
  ns=dict(get_screen=NS(get_bound_client=lambda:NS(is_alive=lambda:False)),refresh_snapshot=refresh,_tick_match_features=tick,_report_automation_diagnostic=report,time=sleeper)
  exec(compile(ast.Module(body=[fn],type_ignores=[]),'FSM_action.py','exec'),ns)
  self.assertIsNone(ns['run_automatic_battle_step']())
  refresh.assert_not_called();tick.assert_not_called();report.assert_called_once();sleeper.sleep.assert_called_once()
