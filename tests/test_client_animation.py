from pathlib import Path
import tempfile
from types import SimpleNamespace as NS
import unittest
from src.client_animation import ClientAnimationReader
from src.safety.recommendation_validator import RecommendationValidator


class ClientAnimationTests(unittest.TestCase):
    def test_no_click_until_current_task_and_hand_animation_complete(self):
        with tempfile.TemporaryDirectory() as root:
            session=Path(root)/'Hearthstone_2026_12_05_19_27_10'
            session.mkdir();log=session/'Power.log'
            log.write_text('D 19:37:23.3428102 PowerProcessor.PrepareHistoryForCurrentTaskList() - m_currentTaskList=262\n')
            now=[0.0];reader=ClientAnimationReader(root,clock=lambda:now[0])
            self.assertFalse(reader.ready())
            with log.open('a') as f:f.write('D 19:37:23.4000000 PowerProcessor.EndCurrentTaskList() - m_currentTaskList=261\n')
            self.assertFalse(reader.ready())
            with log.open('a') as f:f.write('D 19:37:23.5352954 PowerProcessor.EndCurrentTaskList() - m_currentTaskList=262\n')
            self.assertFalse(reader.ready())
            now[0]=.09
            self.assertTrue(reader.ready())

    def test_source_card_identity_and_position_must_match_box(self):
        frame=NS(payload={'data':[{'card':{'cardId':'CAP_107t','ZONE_POSITION':2}}]})
        adapted=NS(source_entity_id=96)
        state=NS(my_hand_cards=[NS(entity_id=96,card_id='NX2_050',zone_pos=2)])
        check=RecommendationValidator.component_source_matches
        self.assertFalse(check(frame,adapted,state))
        state.my_hand_cards=[NS(entity_id=96,card_id='CAP_107t',zone_pos=3)]
        self.assertFalse(check(frame,adapted,state))
        state.my_hand_cards=[NS(entity_id=96,card_id='CAP_107t',zone_pos=2)]
        self.assertTrue(check(frame,adapted,state))

    def test_ocr_source_does_not_require_component_metadata(self):
        self.assertTrue(RecommendationValidator.component_source_matches(NS(),NS(),NS()))

    def test_hero_skill_is_checked_against_hero_power_entity(self):
        frame=NS(payload={'data':[{'actionName':'hero_skill','card':{'cardId':'HERO_01bnhp'}}]})
        state=NS(my_hero=NS(entity_id=67,card_id='HERO_01bn'),
                 my_hero_power=NS(entity_id=68,card_id='HERO_01bnhp'))
        self.assertTrue(RecommendationValidator.component_source_matches(frame,NS(source_entity_id=68),state))
        state.my_hero_power.card_id='different_power'
        self.assertFalse(RecommendationValidator.component_source_matches(frame,NS(source_entity_id=68),state))


if __name__=='__main__':unittest.main()
