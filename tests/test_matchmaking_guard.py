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
        self.ns=dict(quitting_flag=False,stop_after_current_game=False,choose_hero_count=0,
            desired_deck_name='Test',time=Mock(),sys=Mock(),print_out=Mock(),
            FSM_CHOOSING_HERO=5,FSM_ERROR=-1,FSM_MATCHING=6,
            _report_automation_diagnostic=Mock(),click=self.click,
            get_screen=SimpleNamespace(has_bound_client=lambda:True),
            recommendation_reader=SimpleNamespace(backend=Mock()),
            _active_log_root=Mock(),info_print=Mock(),statistics_service=Mock())
        exec(compile(ast.Module(body=[function],type_ignores=[]),str(source),'exec'),self.ns)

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
