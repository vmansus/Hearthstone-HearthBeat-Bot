import unittest
from unittest.mock import patch
from frida import RPCException


class FsmRpcTimeoutTests(unittest.TestCase):
 def test_queue_timeout_enters_state_detection_without_replaying_input(self):
  import FSM_action as fsm
  with patch.object(fsm,'ChoosingHeroAction',side_effect=RPCException('Error: ui_main_thread_timeout')) as action, \
       patch.object(fsm,'_report_automation_diagnostic'),patch.object(fsm.time,'sleep'):
   self.assertEqual(fsm.FSM_dispatch(fsm.FSM_CHOOSING_HERO),fsm.FSM_ERROR)
   action.assert_called_once()
 def test_unknown_rpc_error_is_not_silenced(self):
  import FSM_action as fsm
  with patch.object(fsm,'ChoosingHeroAction',side_effect=RPCException('Error: unexpected_failure')):
   with self.assertRaisesRegex(RPCException,'unexpected_failure'):
    fsm.FSM_dispatch(fsm.FSM_CHOOSING_HERO)
 def test_timeout_recovery_observes_existing_queue_before_choosing_deck(self):
  import FSM_action as fsm
  with patch.object(fsm,'print_out'),patch.object(fsm.get_screen,'test_hs_available',return_value=True), \
       patch.object(fsm.click,'message_input',object()),patch.object(fsm,'ChoosingHeroAction') as action, \
       patch('src.client_session_tools.bound_game_info',return_value=dict(scene='TOURNAMENT',finding_game=True)):
   self.assertEqual(fsm.HandleErrorAction(),fsm.FSM_MATCHING)
   action.assert_not_called()
 def test_failed_recovery_read_defers_without_replaying_start(self):
  import FSM_action as fsm
  with patch.object(fsm,'print_out'),patch.object(fsm.get_screen,'test_hs_available',return_value=True), \
       patch.object(fsm.click,'message_input',object()),patch.object(fsm,'ChoosingHeroAction') as action, \
       patch.object(fsm,'_report_automation_diagnostic'),patch.object(fsm.time,'sleep'), \
       patch('src.client_session_tools.bound_game_info',side_effect=RPCException('ui_main_thread_timeout')):
   self.assertEqual(fsm.HandleErrorAction(),fsm.FSM_ERROR)
   action.assert_not_called()
