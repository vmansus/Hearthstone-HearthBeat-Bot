import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from src.action_readiness import battle_readiness
from src.flow.recommendation_flow import RecommendationFlow,FlowStepStatus


class ActionReadinessTests(unittest.TestCase):
    def state(self,**values):
        base=dict(is_end=False,is_my_turn=True,game_num_turns_in_play=3,
                  game_state='RUNNING',game_step='MAIN_ACTION',discover_choice_count=None)
        base.update(values)
        return SimpleNamespace(**base)

    def test_opponent_turn_never_reads_recommendation(self):
        reader=Mock()
        flow=RecommendationFlow(None,reader,None,lambda:(self.state(is_my_turn=False),1),
                                None,None,None)
        result=flow.run_player_turn_step()
        self.assertEqual(result.status,FlowStepStatus.OBSERVE)
        reader.read.assert_not_called()

    def test_log_turn_alone_does_not_allow_action(self):
        capture,reader,controller=Mock(),Mock(),Mock()
        state=self.state()
        flow=RecommendationFlow(capture,reader,None,lambda:(state,1),None,None,controller,
                                readiness=lambda s:battle_readiness(s,lambda:False))
        result=flow.run_player_turn_step()
        self.assertEqual(result.diagnostics,'player_action_ui_not_ready')
        capture.capture.assert_not_called()
        controller.execute.assert_not_called()

    def test_transition_is_waited_out(self):
        ready,reason=battle_readiness(self.state(game_step='MAIN_START'),lambda:True)
        self.assertFalse(ready)
        self.assertEqual(reason,'game_animation_or_transition')

    def test_active_discover_is_not_blocked_by_covered_button(self):
        ready,_=battle_readiness(self.state(discover_choice_count=3),lambda:False)
        self.assertTrue(ready)

    def test_ready_player_turn(self):
        self.assertEqual(battle_readiness(self.state(),lambda:True),(True,''))

    def test_client_task_blocks_early_recommendation_even_with_ready_button(self):
        self.assertEqual(battle_readiness(self.state(),lambda:True,lambda:False),
                         (False,'client_animation_pending'))

    def test_discover_remains_clickable_while_task_waits_for_choice(self):
        self.assertEqual(battle_readiness(self.state(discover_choice_count=3),
                                         lambda:False,lambda:False),(True,''))
