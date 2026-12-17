import ast,json,tempfile,time,unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import Mock,patch
from src.box_component_data import BoxComponentCapture,BoxDataUnavailable

class RecommendationOutageTests(unittest.TestCase):
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
  self.path=Path(self.temp.name)/'packet.json'
  self.match=NS(session_id='session',match_id='current',phase='player_turn',option_id=10)
  self.capture=BoxComponentCapture(self.path,123,self.temp.name,lambda:'window')
  self.capture.matches=NS(snapshot=lambda:self.match)
 def write(self,match='current',action='end_turn'):
  self.path.write_text(json.dumps(dict(game_pid=123,match_id=match,received_at=time.time(),sequence=1,payload=dict(status=2,optionId=10,choiceId=-1,data=[dict(actionName=action,card=[])]))),encoding='utf8')
 def finish(self):self.match.phase='finished';return self.capture.missing_gameplay_recommendations_at_end()
 def test_old_packet_records_missing_gameplay_coverage(self):
  self.write('previous')
  with self.assertRaisesRegex(BoxDataUnavailable,'match_mismatch'):self.capture.capture()
  self.assertTrue(self.finish())
 def test_missing_packet_also_records_the_active_match(self):
  with self.assertRaises(BoxDataUnavailable):self.capture.capture()
  self.assertTrue(self.finish())
 def test_real_current_gameplay_recommendation_allows_continuation(self):
  self.write();self.capture.capture();self.assertFalse(self.finish())
 def test_mulligan_recommendation_alone_is_not_gameplay_coverage(self):
  self.match.phase='mulligan';self.write(action='replace');self.capture.capture()
  self.assertTrue(self.finish())
 def test_starting_on_an_old_result_screen_does_not_stop_a_new_worker(self):
  self.assertFalse(self.finish())
 def test_session_identity_prevents_reused_match_id_from_passing(self):
  self.write();self.capture.capture();self.match.session_id='new-session'
  self.write('previous')
  with self.assertRaises(BoxDataUnavailable):self.capture.capture()
  self.assertTrue(self.finish())
 def start_missing(self):
  with patch('src.box_component_data.time.monotonic',return_value=100):
   with self.assertRaises(BoxDataUnavailable):self.capture.capture()
 def test_missing_concession_waits_fifteen_seconds(self):
  self.start_missing()
  with patch('src.box_component_data.time.monotonic',return_value=114.9):
   self.assertFalse(self.capture.missing_gameplay_concession_due())
  with patch('src.box_component_data.time.monotonic',return_value=115):
   self.assertTrue(self.capture.missing_gameplay_concession_due())
 def test_opponent_mulligan_finished_and_next_turn_cannot_use_old_timer(self):
  self.start_missing()
  with patch('src.box_component_data.time.monotonic',return_value=120):
   for phase in ('opponent_turn','mulligan','finished'):
    self.match.phase=phase;self.assertFalse(self.capture.missing_gameplay_concession_due())
   self.match.phase='player_turn';self.match.turn=3
   self.assertFalse(self.capture.missing_gameplay_concession_due())
 def test_a_valid_recommendation_cancels_missing_concession_for_this_match(self):
  self.start_missing();self.write();self.capture.capture()
  self.path.unlink();self.start_missing()
  with patch('src.box_component_data.time.monotonic',return_value=120):
   self.assertFalse(self.capture.missing_gameplay_concession_due())

