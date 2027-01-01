"""Exercise the actual chooser function without starting the game or OCR."""
import ast
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from src.deck_selection import DeckSelectionPending


class MatchmakingGuardTests(unittest.TestCase):
    def setUp(self):
        source=Path(__file__).resolve().parents[1]/'FSM_action.py'
        tree=ast.parse(source.read_text(encoding='utf8'))
        function=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=='ChoosingHeroAction')
        self.click=Mock()
        self.ns=dict(os=SimpleNamespace(environ={}),quitting_flag=False,stop_after_current_game=False,choose_hero_count=0,
            desired_deck_name='Test',pending_deck=None,_panel_signal=Mock(),time=Mock(),sys=Mock(),print_out=Mock(),
            FSM_CHOOSING_HERO=5,FSM_ERROR=-1,FSM_MATCHING=6,FSM_CHOOSING_CARD=7,FSM_MAIN_MENU=1,FSM_QUITTING_BATTLE=9,
            _report_automation_diagnostic=Mock(),click=self.click,
            get_screen=SimpleNamespace(has_bound_client=lambda:True),
            recommendation_reader=SimpleNamespace(backend=Mock()),
            _active_log_root=Mock(),info_print=Mock(),statistics_service=Mock())
        exec(compile(ast.Module(body=[function],type_ignores=[]),str(source),'exec'),self.ns)
        self.scene=patch('src.client_session_tools.bound_game_info',return_value=dict(scene='TOURNAMENT',finding_game=False)).start()
        self.addCleanup(patch.stopall)


    def test_unconfirmed_casual_never_queues_or_saturates_retry_counter(self):
        with patch('src.special_validation_plan.ensure_validation_queue',return_value=False):
            for _ in range(30):self.assertEqual(self.ns['ChoosingHeroAction'](),5)
        self.assertEqual(self.ns['choose_hero_count'],0)
        self.click.run_hearthstone_action.assert_not_called()

    def test_picker_failure_stays_alive_without_matching(self):
        with patch('src.special_validation_plan.ensure_validation_queue',return_value=True), \
             patch('src.special_validation_plan.select_validation_deck',return_value='Test'), \
             patch('src.deck_selection.select_bound_deck',side_effect=DeckSelectionPending('page changed')):
            self.assertEqual(self.ns['ChoosingHeroAction'](),5)
        self.assertEqual(self.ns['choose_hero_count'],0)
        self.click.run_hearthstone_action.assert_not_called()
        self.ns['sys'].exit.assert_not_called()

    def test_mode_changed_after_selection_blocks_matchmaking(self):
        with patch('src.special_validation_plan.ensure_validation_queue',side_effect=[True,False]), \
             patch('src.special_validation_plan.select_validation_deck',return_value='Test'), \
             patch('src.deck_selection.select_bound_deck',return_value=SimpleNamespace(name='Test',deck_id='1')):
            self.assertEqual(self.ns['ChoosingHeroAction'](),5)
        self.click.run_hearthstone_action.assert_not_called()

    def test_local_ai_rechecks_mode_before_queue(self):
        self.ns['os'].environ['HS_RECOMMENDATION_SOURCE']='hearthmagician'
        with (
            patch('src.special_validation_plan.ensure_validation_queue',return_value=True),
            patch('src.special_validation_plan.select_validation_deck',return_value='Test'),
            patch('src.deck_selection.select_bound_deck',return_value=SimpleNamespace(name='Test',deck_id='1')),
            patch('src.queue_mode.configured_queue_mode',return_value='wild_ranked'),
            patch('src.deck_selection.match_bound_queue') as queue,
        ):
            with self.assertRaisesRegex(RuntimeError,'仅支持标准模式'):
                self.ns['ChoosingHeroAction']()
            queue.assert_not_called()
        self.click.run_hearthstone_action.assert_not_called()

    def test_confirmed_deck_and_casual_can_queue(self):
        with patch('src.special_validation_plan.ensure_validation_queue',return_value=True), \
             patch('src.special_validation_plan.select_validation_deck',return_value='Test'), \
             patch('src.deck_selection.select_bound_deck',return_value=SimpleNamespace(name='Test',deck_id='1')):
            self.assertEqual(self.ns['ChoosingHeroAction'](),6)
        self.click.run_hearthstone_action.assert_called_once_with(self.click.match_opponent)

    def test_saturated_counter_revalidates_deck_and_casual_instead_of_error_loop(self):
        self.ns['choose_hero_count']=20
        with patch('src.special_validation_plan.ensure_validation_queue',return_value=True), \
             patch('src.special_validation_plan.select_validation_deck',return_value='Test'), \
             patch('src.deck_selection.select_bound_deck',return_value=SimpleNamespace(name='Test',deck_id='1')):
            self.assertEqual(self.ns['ChoosingHeroAction'](),6)
        self.click.run_hearthstone_action.assert_called_once_with(self.click.match_opponent)

    def test_gameplay_escapes_lobby_guard_before_mode_checks_or_deck_selection(self):
        self.scene.return_value=dict(scene='GAMEPLAY',mulligan_active=None)
        with patch('src.special_validation_plan.ensure_validation_queue',return_value=False) as guard, \
                patch('src.deck_selection.select_bound_deck') as decks:
            self.assertEqual(self.ns['ChoosingHeroAction'](),7)
        guard.assert_not_called();decks.assert_not_called()
        self.click.run_hearthstone_action.assert_not_called()

    def test_matching_popup_does_not_revalidate_or_requeue(self):
        self.scene.return_value=dict(scene='TOURNAMENT',finding_game=True)
        with patch('src.special_validation_plan.ensure_validation_queue') as guard:
            self.assertEqual(self.ns['ChoosingHeroAction'](),6)
        guard.assert_not_called();self.click.run_hearthstone_action.assert_not_called()

    def test_season_dialog_blocks_matching_and_resumes_after_dismissal(self):
        for block in ('season_dialog','stale_season_dialog','dialog_loading'):
            self.scene.return_value=dict(scene='TOURNAMENT',input_block=block)
            with patch('src.special_validation_plan.ensure_validation_queue') as guard:
                self.assertEqual(self.ns['ChoosingHeroAction'](),5)
            guard.assert_not_called()
        self.click.run_hearthstone_action.assert_not_called()
        self.scene.return_value=dict(scene='TOURNAMENT')
        self.test_confirmed_deck_and_casual_can_queue()

    def test_ended_game_adoption_reaches_result_phase_without_queue_input(self):
        self.scene.return_value=dict(scene='GAMEPLAY',mulligan_active=None)
        path=Path(__file__).resolve().parents[1]/'FSM_action.py'
        function=next(n for n in ast.parse(path.read_text(encoding='utf8')).body if isinstance(n,ast.FunctionDef) and n.name=='ChoosingCardAction')
        exec(compile(ast.Module(body=[function],type_ignores=[]),str(path),'exec'),self.ns)
        self.ns['refresh_snapshot']=Mock(return_value=SimpleNamespace(is_end=True))
        with patch('src.special_validation_plan.ensure_validation_queue') as guard:
            self.assertEqual(self.ns['ChoosingHeroAction'](),7)
            self.assertEqual(self.ns['ChoosingCardAction'](),9)
        guard.assert_not_called();self.click.run_hearthstone_action.assert_not_called()

    def test_unavailable_scene_never_authorizes_lobby_input(self):
        self.scene.side_effect=RuntimeError('state unavailable')
        with patch('src.special_validation_plan.ensure_validation_queue') as guard:
            self.assertEqual(self.ns['ChoosingHeroAction'](),5)
        guard.assert_not_called();self.click.run_hearthstone_action.assert_not_called()

    def test_pending_deck_applies_before_selection(self):
        self.ns['pending_deck'] = 'Next'
        with patch('src.special_validation_plan.ensure_validation_queue',return_value=True), \
             patch('src.special_validation_plan.select_validation_deck',side_effect=lambda path,name:name), \
             patch('src.deck_selection.select_bound_deck',return_value=SimpleNamespace(name='Next',deck_id='2')) as select:
            self.assertEqual(self.ns['ChoosingHeroAction'](),6)
        self.assertEqual(select.call_args.args[0], 'Next')
        self.assertIsNone(self.ns['pending_deck'])
        self.click.run_hearthstone_action.assert_called_once_with(self.click.match_opponent)

    def test_new_plan_mid_selection_prevents_queue(self):
        def change(*args):
            self.ns['pending_deck'] = 'Next'
            return SimpleNamespace(name='Test',deck_id='1')
        with patch('src.special_validation_plan.ensure_validation_queue',return_value=True), \
             patch('src.special_validation_plan.select_validation_deck',return_value='Test'), \
             patch('src.deck_selection.select_bound_deck',side_effect=change):
            self.assertEqual(self.ns['ChoosingHeroAction'](),5)
        self.click.run_hearthstone_action.assert_not_called()
