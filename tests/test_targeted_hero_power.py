from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock

from manual_controller import ClickExecutor,ManualController
from src.box_component_data import action_text
from src.parser.recommendation_parser import RecommendationParser,RecommendationParseError
from src.recommendation_models import OcrEvidence
from src.game_state.recommendation_adapter import adapt_action


class TargetedHeroPowerTests(unittest.TestCase):
    def parse(self,text):
        return RecommendationParser().parse(OcrEvidence('f',0,(),text,1,'component','json'),10,1)

    def state(self):
        return NS(is_my_turn=True,game_num_turns_in_play=10,my_hand_cards=[],
            my_hero_power=NS(entity_id='70'),my_hero=NS(entity_id='65'),oppo_hero=NS(entity_id='66'),
            my_minions=[],oppo_minions=[],my_locations=[],oppo_locations=[])

    def test_current_shadow_power_packet_parses_adapts_and_executes_enemy_hero(self):
        text=action_text({'status':2,'data':[{'actionName':'hero_skill','card':{'cardId':'EX1_625t'},
            'opp-target-hero':{'cardId':'HERO_08x'}}]})
        action=adapt_action(self.parse(text),self.state())
        self.assertEqual(action.target_entity_id,'66')
        executor=Mock();controller=ManualController(executor=executor)
        self.assertTrue(controller.execute(action.manual_action,self.state()).executed)
        target=executor.use_hero_power.call_args.args[0]
        self.assertEqual((target.side,target.kind,target.entity_id),('enemy','hero','66'))

    def test_stale_hero_identity_is_not_clicked(self):
        state=self.state();action=adapt_action(self.parse('使用英雄技能\n目标是对方英雄'),state)
        state.oppo_hero=NS(entity_id='new')
        executor=Mock();controller=ManualController(executor=executor,output_func=lambda _:None)
        self.assertFalse(controller.execute(action.manual_action,state).executed)
        executor.use_hero_power.assert_not_called()

    def test_targeted_skill_clicks_target_without_cancelling_it(self):
        state=self.state();action=adapt_action(self.parse('使用英雄技能\n目标是对方英雄'),state)
        clicks=Mock();clicks.run_hearthstone_action.side_effect=lambda fn:fn()
        controller=ManualController(executor=ClickExecutor(clicks))
        self.assertTrue(controller.execute(action.manual_action,state).executed)
        clicks.click_skill.assert_called_once();clicks.choose_oppo_hero.assert_called_once()
        clicks.cancel_click.assert_not_called()

    def test_friendly_hero_and_enemy_minion_targets(self):
        state=self.state();state.oppo_minions=[NS(entity_id='m',zone_pos=1)]
        for text,expected in (('使用英雄技能\n目标是我方英雄','65'),('使用英雄技能\n目标是对方1号位','m')):
            self.assertEqual(adapt_action(self.parse(text),state).target_entity_id,expected)

    def test_fourth_discover_option_is_accepted_by_actual_parser(self):
        self.assertEqual(self.parse('选择我方4号位卡牌').source.index,4)

    def test_two_hero_power_targets_are_rejected(self):
        with self.assertRaisesRegex(RecommendationParseError,'ambiguous_target'):
            self.parse('使用英雄技能\n目标是对方英雄\n目标是对方1号位')
