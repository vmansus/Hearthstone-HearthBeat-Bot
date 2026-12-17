import ast,unittest
from pathlib import Path
from unittest.mock import Mock
from log_state import LogState,GameEntity,PlayerEntity
from strategy import StrategyState
class PartialSnapshotTests(unittest.TestCase):
 def setUp(self):
  self.state=LogState();self.state.set_game_entity('1',GameEntity())
  node=next(n for n in ast.parse(Path('FSM_action.py').read_text(encoding='utf8')).body if isinstance(n,ast.FunctionDef) and n.name=='refresh_snapshot')
  self.ns=dict(update_log_state=Mock(return_value=True),log_state=self.state,_snapshot_cache_key=None,_snapshot_cache=None,StrategyState=StrategyState)
  exec(compile(ast.Module(body=[node],type_ignores=[]),'<snapshot>','exec'),self.ns)
 def complete(self):
  self.state.add_player_entity('2','1',PlayerEntity());self.state.add_player_entity('3','2',PlayerEntity());self.state.my_player_id='1';self.state.oppo_player_id='2'
 def test_empty_new_game_does_not_claim_completion_or_build_snapshot(self):
  self.state.flush();self.assertFalse(self.state.is_end);self.assertFalse(self.state.snapshot_ready)
  self.assertIsNone(self.ns['refresh_snapshot']())
 def test_new_game_header_before_player_ids_waits_without_keyerror(self):
  self.assertFalse(self.state.snapshot_ready);self.assertIsNone(self.ns['refresh_snapshot']())
  self.complete();self.assertTrue(self.state.snapshot_ready);self.assertIsInstance(self.ns['refresh_snapshot'](),StrategyState)
 def test_player_mapping_without_actual_player_entity_is_not_ready(self):
  self.complete();del self.state.entity_dict['3'];self.assertIsNone(self.ns['refresh_snapshot']())
 def test_next_partial_game_never_returns_previous_game_snapshot(self):
  self.complete();first=self.ns['refresh_snapshot']();self.state.flush();self.state.set_game_entity('1',GameEntity())
  self.assertIsNone(self.ns['refresh_snapshot']());self.complete();second=self.ns['refresh_snapshot']();self.assertIsNot(first,second)
 def test_mulligan_waits_for_player_identity_without_entering_error(self):
  node=next(n for n in ast.parse(Path('FSM_action.py').read_text(encoding='utf8')).body if isinstance(n,ast.FunctionDef) and n.name=='ChoosingCardAction')
  ns=dict(print_out=Mock(),refresh_snapshot=Mock(return_value=None),_report_automation_diagnostic=Mock(),time=Mock(),FSM_CHOOSING_CARD=7)
  exec(compile(ast.Module(body=[node],type_ignores=[]),'<mulligan>','exec'),ns)
  self.assertEqual(ns['ChoosingCardAction'](),7);ns['time'].sleep.assert_called_once_with(.1)
