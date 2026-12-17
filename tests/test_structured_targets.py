import copy,json,unittest
from dataclasses import replace
from types import SimpleNamespace as NS
from unittest.mock import Mock
from src.box_component_data import BoxComponentReader,action_text
from src.parser.recommendation_parser import RecommendationParser
from src.game_state.recommendation_adapter import adapt_action
from src.component_targets import ComponentTargetError
from src.safety.recommendation_validator import RecommendationValidator

class StructuredTargetTests(unittest.TestCase):
 def setUp(self):
  self.state=NS(is_my_turn=True,game_num_turns_in_play=7,
   my_hand_cards=[NS(card_id='CATA_477',cardtype='SPELL',entity_id='src',zone_pos=1),NS(card_id='JAIL_800',cardtype='MINION',entity_id='hand',zone_pos=2)],
   my_minions=[NS(card_id='BOARD',entity_id='board',zone_pos=2)],my_locations=[],oppo_minions=[],oppo_locations=[NS(card_id='REV_290',entity_id='location',zone_pos=1)])
 def adapt(self,a):
  frame=NS(frame_id='1',captured_at=0,instruction=action_text({'status':2,'data':[a]}),payload={'data':[a]})
  e=BoxComponentReader().read_frame(frame,None)
  return frame,adapt_action(RecommendationParser().parse(e,7,1),self.state)
 def test_real_component_pipeline_keeps_hand_card_identity_and_detaches_payload(self):
  a={'actionName':'play_special','card':{'cardId':'CATA_477','ZONE_POSITION':1},'target':{'cardId':'JAIL_800','position':2}}
  frame,bound=self.adapt(a)
  self.assertEqual(bound.manual_action.target.kind,'hand');self.assertEqual(bound.target_entity_id,'hand')
  self.assertTrue(RecommendationValidator.component_targets_match(frame,bound,self.state))
  wrong=replace(bound,manual_action=replace(bound.manual_action,target=replace(bound.manual_action.target,kind='minion',entity_id='board')))
  self.assertFalse(RecommendationValidator.component_targets_match(frame,wrong,self.state))
 def test_mixed_source_does_not_override_structured_identity_with_board_position(self):
  self.state.my_hand_cards[0].card_id='CATA_161';self.state.my_hand_cards[0].cardtype='MINION'
  _,a=self.adapt({'actionName':'play_minion','card':{'cardId':'CATA_161','ZONE_POSITION':1},'target':{'cardId':'JAIL_800','position':2}})
  self.assertEqual(a.target_entity_id,'hand')
 def test_location_target_preserved(self):
  _,a=self.adapt({'actionName':'play_special','card':{'cardId':'CATA_477','ZONE_POSITION':1},'opp-target':{'cardId':'REV_290','position':1}})
  self.assertEqual(a.manual_action.target.kind,'location');self.assertEqual(a.target_entity_id,'location')
 def test_same_id_and_position_in_both_zones_needs_region_evidence(self):
  self.state.my_hand_cards[0].card_id='CATA_161'
  self.state.my_minions[0].card_id='JAIL_800'
  a={'actionName':'play_minion','card':{'cardId':'CATA_161','ZONE_POSITION':1},'target':{'cardId':'JAIL_800','position':2}}
  with self.assertRaisesRegex(ComponentTargetError,'ambiguous'):self.adapt(a)
  a['target']['zone']='HAND';self.assertEqual(self.adapt(a)[1].target_entity_id,'hand')
 def test_changed_card_identity_is_not_rebound_to_same_slot(self):
  self.state.my_hand_cards[1].card_id='CHANGED'
  with self.assertRaisesRegex(ComponentTargetError,'changed'):
   self.adapt({'actionName':'play_special','card':{'cardId':'CATA_477','ZONE_POSITION':1},'target':{'cardId':'JAIL_800','position':2}})
 def test_component_reader_copies_reference_objects(self):
  a={'actionName':'play_special','card':{'cardId':'CATA_477','ZONE_POSITION':1},'target':{'cardId':'JAIL_800','position':2}}
  frame=NS(frame_id='1',captured_at=0,instruction=action_text({'status':2,'data':[a]}),payload={'data':[a]})
  e=BoxComponentReader().read_frame(frame,None);a['target']['cardId']='MUTATED'
  self.assertEqual(e.component_action['target']['cardId'],'JAIL_800')

 def test_source_identity_is_validated_even_when_card_id_and_slot_match(self):
  a={'actionName':'play_special','card':{'cardId':'CATA_477','ZONE_POSITION':1,'entityId':'different'}}
  frame,bound=self.adapt(a)
  self.assertFalse(RecommendationValidator.component_source_matches(frame,bound,self.state))
 def test_explicit_source_region_is_not_discarded(self):
  a={'actionName':'play_special','card':{'cardId':'CATA_477','ZONE_POSITION':1,'zone':'PLAY'}}
  frame,bound=self.adapt(a)
  self.assertFalse(RecommendationValidator.component_source_matches(frame,bound,self.state))
