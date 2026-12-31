import ast
from pathlib import Path
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock,patch


class NativeResultContinueTests(unittest.TestCase):
    def setUp(self):
        path=Path(__file__).resolve().parents[1]/'FSM_action.py'
        fn=next(n for n in ast.parse(path.read_text(encoding='utf8')).body if isinstance(n,ast.FunctionDef) and n.name=='QuittingBattle')
        self.screen=Mock();self.click=Mock()
        self.ns=dict(print_out=Mock(),refresh_snapshot=Mock(return_value=NS(is_end=True)),
            _tick_match_features=Mock(),time=Mock(),quitting_flag=False,stop_after_current_game=False,
            sys=Mock(),get_screen=self.screen,click=self.click,_report_automation_diagnostic=Mock(),statistics_service=Mock(),
            FSM_CHOOSING_HERO=5,FSM_MAIN_MENU=1,FSM_MATCHING=6,FSM_CHOOSING_CARD=7,FSM_BATTLING=8,
            FSM_LEAVE_HS=0,FSM_ERROR=-1,STATE_CHECK_INTERVAL=0,random=NS(random=lambda:0))
        exec(compile(ast.Module(body=[fn],type_ignores=[]),str(path),'exec'),self.ns)
        self.ns['time'].monotonic.return_value=0

    def test_continue_result_then_return_to_chooser_without_blind_clicks(self):
        replies=[dict(scene='GAMEPLAY',game_over=True,handled=True),dict(scene='TOURNAMENT',handled=False)]
        with patch('src.client_session_tools.continue_bound_result',side_effect=replies) as continuation:
            self.assertEqual(self.ns['QuittingBattle'](),5)
        self.assertEqual(continuation.call_count,2)
        self.click.run_hearthstone_action.assert_not_called()
        self.screen.get_state.assert_not_called()
        self.ns['statistics_service'].refresh_account_after_rewards.assert_called_once_with()

    def test_live_game_is_never_advanced_as_a_result_screen(self):
        for turn,expected in [(0,7),(3,8)]:
            self.ns['refresh_snapshot'].return_value=NS(is_end=False,game_num_turns_in_play=turn)
            with patch('src.client_session_tools.continue_bound_result') as continuation:
                self.assertEqual(self.ns['QuittingBattle'](),expected)
            continuation.assert_not_called()
        self.ns['statistics_service'].refresh_account_after_rewards.assert_not_called()

    def test_multiple_rewards_and_menu_animation_gap_are_drained_before_requeue(self):
        replies=[dict(scene='GAMEPLAY',reward_pending=True,reward_close_submitted=True),
                 dict(scene='TOURNAMENT',reward_pending=True),
                 dict(scene='TOURNAMENT',reward_pending=True,reward_close_submitted=True),
                 dict(scene='TOURNAMENT',reward_pending=True),dict(scene='TOURNAMENT')]
        with patch('src.client_session_tools.continue_bound_result',side_effect=replies) as continuation:
            self.assertEqual(self.ns['QuittingBattle'](),5)
        self.assertEqual(continuation.call_count,5)
        self.click.run_hearthstone_action.assert_not_called()
        self.ns['statistics_service'].refresh_account_after_rewards.assert_called_once_with()

    def test_completed_log_waits_for_result_ui_when_native_over_flag_clears(self):
        replies=[dict(scene='GAMEPLAY',game_over=False,handled=False),
                 dict(scene='GAMEPLAY',game_over=True,handled=True),
                 dict(scene='TOURNAMENT',handled=False)]
        with patch('src.client_session_tools.continue_bound_result',side_effect=replies) as continuation:
            self.assertEqual(self.ns['QuittingBattle'](),5)
        self.assertEqual(continuation.call_count,3)
        self.click.run_hearthstone_action.assert_not_called()

    def test_transient_native_failure_never_uses_fixed_clicks(self):
        with patch('src.client_session_tools.continue_bound_result',side_effect=[RuntimeError('busy'),dict(scene='TOURNAMENT')]):
            self.assertEqual(self.ns['QuittingBattle'](),5)
        self.click.run_hearthstone_action.assert_not_called()
        self.ns['_report_automation_diagnostic'].assert_called_once()

    def test_fatal_client_stops_instead_of_spinning_for_hours(self):
        self.ns['sys'].exit.side_effect=SystemExit(1)
        with patch('src.client_session_tools.continue_bound_result',return_value=dict(scene='FATAL_ERROR')) as continuation:
            with self.assertRaises(SystemExit):self.ns['QuittingBattle']()
        continuation.assert_called_once()
        self.click.run_hearthstone_action.assert_not_called()

    def test_stale_overlay_stops_requeue_without_timing_out(self):
        self.ns['sys'].exit.side_effect=SystemExit(0)
        with patch('src.client_session_tools.continue_bound_result',return_value=dict(scene='GAMEPLAY',stage='stale_game_dialog')):
            with self.assertRaises(SystemExit):
                self.ns['QuittingBattle']()
        self.ns['sys'].exit.assert_called_once_with(0)
        self.click.run_hearthstone_action.assert_not_called()

    def test_unchanged_result_timeout_stops_without_extra_input(self):
        self.ns['sys'].exit.side_effect=SystemExit(1)
        with patch('src.client_session_tools.continue_bound_result',return_value=dict(scene='GAMEPLAY',game_over=True,result_timed_out=True)):
            with self.assertRaises(SystemExit):self.ns['QuittingBattle']()
        self.click.run_hearthstone_action.assert_not_called()

    def test_permanent_result_rpc_failure_is_bounded(self):
        self.ns['sys'].exit.side_effect=SystemExit(1)
        self.ns['time'].monotonic.side_effect=[0,0,91]
        with patch('src.client_session_tools.continue_bound_result',side_effect=RuntimeError('RPC disconnected')) as continuation:
            with self.assertRaises(SystemExit):self.ns['QuittingBattle']()
        self.assertEqual(continuation.call_count,2)
        self.click.run_hearthstone_action.assert_not_called()
