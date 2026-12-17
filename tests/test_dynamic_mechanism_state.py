import unittest
from types import SimpleNamespace as NS
from unittest.mock import Mock,patch
import click
from log_state import LogState,GameEntity,PlayerEntity,CardEntity,update_state
from log_op import parse_line
from src.action_readiness import TurnReadinessGate
from src.game_state.recommendation_adapter import adapt_action
from src.parser.recommendation_parser import RecommendationParser
from src.recommendation_models import OcrEvidence
from src.window_geometry import WindowUnavailable

class DynamicMechanismStateTests(unittest.TestCase):
 def test_six_visible_options_use_live_projection_without_fixed_spacing(self):
  reader=Mock();reader.snapshot.return_value={'choice':dict(shown=True,cards=[dict(entity_id=str(i),point=dict(x=100+i*80,y=270,z=20),active=True) for i in range(6)])}
  with patch.object(click,'ui_reader',reader),patch.object(click,'message_input',Mock()),patch.object(click,'click_client_point') as send:
   click.choose_discover_card(5,6);send.assert_called_once_with(500,270)
 def test_unknown_large_layout_does_not_fall_back_to_guessed_coordinates(self):
  with patch.object(click,'ui_reader',None),patch.object(click,'message_input',Mock()),patch.object(click,'left_click') as send:
   with self.assertRaises(WindowUnavailable):click.choose_discover_card(5,6)
   send.assert_not_called()
 def test_six_log_options_are_available_only_after_complete_ready_snapshot(self):
  state=LogState();state.my_player_id='1';state.general_choice_player='1';state.general_choice_ready=True
  state.general_choice_indexes=set(range(6));self.assertEqual(state.discover_choice_count,6)
  state.general_choice_indexes={0,2,5};self.assertIsNone(state.discover_choice_count)
 def test_ocr_sixth_option_is_parsed_and_bound_to_exact_current_count(self):
  state=NS(game_num_turns_in_play=4,discover_choice_count=6)
  p=RecommendationParser().parse(OcrEvidence('f',0,(),'选择我方6号位卡牌',1,'ocr','text'),4,1)
  self.assertEqual(adapt_action(p,state).manual_action.choice_index,5)
 def test_consecutive_friendly_turns_recheck_ui_without_requiring_opponent_turn(self):
  count=[];gate=TurnReadinessGate(lambda:count.append(1) or True,lambda:True)
  state=NS(is_end=False,is_my_turn=True,game_generation=1,game_num_turns_in_play=3,game_state='RUNNING',game_step='MAIN_ACTION',discover_choice_count=None)
  self.assertTrue(gate(state)[0]);state.game_num_turns_in_play=4;self.assertTrue(gate(state)[0]);self.assertEqual(len(count),2)
 def test_split_and_recombine_change_entity_ids_and_hand_positions(self):
  state=LogState();state.set_game_entity('1',GameEntity());state.my_player_id='1';state.oppo_player_id='2'
  state.add_player_entity('2','1',PlayerEntity());state.add_player_entity('3','2',PlayerEntity())
  def line(text):
   info=parse_line('D 00:00:00.0000000 GameState.DebugPrintPower() - '+text)
   self.assertIsNotNone(info,text);update_state(state,info)
  line('FULL_ENTITY - Creating ID=40 CardID=CATA_489t')
  for tag,value in [('ZONE','HAND'),('ZONE_POSITION','1'),('CONTROLLER','1'),('CARDTYPE','SPELL')]:line('TAG_CHANGE Entity=40 tag='+tag+' value='+value)
  line('FULL_ENTITY - Creating ID=41 CardID=CATA_489t2')
  for tag,value in [('ZONE','HAND'),('ZONE_POSITION','2'),('CONTROLLER','1'),('CARDTYPE','SPELL')]:line('TAG_CHANGE Entity=41 tag='+tag+' value='+value)
  self.assertEqual(len([e for e in state.entity_dict.values() if e.query_tag('ZONE')=='HAND']),2)
  line('CHANGE_ENTITY - Updating Entity=[entityName=奥术涌流 id=40 zone=HAND zonePos=1 cardId=CATA_489t player=1] CardID=CATA_489')
  line('TAG_CHANGE Entity=41 tag=ZONE value=REMOVEDFROMGAME')
  line('TAG_CHANGE Entity=40 tag=ZONE_POSITION value=1')
  hand=[(i,e.card_id,e.query_tag('ZONE_POSITION')) for i,e in state.entity_dict.items() if e.query_tag('ZONE')=='HAND']
  self.assertEqual(hand,[('40','CATA_489','1')])
