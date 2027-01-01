import ast,unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import Mock
from src.flow.recommendation_flow import RecommendationFlow
from src.recommendation_models import ActionKind
class OpponentObservationTests(unittest.TestCase):
 def test_authoritative_opponent_turn_clears_stale_end_turn_without_input(self):
  f=object.__new__(RecommendationFlow);f.pending_result=(NS(action=ActionKind.END_TURN),);f.pending_suboption=object();f.controller=Mock()
  f.observe_opponent_turn(NS(is_my_turn=False))
  self.assertIsNone(f.pending_result);self.assertIsNone(f.pending_suboption);f.controller.execute.assert_not_called()
 def test_player_turn_does_not_clear_unconfirmed_action(self):
  f=object.__new__(RecommendationFlow);pending=f.pending_result=object();f.observe_opponent_turn(NS(is_my_turn=True));self.assertIs(f.pending_result,pending)
 def test_fsm_opponent_path_reaches_observer_even_without_action_execution(self):
  tree=ast.parse((Path(__file__).parents[1]/'FSM_action.py').read_text(encoding='utf8'));fn=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=='run_automatic_battle_step')
  state=NS(is_my_turn=False,is_end=False);flow=Mock();ns=dict(telegram_enabled=True,_telegram_state=Mock(),click=NS(message_input=None),get_screen=NS(get_bound_client=lambda:None),refresh_snapshot=lambda:state,_tick_match_features=Mock(),_tick_natural_behavior=Mock(),concede_attempted_at=None,recommendation_flow=flow,_report_automation_diagnostic=Mock())
  ns.update(os=NS(environ={'HS_RECOMMENDATION_SOURCE':'hearthmagician'}),recommendation_capture=Mock())
  exec(compile(ast.Module(body=[fn],type_ignores=[]),'FSM_action.py','exec'),ns);ns['run_automatic_battle_step']();ns['_telegram_state'].assert_called_once_with(state);flow.observe_opponent_turn.assert_called_once_with(state);flow.run_player_turn_step.assert_not_called()
  ns['recommendation_capture'].observe_frame.assert_called_once_with(state)
