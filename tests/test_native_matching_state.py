import ast
from pathlib import Path
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock,patch


class NativeMatchingStateTests(unittest.TestCase):
    def setUp(self):
        path=Path(__file__).resolve().parents[1]/'FSM_action.py'
        fn=next(n for n in ast.parse(path.read_text(encoding='utf8')).body
                if isinstance(n,ast.FunctionDef) and n.name=='MatchingAction')
        self.screen=Mock();self.screen.get_state.return_value=5
        self.update=Mock(side_effect=[False,False,True])
        self.ns=dict(quitting_flag=False,stop_after_current_game=False,sys=Mock(),
            time=Mock(),random=NS(random=lambda:0),STATE_CHECK_INTERVAL=0,print_out=Mock(),
            update_log_state=self.update,log_state=NS(is_end=False),get_screen=self.screen,
            FSM_CHOOSING_CARD=7,FSM_CHOOSING_HERO=5,FSM_QUITTING_BATTLE=9,FSM_ERROR=-1,warn_print=Mock(),
            _report_automation_diagnostic=Mock())
        exec(compile(ast.Module(body=[fn],type_ignores=[]),str(path),'exec'),self.ns)

    def test_faded_chooser_cannot_interrupt_actual_queue(self):
        with patch('src.client_session_tools.bound_game_info',return_value=dict(scene='TOURNAMENT',finding_game=True)):
            self.assertEqual(self.ns['MatchingAction'](),7)
        self.screen.get_state.assert_not_called()

    def test_gameplay_scene_waits_for_new_power_log(self):
        with patch('src.client_session_tools.bound_game_info',return_value=dict(scene='GAMEPLAY',finding_game=False)):
            self.assertEqual(self.ns['MatchingAction'](),7)
        self.screen.get_state.assert_not_called()

    def test_transient_read_failure_never_falls_back_to_menu_clicks(self):
        self.update.side_effect=[False,True]
        with patch('src.client_session_tools.bound_game_info',side_effect=RuntimeError('temporarily unavailable')):
            self.assertEqual(self.ns['MatchingAction'](),7)
        self.screen.get_state.assert_not_called()
        self.ns['_report_automation_diagnostic'].assert_called_once()

    def test_actual_idle_chooser_can_return_to_selection(self):
        with patch('src.client_session_tools.bound_game_info',return_value=dict(scene='TOURNAMENT',finding_game=False)):
            self.assertEqual(self.ns['MatchingAction'](),5)
        self.screen.get_state.assert_called_once()

    def test_finished_gameplay_returns_to_result_handling(self):
        self.ns['log_state'].is_end=True
        with patch('src.client_session_tools.bound_game_info',return_value=dict(scene='GAMEPLAY',finding_game=False)):
            self.assertEqual(self.ns['MatchingAction'](),9)
        self.screen.get_state.assert_not_called()


class NativeLobbyClassificationTests(unittest.TestCase):
    def test_hub_bypasses_pixel_classifier_and_old_match(self):
        import get_screen
        with patch.object(get_screen,'get_HS_hwnd',return_value=12),patch.object(get_screen,'_background_frames',object()),patch.object(get_screen,'get_bound_client',return_value=object()),patch('src.client_session_tools.bound_game_info',return_value=dict(scene='HUB')),patch('src.capture.box_window_capture.read_client_pixels') as pixels:
            self.assertEqual(get_screen.get_state(),get_screen.FSM_MAIN_MENU)
        pixels.assert_not_called()

    def test_actual_deck_picker_and_queue_map_to_menu_states(self):
        import get_screen
        self.assertEqual(get_screen.native_scene_state(dict(scene='TOURNAMENT',finding_game=False)),get_screen.FSM_CHOOSING_HERO)
        self.assertEqual(get_screen.native_scene_state(dict(scene='TOURNAMENT',finding_game=True)),get_screen.FSM_MATCHING)
        self.assertEqual(get_screen.native_scene_state(dict(scene='GAMEPLAY',mulligan_active=True)),get_screen.FSM_CHOOSING_CARD)

    def test_stuck_battle_loop_leaves_hub_without_reading_history(self):
        path=Path(__file__).resolve().parents[1]/'FSM_action.py'
        fn=next(n for n in ast.parse(path.read_text(encoding='utf8')).body if isinstance(n,ast.FunctionDef) and n.name=='run_automatic_battle_step')
        refresh=Mock(side_effect=AssertionError('must not parse history in HUB'))
        client=Mock();client.is_alive.return_value=True
        ns=dict(get_screen=NS(get_bound_client=lambda:client),click=NS(message_input=object()),_report_automation_diagnostic=Mock(),FSM_ERROR='error',refresh_snapshot=refresh)
        exec(compile(ast.Module(body=[fn],type_ignores=[]),str(path),'exec'),ns)
        with patch('src.client_session_tools.bound_game_info',return_value=dict(scene='HUB')):
            self.assertEqual(ns['run_automatic_battle_step'](),'error')
        refresh.assert_not_called()


class NativeGameplayClassificationTests(unittest.TestCase):
    def test_unknown_mulligan_metadata_never_falls_through_to_board_pixels(self):
        import get_screen
        for metadata in ({},dict(mulligan_active=None),dict(mulligan_active=False)):
            with patch.object(get_screen,'get_HS_hwnd',return_value=12), \
                    patch.object(get_screen,'_background_frames',object()), \
                    patch.object(get_screen,'get_bound_client',return_value=object()), \
                    patch('src.client_session_tools.bound_game_info',return_value=dict(scene='GAMEPLAY',**metadata)), \
                    patch('src.capture.box_window_capture.read_client_pixels') as pixels:
                expected=get_screen.FSM_BATTLING if metadata.get('mulligan_active') is False else get_screen.FSM_CHOOSING_CARD
                self.assertEqual(get_screen.get_state(),expected)
            pixels.assert_not_called()
