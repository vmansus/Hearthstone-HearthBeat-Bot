from types import SimpleNamespace as NS
import unittest
from log_state import CardEntity
from src.box_component_data import action_text
from src.parser.recommendation_parser import RecommendationParser
from src.recommendation_models import OcrEvidence
from src.game_state.recommendation_adapter import adapt_action
from src.safety.recommendation_validator import RecommendationValidator


class HeroHandPositionTests(unittest.TestCase):
    def entity(self,card_id,kind,position):
        entity=CardEntity(card_id)
        for key,value in dict(CARDTYPE=kind,ZONE='HAND',ZONE_POSITION=str(position),
                              TAG_LAST_KNOWN_COST_IN_HAND='3',HEALTH='30').items():
            entity.set_tag(key,value)
        return entity

    def test_reno_in_last_slot_does_not_shift_table_flip_to_second_slot(self):
        log=NS(is_my_entity=lambda entity:True)
        hero=self.entity('WW_0700','HERO',8).generate_strategy_entity(log,'38')
        spell=self.entity('TOY_883','SPELL',1).generate_strategy_entity(log,'23')
        hand=sorted([hero,spell],key=lambda c:c.zone_pos)
        self.assertEqual([(c.entity_id,c.zone_pos) for c in hand],[('23',1),('38',8)])
        payload=dict(status=2,data=[dict(actionName='play_special',card=dict(cardId='TOY_883',ZONE_POSITION=1))])
        text=action_text(payload)
        proposed=RecommendationParser().parse(OcrEvidence('f',0,(),text,1,'box','json'),7,1)
        state=NS(my_hand_cards=hand,game_num_turns_in_play=7)
        adapted=adapt_action(proposed,state)
        self.assertEqual(adapted.source_entity_id,'23')
        self.assertTrue(RecommendationValidator.component_source_matches(NS(payload=payload),adapted,state))

    def test_hero_power_entity_also_preserves_real_zone_position(self):
        entity=self.entity('POWER','HERO_POWER',5)
        result=entity.generate_strategy_entity(NS(is_my_entity=lambda _:True),'88')
        self.assertEqual(result.zone_pos,5)
