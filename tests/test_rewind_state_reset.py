import unittest
from pathlib import Path
from log_op import parse_line,LineInfoContainer,LOG_LINE_FULL_ENTITY_UPDATE,LOG_LINE_RESET_GAME
from log_state import LogState,GameEntity,PlayerEntity,CardEntity,update_state
from strategy import StrategyState

class RewindStateResetTests(unittest.TestCase):
 def setUp(self):
  self.state=LogState();self.state.set_game_entity('1',GameEntity())
  self.state.entity_dict['1'].tag_dict.update(STATE='RUNNING',STEP='MAIN_ACTION',NUM_TURNS_IN_PLAY='7')
  self.state.my_player_id='1';self.state.oppo_player_id='2';self.state.player_id_map_dict={'1':'2','2':'3'}
  self.state.player_names={'1':'Local#1','2':'Opponent#2'}
  self.state.add_player_entity('2','1',PlayerEntity());self.state.add_player_entity('3','2',PlayerEntity())
  ghost=CardEntity('STALE');ghost.tag_dict.update(CONTROLLER='1',ZONE='HAND',ZONE_POSITION='8')
  self.state.entity_dict['9999']=ghost
  self.lines=(Path(__file__).parent/'fixtures/rewind-reset-snapshot.txt').read_text(encoding='utf8').splitlines()
 def feed(self,lines):
  for line in lines:
   record=parse_line(line)
   if record:update_state(self.state,record)
 def test_recorded_reset_rebuilds_seven_hand_cards_and_removes_old_entities(self):
  self.feed(self.lines)
  self.assertTrue(self.state.snapshot_ready);self.assertNotIn('9999',self.state.entity_dict)
  self.assertEqual(self.state.timeline_generation,1);self.assertEqual(self.state.game_generation,0)
  hand={key for key,e in self.state.entity_dict.items() if e.query_tag('CONTROLLER')=='1' and e.zone=='HAND'}
  self.assertEqual(hand,{'5','7','13','17','85','98','117'})
  strategy=StrategyState(self.state)
  self.assertEqual(len(strategy.my_hand_cards),7)
  self.assertEqual(self.state.entity_dict['98'].zone,'HAND')
  self.assertEqual(self.state.entity_dict['98'].card_id,'TIME_038')
 def test_partial_rewind_snapshot_is_never_exposed_as_actionable_state(self):
  self.feed(self.lines[:70]);self.assertFalse(self.state.snapshot_ready)
  self.feed(self.lines[70:]);self.assertTrue(self.state.snapshot_ready)
 def test_named_player_updates_wait_for_actual_entity_ids(self):
  self.feed(self.lines[:19])
  self.assertIsInstance(self.state.entity_dict['2'],PlayerEntity)
  self.assertEqual(self.state.player_id_map_dict,{'1':'2','2':'3'})
  self.assertFalse(self.state.snapshot_ready)
 def test_legacy_ignored_reset_reproduces_wrong_hand_snapshot(self):
  # Reproduce the former parser by dropping the two unsupported record types.
  self.state.current_update_id='9999'
  for line in self.lines:
   record=parse_line(line)
   if record and record.line_type not in (LOG_LINE_RESET_GAME,LOG_LINE_FULL_ENTITY_UPDATE):update_state(self.state,record)
  hand={key for key,e in self.state.entity_dict.items() if e.query_tag('CONTROLLER')=='1' and e.zone=='HAND'}
  self.assertNotEqual(hand,{'5','7','13','17','85','98','117'})
 def test_game_reset_block_with_underscore_is_recognized(self):
  line='D 02:41:06.5111016 GameState.DebugPrintPower() - BLOCK_START BlockType=GAME_RESET Entity=98 EffectCardId=x'
  self.assertEqual(parse_line(line).info_dict['type'],'GAME_RESET')
