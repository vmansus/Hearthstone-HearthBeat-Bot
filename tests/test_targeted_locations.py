from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock

from manual_controller import ClickExecutor,ManualController
from src.box_component_data import action_text
from src.parser.recommendation_parser import RecommendationParser
from src.recommendation_models import OcrEvidence
from src.game_state.recommendation_adapter import adapt_action


class TargetedLocationsTests(unittest.TestCase):
    def state(self):
        return NS(is_my_turn=True,game_num_turns_in_play=6,my_board_slot_num=2,oppo_board_slot_num=1,
            my_hand_cards=[NS(card_id='minion',cardtype='MINION',entity_id='h',name='战吼随从')],
            my_minions=[NS(entity_id='ally',zone_pos=1)],
            my_locations=[NS(entity_id='loc',zone_pos=2,card_id='REV_290',name='赎罪教堂')],
            oppo_minions=[NS(entity_id='enemy',zone_pos=1)],oppo_locations=[],
            my_hero=NS(entity_id='hero'),oppo_hero=NS(entity_id='opphero'))

    def adapt(self,action,state):
        text=action_text({'status':2,'data':[action]})
        proposed=RecommendationParser().parse(OcrEvidence('f',0,(),text,1,'box','json'),6,1)
        return adapt_action(proposed,state)

    def test_actual_cathedral_packet_clicks_location_then_friendly_minion(self):
        state=self.state()
        action=self.adapt({'actionName':'location_power','card':{'ZONE_POSITION':2,'cardId':'REV_290'},
            'target':{'position':1,'cardId':'GDB_310'}},state)
        clicks=Mock();controller=ManualController(executor=ClickExecutor(clicks,sleep_func=lambda _:None))
        self.assertTrue(controller.execute(action.manual_action,state).executed)
        clicks.choose_my_board_entity.assert_called_once_with(1,2)
        clicks.choose_my_minion.assert_called_once_with(0,2)
        self.assertEqual(action.target_entity_id,'ally')

    def test_stale_target_and_source_are_rejected(self):
        for field in ('my_minions','my_locations'):
            state=self.state();action=self.adapt({'actionName':'location_power','card':{'ZONE_POSITION':2},'target':{'position':1}},state)
            getattr(state,field)[0].entity_id='changed'
            executor=Mock()
            self.assertFalse(ManualController(executor=executor,output_func=lambda _:None).execute(action.manual_action,state).executed)
            executor.use_location.assert_not_called()

    def test_enemy_battlecry_target_and_friendly_board_target(self):
        for key,expected in [('target','ally'),('oppTarget','enemy')]:
            state=self.state();action=self.adapt({'actionName':'play_minion','card':{'ZONE_POSITION':1},key:{'position':1}},state)
            self.assertEqual(action.target_entity_id,expected)
            self.assertEqual(action.manual_action.target.kind,'minion')

    def test_battlecry_friendly_hero(self):
        action=self.adapt({'actionName':'play_minion','card':{'ZONE_POSITION':1},'targetHero':{'cardId':'HERO_09'}},self.state())
        self.assertEqual(action.target_entity_id,'hero')
