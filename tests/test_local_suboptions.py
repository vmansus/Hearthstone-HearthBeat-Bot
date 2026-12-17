import copy,unittest
from contextlib import nullcontext
from types import SimpleNamespace as NS
from unittest.mock import Mock,patch
from manual_controller import PlayCardAction,Target,ManualController,ClickExecutor
from src.suboption_sequence import SuboptionSequence
from src.flow.recommendation_flow import RecommendationFlow
from src.window_geometry import WindowGeometry
from src.recommendation_models import ActionKind,OcrEvidence,ValidationResult

class LocalSuboptionTests(unittest.TestCase):
 def setUp(self):
  self.g=WindowGeometry(5,(100,100,1100,700),144)
  self.state=NS(is_my_turn=True,is_end=False,game_num_turns_in_play=7,game_generation=1,
     discover_choice_count=None,general_choice_id=None,my_hand_cards=[NS(entity_id='source')],
     my_minions=[],my_locations=[],oppo_minions=[NS(entity_id='enemy',zone_pos=1)],oppo_locations=[],
     my_hero=NS(entity_id='hero'),oppo_hero=NS(entity_id='enemyhero'))
  self.ui=dict(width=1000,height=600,is_my_turn=True,selected_suboption='',target_mode=False,
    held_card=None,choice=dict(shown=True,suboption=True,parent=dict(entity_id='source'),cards=[
     dict(entity_id='wrong',card_id='TSC_650b',active=True,point=dict(x=300,y=250,z=20)),
     dict(entity_id='right',card_id='TSC_650a',active=True,point=dict(x=700,y=250,z=20))]))
  self.reader=Mock();self.reader.snapshot.side_effect=lambda _:copy.deepcopy(self.ui)
  self.clicks=Mock();self.controller=ManualController(executor=ClickExecutor(self.clicks))
  action=PlayCardAction(0,'CORE_TSC_650','SPELL',hand_entity_id='source')
  adapted=NS(manual_action=action,source_entity_id='source')
  self.seq=SuboptionSequence(NS(sub_option_card_id='TSC_650a'),adapted,self.state,
      NS(window_geometry=self.g),1,'k',0,live_reader=self.reader)
 def advance(self):return self.seq.advance(self.controller,self.state,self.g)
 def test_chooses_real_local_option_without_any_general_choice_log(self):
  self.assertFalse(self.advance())
  self.clicks.message_input.click.assert_called_once_with(5,(700,250),'left')
  self.controller.executor.click.choose_card.assert_not_called()
  self.ui['choice']['shown']=False;self.state.my_hand_cards=[]
  self.assertTrue(self.advance())
  self.assertTrue(self.advance());self.assertEqual(self.clicks.message_input.click.call_count,1)
 def test_existing_matching_modal_is_resumed_without_reclicking_source(self):
  self.seq.begin(self.controller,self.state);self.clicks.choose_card.assert_not_called()
 def test_held_spell_is_played_once_before_waiting_for_local_options(self):
  self.ui['choice']['shown']=False
  self.ui['held_card']={'entity_id':'source'}
  self.assertFalse(self.advance());self.assertFalse(self.advance())
  self.clicks.click_middle.assert_called_once()
  self.clicks.message_input.click.assert_not_called()
  self.ui['choice']['shown']=True
  self.assertFalse(self.advance())
  self.clicks.message_input.click.assert_called_once_with(5,(700,250),'left')
  self.ui['choice']['shown']=False;self.ui['held_card']=None
  self.assertTrue(self.advance())
 def test_card_still_in_hand_or_another_held_card_never_gets_play_click(self):
  self.ui['choice']['shown']=False
  for held in (None,{'entity_id':'another'}):
   self.ui['held_card']=held;self.assertFalse(self.advance())
  self.clicks.click_middle.assert_not_called()
  self.clicks.put_minion.assert_not_called()
 def test_other_modal_or_disabled_input_cannot_receive_an_opening_click(self):
  self.ui['held_card']={'entity_id':'source'}
  self.ui['choice']['suboption']=False
  self.assertFalse(self.advance())
  self.ui['choice']['shown']=False;self.ui['input_enabled']=False
  self.assertFalse(self.advance());self.clicks.click_middle.assert_not_called()
  self.ui['input_enabled']=True;self.assertFalse(self.advance())
  self.clicks.click_middle.assert_called_once()
 def test_minion_placement_opens_options_and_is_not_repeated_after_selection(self):
  self.seq.adapted.manual_action=PlayCardAction(0,'CARD','MINION',gap_index=0)
  self.ui['choice']['shown']=False;self.ui['held_card']={'entity_id':'source'}
  self.assertFalse(self.advance());self.assertFalse(self.advance())
  self.clicks.put_minion.assert_called_once_with(0,0)
  self.ui['choice']['shown']=True;self.assertFalse(self.advance())
  self.ui['selected_suboption']='right';self.assertFalse(self.advance())
  self.clicks.put_minion.assert_called_once();self.clicks.click_middle.assert_not_called()
  self.ui['choice']['shown']=False;self.ui['held_card']=None
  self.assertTrue(self.advance())
 def test_wrong_parent_never_receives_input(self):
  self.ui['choice']['parent']['entity_id']='another'
  with self.assertRaisesRegex(ValueError,'parent_changed'):self.advance()
  self.clicks.message_input.click.assert_not_called()
 def test_duplicate_missing_or_inactive_option_never_gets_arbitrary_click(self):
  for change in ('missing','duplicate','inactive'):
   self.setUp()
   if change=='missing':self.ui['choice']['cards']=[]
   if change=='duplicate':self.ui['choice']['cards'].append(copy.deepcopy(self.ui['choice']['cards'][1]))
   if change=='inactive':self.ui['choice']['cards'][1]['active']=False
   try:self.advance()
   except ValueError:pass
   self.clicks.message_input.click.assert_not_called()
 def test_waiting_option_animation_does_not_repeat_selection(self):
  self.advance();self.assertFalse(self.advance());self.assertEqual(self.clicks.message_input.click.call_count,1)
 def test_selected_local_option_is_not_clicked_again_after_recovery(self):
  self.ui['selected_suboption']='right'
  self.assertFalse(self.advance());self.clicks.message_input.click.assert_not_called()
 def test_target_is_sent_only_after_the_chosen_option_activates_target_mode(self):
  self.seq.adapted.manual_action=PlayCardAction(0,'CARD','SPELL',target=Target('enemy','minion',0,'enemy'))
  self.advance();self.controller.executor.choose_target=Mock()
  self.assertFalse(self.advance());self.controller.executor.choose_target.assert_not_called()
  self.ui['target_mode']=True;self.ui['selected_suboption']='right'
  self.assertTrue(self.advance());self.controller.executor.choose_target.assert_called_once()
 def test_geometry_change_and_offscreen_options_block_stale_input(self):
  for change in ('size','point'):
   self.setUp()
   if change=='size':self.ui['width']=999
   else:self.ui['choice']['cards'][1]['point']['x']=1000
   with self.assertRaises(ValueError):self.advance()
   self.clicks.message_input.click.assert_not_called()
 def test_pending_sequence_has_priority_over_an_incoming_special_choice(self):
  sequence=Mock();sequence.began=0;sequence.frame.window_geometry=self.g;sequence.advance.return_value=True
  flow=RecommendationFlow(NS(window_reader=lambda:self.g),None,None,lambda:(self.state,1),None,None,self.controller,clock=lambda:1)
  flow.pending_suboption=sequence;flow.special_actions=Mock();flow.special_actions.pending=None
  flow.run_player_turn_step()
  sequence.advance.assert_called_once_with(self.controller,self.state,self.g)
  flow.special_actions.start.assert_not_called()
 def test_failed_source_selection_does_not_leave_a_phantom_pending_choice(self):
  frame=NS(frame_id='f',pixels=None,exact_hash='same',payload={'optionId':1},window_geometry=self.g)
  capture=Mock();capture.capture.return_value=frame
  reader=Mock()
  def read(supplier,crop):
   supplier();return OcrEvidence('f',0,(),'choose one',1.0,'test','raw')
  reader.read.side_effect=read
  proposed=NS(action=ActionKind.PLAY_CARD,sub_option_card_id='TSC_650a',normalized_instruction='choose one')
  validator=Mock();validator.validate.return_value=ValidationResult.allow((self.seq.adapted,'key'))
  flow=RecommendationFlow(capture,reader,NS(parse=lambda *_:proposed),lambda:(self.state,1),
      lambda *_:self.seq.adapted,validator,self.controller)
  with patch.object(SuboptionSequence,'begin',side_effect=ValueError('source_changed')):
   result=flow.run_player_turn_step()
  self.assertIn('source_changed',result.diagnostics)
  self.assertIsNone(flow.pending_suboption)
