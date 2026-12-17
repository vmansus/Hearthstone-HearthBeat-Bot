import json,unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import Mock
from manual_controller import ManualController,ClickExecutor
from src.box_component_data import action_text
from src.parser.recommendation_parser import RecommendationParser
from src.recommendation_models import OcrEvidence
from src.game_state.recommendation_adapter import adapt_action,RecommendationStateError

class HandTargetBattlecryTests(unittest.TestCase):
 def setUp(self):
  f=json.loads((Path(__file__).parent/'fixtures/tolvir-hand-target.json').read_text(encoding='utf8'))
  self.payload=f['payload']
  self.state=NS(is_my_turn=True,game_num_turns_in_play=7,
   my_hand_cards=[NS(**c) for c in f['hand']],my_minions=[NS(**c) for c in f['board']],
   my_locations=[],oppo_minions=[],oppo_locations=[])
 def adapt(self):
  text=action_text(self.payload)
  p=RecommendationParser().parse(OcrEvidence('f',0,(),text,1,'box','json'),7,1)
  return adapt_action(p,self.state)
 def test_captured_tolvir_packet_targets_hand_slot_three_with_only_two_board_slots(self):
  a=self.adapt();self.assertEqual(a.target_entity_id,'3')
  self.assertEqual(a.manual_action.target.kind,'hand')
  clicks=Mock();controller=ManualController(executor=ClickExecutor(clicks,sleep_func=lambda _:None))
  self.assertTrue(controller.execute(a.manual_action,self.state).executed)
  self.assertEqual([c.args for c in clicks.choose_card.call_args_list],[(4,5),(2,4)])
  clicks.choose_my_minion.assert_not_called()
 def test_target_position_adjusts_when_source_leaves_an_earlier_hand_slot(self):
  self.state.my_hand_cards.insert(0,self.state.my_hand_cards.pop())
  action=self.payload['data'][0];action['card']['ZONE_POSITION']=1;action['target']['position']=4
  a=self.adapt();clicks=Mock()
  controller=ManualController(executor=ClickExecutor(clicks,sleep_func=lambda _:None))
  self.assertTrue(controller.execute(a.manual_action,self.state).executed)
  self.assertEqual([c.args for c in clicks.choose_card.call_args_list],[(0,5),(2,4)])
 def test_changed_hand_target_is_rejected_before_source_is_played(self):
  a=self.adapt();self.state.my_hand_cards[2].entity_id='different'
  executor=Mock()
  self.assertFalse(ManualController(executor=executor,output_func=lambda _:None).execute(a.manual_action,self.state).executed)
  executor.play_minion.assert_not_called()
 def test_source_or_missing_hand_slot_is_not_an_allowed_target(self):
  for slot in (5,6):
   self.payload['data'][0]['target']['position']=slot
   with self.assertRaisesRegex(RecommendationStateError,'hand_target_out_of_range'):self.adapt()
 def test_existing_hand_target_card_keeps_its_behavior(self):
  self.state.my_hand_cards[4].card_id='CATA_490'
  self.assertEqual(self.adapt().manual_action.target.kind,'hand')

 def test_other_hand_target_battlecries_use_the_same_mechanism(self):
  from src.hand_targets import hand_target_profile
  for card_id in ('BE_566','CATA_200','CATA_209','CATA_563','CATA_697','CATA_721','CATA_897','CATA_979'):
   with self.subTest(card_id=card_id):
    self.assertEqual(hand_target_profile(card_id),'hand_only')
    self.state.my_hand_cards[4].card_id=card_id
    self.assertEqual(self.adapt().manual_action.target.kind,'hand')
 def test_bounce_and_copy_cards_are_not_misclassified_as_hand_targets(self):
  from src.hand_targets import hand_target_profile
  for card_id in ('BAR_080','CORE_EX1_049','CORE_LOOT_516','CORE_REV_370'):
   self.assertIsNone(hand_target_profile(card_id))
 def test_mixed_hand_and_board_target_requires_explicit_hand_reference(self):
  from src.hand_targets import hand_target_profile
  self.assertEqual(hand_target_profile('CATA_161'),'hand_or_board')
  self.state.my_hand_cards[4].card_id='CATA_161'
  text='打出5号位随从\n目标是我方3号位手牌'
  p=RecommendationParser().parse(OcrEvidence('f',0,(),text,1,'box','json'),7,1)
  self.assertEqual(p.target.kind,'hand_slot')
  self.assertEqual(adapt_action(p,self.state).manual_action.target.kind,'hand')
 def test_live_hand_target_uses_identity_after_reordering(self):
  a=self.adapt();clicks=Mock();clicks.ui_reader=Mock()
  clicks.ui_reader.snapshot.return_value={'hand':[{'entity_id':'3','position':1}]}
  controller=ManualController(executor=ClickExecutor(clicks,sleep_func=lambda _:None))
  self.assertTrue(controller.execute(a.manual_action,self.state).executed)
  clicks.click_live_entity.assert_called_once_with('3')
  self.assertEqual([c.args for c in clicks.choose_card.call_args_list],[(4,5)])
 def test_live_target_no_longer_in_hand_is_not_clicked(self):
  a=self.adapt();clicks=Mock();clicks.ui_reader=Mock()
  clicks.ui_reader.snapshot.return_value={'hand':[]}
  controller=ManualController(executor=ClickExecutor(clicks,sleep_func=lambda _:None),output_func=lambda _:None)
  self.assertFalse(controller.execute(a.manual_action,self.state).executed)
  clicks.click_live_entity.assert_not_called()
