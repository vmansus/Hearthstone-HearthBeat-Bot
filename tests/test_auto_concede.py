import unittest
import tempfile
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import Mock, patch

import numpy as np

from src.auto_concede import AutoConcede
from src.concede_ui import ConcedeUi, concession_point
from src.window_geometry import WindowGeometry
from src.concede_receipt import ConcedeReceipt


class AutoConcedeTests(unittest.TestCase):
    def test_falling_values_confirm_threshold_without_waiting_for_equal_values(self):
        flow = AutoConcede()
        flow.bind(1)
        self.assertFalse(flow.observe(12, 15))
        self.assertTrue(flow.observe(9, 15))
        self.assertTrue(flow.active)

    def test_above_threshold_invalid_read_and_new_game_clear_confirmation(self):
        flow = AutoConcede()
        for value in (2, 30, 2, None, 2): self.assertFalse(flow.observe(value, 15))
        self.assertTrue(flow.observe(0, 15))
        flow.bind(2)
        self.assertFalse(flow.active)
        self.assertFalse(flow.observe(0, 0))
        self.assertTrue(flow.observe(0, 0))

    def test_submission_is_bounded_and_does_not_claim_success(self):
        now = [0]
        flow = AutoConcede(clock=lambda: now[0], retry_interval=3, max_attempts=3)
        flow.observe(5, 10); flow.observe(4, 10)
        submit = Mock(return_value=True)
        self.assertEqual(flow.step(submit), 'submitted')
        self.assertIsNone(flow.step(submit))
        for timestamp in (3, 6):
            now[0] = timestamp
            self.assertEqual(flow.step(submit), 'submitted')
        now[0] = 9
        self.assertEqual(flow.step(submit), 'failed')
        self.assertFalse(flow.active)
        self.assertFalse(flow.observe(0, 10))
        self.assertEqual(submit.call_count, 3)

    def test_menu_position_comes_from_text_box_at_any_scale(self):
        evidence = NS(lines=[NS(text='认 输', confidence=.99, box=((10,20),(110,20),(110,60),(10,60)))])
        self.assertEqual(concession_point(evidence, (300,200), 2), (330,220))
        evidence.lines[0].text='选项'
        self.assertIsNone(concession_point(evidence))

    def test_temporarily_disabled_menu_does_not_spend_submit_attempts(self):
        now=[0.0];flow=AutoConcede(clock=lambda:now[0])
        flow.observe(5,10);flow.observe(4,10)
        for timestamp in (0,.3,.6,1.0):
            now[0]=timestamp
            self.assertEqual(flow.step(lambda:None),'deferred')
            self.assertEqual(flow.attempts,0)
        now[0]=1.3
        self.assertEqual(flow.step(lambda:True),'submitted')
        self.assertEqual(flow.attempts,1)

    def test_temporarily_disabled_menu_has_a_bounded_wait(self):
        now=[0.0];flow=AutoConcede(clock=lambda:now[0],max_defer_seconds=2)
        flow.observe(5,10);flow.observe(4,10)
        self.assertEqual(flow.step(lambda:None),'deferred')
        now[0]=2
        self.assertEqual(flow.step(lambda:None),'failed')
        self.assertFalse(flow.active)

    def test_native_disabled_menu_is_explicitly_deferred_without_clicking(self):
        from src.concede_ui import NativeConcedeUi
        step=Mock(return_value=dict(reason='menu_button_unavailable',handled=False))
        cancel=Mock()
        self.assertIsNone(NativeConcedeUi(step).submit(1,None,cancel))
        step.assert_called_once_with('submit');cancel.assert_not_called()

    def test_already_open_menu_is_not_toggled_or_cancelled(self):
        ui = ConcedeUi(Mock(),frames=Mock(),sleep=lambda _:None)
        geometry = WindowGeometry(1,(0,0,1302,678),120)
        ui.find = Mock(return_value=(geometry,(640,250)))
        click, cancel = Mock(), Mock()
        self.assertTrue(ui.submit(1,click,cancel))
        click.assert_called_once_with(640,250)
        cancel.assert_not_called()

    def test_resize_does_not_retain_assumed_open_menu(self):
        ui=ConcedeUi(Mock(),frames=Mock(),sleep=lambda _:None)
        ui.find=Mock(return_value=(WindowGeometry(1,(0,0,1302,678),120),None))
        click,cancel=Mock(),Mock();self.assertFalse(ui.submit(1,click,cancel))
        ui.find.return_value=(WindowGeometry(1,(0,0,1600,900),144),None)
        self.assertFalse(ui.submit(1,click,cancel))
        self.assertEqual(click.call_count,2)

    def test_submitted_concession_does_not_reopen_a_closed_menu(self):
        ui=ConcedeUi(Mock(),frames=Mock(),sleep=lambda _:None)
        ui.find=Mock(return_value=(WindowGeometry(1,(0,0,1302,678),120),None))
        click,cancel=Mock(),Mock()
        self.assertFalse(ui.submit(1,click,cancel,allow_open=False))
        click.assert_not_called();cancel.assert_not_called()

    def test_game_state_end_precedes_animation_end_and_resets_for_new_game(self):
        with tempfile.TemporaryDirectory() as directory:
            session=Path(directory)/'Hearthstone_2026_12_05_20_00_00';session.mkdir()
            path=session/'Power.log'
            prefix='D 20:00:01.0000001 GameState.DebugPrintPower() - '
            path.write_text(prefix+'CREATE_GAME\n'+prefix+'TAG_CHANGE Entity=Local tag=PLAYSTATE value=CONCEDED\n'+prefix+'TAG_CHANGE Entity=GameEntity tag=STATE value=COMPLETE\n',encoding='utf8')
            receipt=ConcedeReceipt(directory).poll()
            self.assertTrue(receipt.complete)
            self.assertTrue(receipt.conceded)
            previous=receipt.match_key
            with path.open('a',encoding='utf8') as stream:stream.write(prefix+'CREATE_GAME\n')
            receipt.poll()
            self.assertFalse(receipt.complete)
            self.assertNotEqual(receipt.match_key,previous)

    def test_unrecognized_menu_never_clicks_old_fixed_concede_point(self):
        ui = ConcedeUi(Mock(),frames=Mock(),sleep=lambda _:None)
        geometry = WindowGeometry(1,(0,0,1302,678),120)
        ui.find = Mock(return_value=(geometry,None))
        click = Mock()
        self.assertFalse(ui.submit(1,click,Mock()))
        self.assertEqual(click.call_count,1)
        self.assertFalse(ui.submit(1,click,Mock()))
        self.assertEqual(click.call_count,1)

    def test_match_tick_checks_threshold_during_opponent_turn(self):
        import FSM_action as fsm
        from src.match_options import MatchOptions
        future = Mock(); future.done.return_value=True; future.result.return_value=4
        flow = AutoConcede();flow.bind(fsm.log_state.game_generation);flow.observe(5,10)
        with patch.object(fsm,'_auto_concede',flow), patch.object(fsm,'winrate_future',future), \
             patch.object(fsm,'winrate_future_generation',fsm.log_state.game_generation), \
             patch.object(fsm,'winrate_monitor',Mock()), patch.object(fsm,'_current_match_options',return_value=MatchOptions(auto_concede_enabled=True)), \
             patch.object(fsm,'_concede_receipts',Mock(poll=lambda:NS(match_key='match',complete=False))), \
             patch.object(fsm.click,'message_input',Mock()), patch.object(fsm.click,'run_hearthstone_action',return_value=True) as act, \
             patch.object(fsm,'recommendation_reader',NS(backend=Mock())), patch.object(fsm,'start_emote_sent',True):
            fsm._tick_match_features(NS(is_end=False,game_num_turns_in_play=4,is_my_turn=False))
            act.assert_called_once()
            self.assertTrue(flow.active)

    def test_end_receipt_prevents_input_even_while_old_snapshot_is_still_playing(self):
        import FSM_action as fsm
        from src.match_options import MatchOptions
        flow=AutoConcede();flow.bind(fsm.log_state.game_generation)
        flow.observe(5,10);flow.observe(4,10);flow.submitted=True
        with patch.object(fsm,'_auto_concede',flow),patch.object(fsm,'winrate_future',None), \
             patch.object(fsm,'winrate_monitor',Mock()),patch.object(fsm,'_current_match_options',return_value=MatchOptions(auto_concede_enabled=True)), \
             patch.object(fsm,'_concede_receipts',Mock(poll=lambda:NS(match_key='match',complete=True))), \
             patch.object(fsm.click,'message_input',Mock()),patch.object(fsm.click,'run_hearthstone_action') as act, \
             patch.object(fsm,'start_emote_sent',True):
            fsm._tick_match_features(NS(is_end=False,game_num_turns_in_play=4,is_my_turn=False))
            self.assertTrue(flow.confirmed)
            act.assert_not_called()
