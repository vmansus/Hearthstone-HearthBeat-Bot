from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock

from manual_controller import ManualController,ClickExecutor
from src.box_component_data import action_text
from src.parser.recommendation_parser import RecommendationParser,RecommendationParseError
from src.recommendation_models import OcrEvidence
from src.game_state.recommendation_adapter import adapt_action


class FriendlySpellTests(unittest.TestCase):
    def parse(self,text):
        return RecommendationParser().parse(OcrEvidence('f',0,(),text,1,'component','json'),10,1)

    def state(self):
        return NS(is_my_turn=True,game_num_turns_in_play=10,
            my_hand_cards=[NS(card_id='NX2_019',cardtype='SPELL',entity_id='hand',name='精神灼烧')],
            my_minions=[NS(entity_id='ally',zone_pos=1)],oppo_minions=[NS(entity_id='enemy',zone_pos=1)],
            my_locations=[],oppo_locations=[],my_hero=NS(entity_id='myhero'),oppo_hero=NS(entity_id='opphero'))

    def test_actual_mind_sear_packet_targets_friendly_minion(self):
        text=action_text({'status':2,'data':[{'actionName':'play_special','card':{'ZONE_POSITION':1,'cardId':'NX2_019'},
            'target':{'position':1,'cardId':'BE_012'}}]})
        state=self.state();adapted=adapt_action(self.parse(text),state)
        self.assertEqual(adapted.target_entity_id,'ally')
        clicks=Mock();clicks.run_hearthstone_action.side_effect=lambda fn:fn()
        controller=ManualController(executor=ClickExecutor(clicks))
        self.assertTrue(controller.execute(adapted.manual_action,state).executed)
        clicks.choose_my_minion.assert_called_once_with(0,1)
        clicks.choose_opponent_minion.assert_not_called()

    def test_friendly_hero_packet_and_enemy_targets_keep_correct_side(self):
        text=action_text({'status':2,'data':[{'actionName':'play_special','card':{'ZONE_POSITION':1},'target-hero':{'cardId':'HERO_09'}}]})
        self.assertEqual(adapt_action(self.parse(text),self.state()).target_entity_id,'myhero')
        for line,expected in (('目标是对方英雄','opphero'),('目标是对方1号位','enemy')):
            self.assertEqual(adapt_action(self.parse('打出1号位法术\n'+line),self.state()).target_entity_id,expected)

    def test_changed_friendly_entity_is_rejected_before_click(self):
        state=self.state();adapted=adapt_action(self.parse('打出1号位法术\n目标是我方1号位'),state)
        state.my_minions=[NS(entity_id='different',zone_pos=1)]
        executor=Mock();controller=ManualController(executor=executor,output_func=lambda _:None)
        self.assertFalse(controller.execute(adapted.manual_action,state).executed)
        executor.play_spell.assert_not_called()

    def test_ambiguous_target_is_not_guessed(self):
        with self.assertRaisesRegex(RecommendationParseError,'ambiguous_target'):
            self.parse('打出1号位法术\n目标是我方1号位\n目标是对方英雄')