class MissingRecommendationPolicyTests(unittest.TestCase):
 def setUp(self):
  import FSM_action as fsm
  from src.auto_concede import AutoConcede
  from src.match_options import MatchOptions
  self.fsm=fsm;self.flow=AutoConcede();self.flow.bind(fsm.log_state.game_generation)
  self.capture=Mock(spec=BoxComponentCapture)
  self.capture.missing_gameplay_concession_due.return_value=True
  for name,value in dict(_auto_concede=self.flow,recommendation_capture=self.capture,
   winrate_future=None,winrate_monitor=None,start_emote_sent=True,
   recommendation_reader=NS(backend=None),
   _concede_receipts=NS(poll=lambda:NS(match_key='current',complete=False))).items():
   p=patch.object(fsm,name,value);p.start();self.addCleanup(p.stop)
  self.enter_context(patch.object(fsm,'_current_match_options',return_value=MatchOptions(auto_concede_enabled=False)))
  self.enter_context(patch.object(fsm.click,'message_input',Mock()))
  self.ready=self.enter_context(patch.object(fsm.click,'client_action_ui_ready',return_value=True))
  self.action=self.enter_context(patch.object(fsm.click,'run_hearthstone_action',return_value=True))
 def enter_context(self,context):
  value=context.__enter__();self.addCleanup(context.__exit__,None,None,None);return value
 def tick(self,**kwargs):
  self.fsm._tick_match_features(NS(is_end=False,game_num_turns_in_play=4,is_my_turn=True,**kwargs))
 def test_missing_recommendation_concedes_without_winrate_feature(self):
  self.tick();self.assertEqual(self.flow.reason,'recommendation_missing')
  self.action.assert_called_once();self.assertTrue(self.flow.submitted)
 def test_animation_or_disabled_input_defers_concession(self):
  self.ready.return_value=False;self.tick()
  self.action.assert_not_called();self.assertFalse(self.flow.requested)
 def test_opponent_turn_never_requests_missing_recommendation_concession(self):
  self.fsm._tick_match_features(NS(is_end=False,game_num_turns_in_play=4,is_my_turn=False))
  self.action.assert_not_called();self.ready.assert_not_called()
 def test_finished_missing_recommendation_does_not_request_stop(self):
  with patch.object(self.fsm,'request_stop_after_game') as stop:
   self.fsm._tick_match_features(NS(is_end=True))
   stop.assert_not_called();self.action.assert_not_called()

class ErrorRecoveryNativeStateTests(unittest.TestCase):
 def setUp(self):
  path=Path(__file__).parents[1]/'FSM_action.py'
  fn=next(n for n in ast.parse(path.read_text(encoding='utf8')).body if isinstance(n,ast.FunctionDef) and n.name=='HandleErrorAction')
  self.screen=Mock();self.screen.test_hs_available.return_value=True;self.screen.get_state.return_value=8
  self.scope=dict(print_out=Mock(),get_screen=self.screen,click=NS(message_input=object()),time=Mock(),_report_automation_diagnostic=Mock(),manual_controller=Mock(),STATE_CHECK_INTERVAL=0,FSM_LEAVE_HS=0,FSM_MAIN_MENU=1,FSM_CHOOSING_HERO=5,FSM_MATCHING=6,FSM_CHOOSING_CARD=7,FSM_BATTLING=8,FSM_QUITTING_BATTLE=9,FSM_WAIT_MAIN_MENU=10,FSM_ERROR=-1)
  exec(compile(ast.Module(body=[fn],type_ignores=[]),str(path),'exec'),self.scope)
 def test_actual_deck_picker_cannot_reuse_last_game_loss(self):
  with patch('src.client_session_tools.bound_game_info',return_value=dict(scene='TOURNAMENT',finding_game=False)):
   self.assertEqual(self.scope['HandleErrorAction'](),5)
  self.screen.get_state.assert_not_called()
 def test_queue_remains_queue_instead_of_stale_battle(self):
  with patch('src.client_session_tools.bound_game_info',return_value=dict(scene='TOURNAMENT',finding_game=True)):
   self.assertEqual(self.scope['HandleErrorAction'](),6)
  self.screen.get_state.assert_not_called()
 def test_failed_native_query_does_not_promote_old_screenshot_to_battle(self):
  with patch('src.client_session_tools.bound_game_info',side_effect=RuntimeError('unavailable')):
   self.assertEqual(self.scope['HandleErrorAction'](),-1)
  self.screen.get_state.assert_not_called()
