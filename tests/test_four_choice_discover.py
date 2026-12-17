from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock,patch

import click
from log_state import LogState
from manual_controller import ManualController,DiscoverChoiceAction
from src.action_readiness import TurnReadinessGate
from src.game_state.recommendation_adapter import adapt_action
from src.recommendation_models import ActionKind,SlotRef
from src.flow.recommendation_flow import RecommendationFlow
from src.window_geometry import WindowGeometry


class FourChoiceTests(unittest.TestCase):
    def state(self,**values):
        data=dict(is_end=False,is_my_turn=True,game_generation=1,game_num_turns_in_play=4,
            game_state='RUNNING',game_step='MAIN_ACTION',discover_choice_count=None)
        data.update(values);return NS(**data)

    def test_four_option_count_is_preserved_from_actual_choice_entities(self):
        state=LogState();state.my_player_id='1';state.general_choice_player='1'
        state.general_choice_ready=True;state.general_choice_indexes={0,1,2,3}
        self.assertEqual(state.discover_choice_count,4)
        state.general_choice_player='2'
        self.assertIsNone(state.discover_choice_count)

    def test_four_choices_bypass_covered_turn_button_and_animation_wait(self):
        ui,animation=Mock(return_value=False),Mock(return_value=False)
        gate=TurnReadinessGate(ui,animation)
        self.assertEqual(gate(self.state(discover_choice_count=4)),(True,''))
        ui.assert_not_called();animation.assert_not_called()

    def test_button_checked_once_per_turn_and_rechecked_for_next_turn(self):
        ui=Mock(return_value=True);animation=Mock(return_value=True)
        gate=TurnReadinessGate(ui,animation);state=self.state()
        self.assertEqual(gate(state),(True,''))
        ui.return_value=False
        self.assertEqual(gate(state),(True,''));self.assertEqual(ui.call_count,1)
        state.game_num_turns_in_play=6
        self.assertEqual(gate(state),(False,'player_action_ui_not_ready'))
        self.assertEqual(ui.call_count,2)

    def test_cached_button_does_not_allow_opponent_turn_or_ignore_animation(self):
        gate=TurnReadinessGate(lambda:True,lambda:True);self.assertTrue(gate(self.state())[0])
        gate.client_ready=lambda:False
        self.assertEqual(gate(self.state()),(False,'client_animation_pending'))
        self.assertEqual(gate(self.state(is_my_turn=False)),(False,'opponent_turn'))

    def test_fourth_choice_adapts_executes_and_confirms_without_hand_change(self):
        state=self.state(discover_choice_count=4,my_hand_cards=[])
        proposed=NS(action=ActionKind.CHOOSE_DISCOVER,turn_number=4,
            source=SlotRef('discover_slot','friendly',4))
        action=adapt_action(proposed,state).manual_action
        executor=Mock();controller=ManualController(executor=executor)
        self.assertTrue(controller.execute(action,state).executed)
        executor.choose_discover_card.assert_called_once_with(3,4)
        self.assertTrue(RecommendationFlow._postcondition('choice_resolved',state,
            NS(discover_choice_count=None,my_hand_cards=[])))

    def test_four_slots_land_inside_observed_cards_with_current_window_scale(self):
        geometry=WindowGeometry(1,(0,0,1302,678),120)
        boxes=((205,400),(440,640),(680,880),(920,1120))
        for index,(left,right) in enumerate(boxes):
            with patch.object(click,'rand_sleep'),patch.object(click,'left_click') as press:
                click.choose_discover_card(index,4)
            x,y=geometry.client_point(*press.call_args.args)
            self.assertLess(left,x);self.assertLess(x,right)
            self.assertTrue(180<y<480)
