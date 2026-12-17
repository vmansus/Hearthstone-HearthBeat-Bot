import copy,unittest
from types import SimpleNamespace as NS
from unittest.mock import Mock
from contextlib import nullcontext
from src.special_action_flow import SpecialActionFlow,SpecialActionUnavailable
from src.window_geometry import WindowGeometry
from src.window_geometry import WindowUnavailable

def card(i,c,position=1,kind='MINION',zone='PLAY'):
 return dict(entity_id=i,card_id=c,position=position,card_type=kind,zone=zone,active=True,point=dict(x=100+100*position,y=520 if zone=='HAND' else 250,z=20))

class StructuredInteractionTests(unittest.TestCase):
 def setUp(self):
  self.src=card('src','CATA_477',kind='SPELL',zone='HAND');self.hand=card('h','JAIL_800',2,zone='HAND')
  self.enemy=card('e1','ENEMY',1);self.enemy2=card('e2','ENEMY2',2)
  self.ui=dict(width=1000,height=600,game_ready=True,is_my_turn=True,input_enabled=True,game_busy=False,
   option_id=10,hand=[self.src,self.hand],board=[],enemy_board=[self.enemy,self.enemy2],hero=None,enemy_hero=None,power=None,
   held_card=None,target_mode=False,selected_target=0,selected_source='src',selected_suboption='',answered_choice_ids=[],
   options=[dict(entity_id='src',error='NONE',targets=[])],choice=dict(shown=False,cards=[],id=0))
  self.reader=Mock();self.reader.snapshot.side_effect=lambda _:copy.deepcopy(self.ui)
  self.clicks=Mock();self.clicks.hearthstone_action_session.side_effect=lambda *_:nullcontext()
  self.g=WindowGeometry(5,(0,0,1000,600),120);self.now=0
  self.flow=SpecialActionFlow(self.reader,self.clicks,lambda:self.g,clock=lambda:self.now)
  self.state=NS(is_my_turn=True,is_end=False,game_generation=1,timeline_generation=0,game_num_turns_in_play=3)
 def start(self,**extra):
  self.action=dict(actionName='play_minion' if self.src['card_type']=='MINION' else 'play_special',card=dict(cardId=self.src['card_id'],ZONE_POSITION=1),**extra)
  self.frame=NS(frame_id='1',payload=dict(status=2,optionId=10,choiceId=-1,data=[self.action]))
  self.assertTrue(self.flow.handles(self.frame));self.flow.start(self.frame,self.state)
 def advance(self,frame=None):return self.flow.advance(self.state,frame)
 def finish_spell(self):
  self.ui.update(target_mode=False,held_card=None,option_id=11);self.ui['hand']=[self.hand]
  return self.advance()
 def test_hand_target_cast_then_arrow_then_server_receipt(self):
  self.start(target={'cardId':'JAIL_800','position':2})
  self.ui['held_card']=self.src;self.advance();self.clicks.click_middle.assert_called_once()
  self.ui['target_mode']=True;self.advance()
  self.assertEqual(self.flow.pending.target_step,1)
  self.clicks.message_input.click.assert_called_with(5,(300,520),'left')
  self.assertIsNotNone(self.flow.pending)
  self.finish_spell();self.assertIsNone(self.flow.pending)
  self.assertEqual(self.flow.events[-1]['proof'],'structured_steps_complete_and_server_options_advanced')
 def test_multiple_targets_wait_for_observed_client_transition(self):
  self.start(**{'opp-target':[{'cardId':'ENEMY','position':1},{'cardId':'ENEMY2','position':2}]})
  self.ui.update(held_card=self.src,target_mode=True)
  self.advance();self.advance();self.assertEqual(self.flow.pending.target_step,1)
  self.assertEqual(self.clicks.message_input.click.call_count,2)
  self.ui['selected_target']='e1';self.advance();self.assertEqual(self.flow.pending.target_step,2)
  self.assertEqual(self.clicks.message_input.click.call_count,3)
  self.finish_spell();self.assertIsNone(self.flow.pending)
 def test_target_replaced_before_second_arrow_is_not_clicked(self):
  self.start(**{'opp-target':[{'cardId':'ENEMY','position':1},{'cardId':'ENEMY2','position':2}]})
  self.ui.update(held_card=self.src,target_mode=True);self.advance()
  self.ui['selected_target']='e1';self.enemy2['entity_id']='replacement'
  with self.assertRaisesRegex(SpecialActionUnavailable,'target_changed'):self.advance()
  self.assertEqual(self.clicks.message_input.click.call_count,2)
 def test_illegal_client_target_is_not_clicked(self):
  self.start(**{'opp-target':{'cardId':'ENEMY','position':1}})
  self.ui.update(held_card=self.src,target_mode=True);self.enemy['target_legal']=False
  with self.assertRaisesRegex(SpecialActionUnavailable,'not_legal'):self.advance()
  self.assertEqual(self.clicks.message_input.click.call_count,1)
 def show_choice(self,instance,identity):
  self.ui['choice']=dict(shown=True,suboption=True,id=0,instance=instance,source='src',parent=dict(entity_id='src'),
    cards=[card(identity,identity,1)],selected=[],local_selected_ids=[])
  self.ui['selected_suboption']=''
 def test_three_selections_do_not_repeat_in_same_popup_or_finish_after_first(self):
  self.start(subOption=[{'cardId':k} for k in ('A','B','C')])
  self.ui['held_card']=self.src;self.advance()
  for index,k in enumerate(('A','B','C'),1):
   self.show_choice(index,k);self.advance();before=self.clicks.message_input.click.call_count
   self.ui['selected_suboption']=k;self.advance()
   self.assertEqual(self.clicks.message_input.click.call_count,before)
   self.assertEqual(self.flow.pending.selection_step,index)
  self.ui['choice']['shown']=False;self.finish_spell();self.assertIsNone(self.flow.pending)
 def test_updated_single_suboption_recommendations_bind_each_new_popup_once(self):
  self.start(subOption={'cardId':'A'});self.ui['held_card']=self.src;self.advance()
  self.show_choice(1,'A');self.advance()
  duplicate=NS(frame_id='2',payload=copy.deepcopy(self.frame.payload));self.advance(duplicate)
  self.assertEqual(len(self.flow.pending.selections),1)
  self.show_choice(2,'B');packet=copy.deepcopy(self.frame.payload);packet['data'][0]['subOption']={'cardId':'B'}
  self.advance(NS(frame_id='3',payload=packet));self.assertEqual(self.flow.pending.selection_step,2)
 def test_choose_both_completes_without_requiring_a_nonexistent_popup(self):
  self.start(subOption={'cardId':'A'});self.ui['held_card']=self.src;self.advance()
  self.ui['choose_both']=1;self.finish_spell();self.assertIsNone(self.flow.pending)
 def test_missing_popup_is_not_treated_as_choose_both_without_client_evidence(self):
  self.start(subOption={'cardId':'A'});self.ui['held_card']=self.src;self.advance()
  self.finish_spell();self.assertIsNotNone(self.flow.pending)
 def test_animation_time_does_not_consume_the_whole_interaction_deadline(self):
  self.start(subOption={'cardId':'A'});self.ui['game_busy']=True;self.advance()
  self.now=40;self.advance();self.assertIsNotNone(self.flow.pending)
  self.ui['game_busy']=False;self.advance();self.assertIsNotNone(self.flow.pending)
 def test_resize_uses_current_client_geometry_and_current_option_projection(self):
  self.start(subOption={'cardId':'A'});self.ui['held_card']=self.src;self.advance()
  self.g=WindowGeometry(5,(30,40,830,540),144);self.ui.update(width=800,height=500)
  self.show_choice(1,'A');self.ui['choice']['cards'][0]['point'].update(x=600,y=200)
  self.advance();self.clicks.message_input.click.assert_called_with(5,(600,200),'left')
 def test_network_followup_choice_requires_server_ack(self):
  self.start(subOption={'cardId':'A'});self.ui['held_card']=self.src;self.advance()
  self.show_choice(1,'A');self.advance()
  self.ui['held_card']=None;self.ui['hand']=[self.hand]
  self.ui['choice']=dict(shown=True,suboption=False,id=22,instance=1,cards=[card('opt','OPT')],selected=[],count_min=1,count_max=1)
  frame=NS(frame_id='2',payload=dict(status=2,choiceId=22,optionId=-1,data=[dict(actionName='choice',target=dict(cardId='OPT',position=1))]))
  self.advance(frame);self.ui['choice']['shown']=False;self.ui['option_id']=11
  self.advance();self.assertIsNotNone(self.flow.pending)
  self.ui['answered_choice_ids']=[22];self.advance();self.assertIsNone(self.flow.pending)
 def test_timeline_restore_cancels_pending_inputs(self):
  self.start(target={'cardId':'JAIL_800','position':2});self.state.timeline_generation=1
  self.advance();self.assertIsNone(self.flow.pending);self.assertEqual(self.clicks.message_input.click.call_count,1)

 def test_opponent_hand_is_selected_only_from_presented_choice(self):
  self.src.update(card_id='REV_959',card_type='MINION')
  self.start(**{'opp-target':{'zone':'HAND','position':1}})
  self.assertEqual(self.flow.pending.targets,(None,))
  self.ui['held_card']=self.src;self.advance();self.clicks.put_minion.assert_called_once()
  self.ui.update(held_card=None,hand=[self.hand])
  self.ui['choice']=dict(shown=True,suboption=False,id=30,instance=1,source='src',cards=[card('public','',zone='SETASIDE')],selected=[],count_min=1,count_max=1)
  self.advance();self.assertEqual(self.flow.pending.target_step,1)
  self.ui['choice']['shown']=False;self.ui['option_id']=11
  self.advance();self.assertIsNotNone(self.flow.pending)
  self.ui['answered_choice_ids']=[30];self.advance();self.assertIsNone(self.flow.pending)
 def test_magnetic_source_must_merge_into_intended_host(self):
  self.src.update(card_id='CORE_BOT_548',card_type='MINION')
  host=card('host','GVG_085',1);self.ui['board']=[host]
  self.start(position=1);self.assertEqual(self.flow.pending.magnetic_host,'host')
  self.ui['held_card']=self.src;self.advance();self.ui.update(held_card=None,hand=[self.hand],option_id=11)
  self.advance();self.assertIsNotNone(self.flow.pending)
  host['enchantments']=[dict(creator='src',attached='wrong')];self.advance();self.assertIsNotNone(self.flow.pending)
  host['enchantments']=[dict(creator='src',attached='host')];self.advance()
  self.assertEqual(self.flow.events[-1]['proof'],'magnetic_source_merged_into_intended_host')
 def test_magnetic_standalone_summon_is_not_reported_as_fusion(self):
  self.src.update(card_id='CORE_BOT_548',card_type='MINION')
  self.ui['board']=[card('host','GVG_085',1)]
  self.start(position=1);self.ui['held_card']=self.src;self.advance()
  self.ui.update(held_card=None,hand=[self.hand],option_id=11);self.ui['board'].append(self.src)
  with self.assertRaisesRegex(SpecialActionUnavailable,'not_merged'):self.advance()
 def test_old_god_fourth_ability_needs_used_tag_not_merely_options_change(self):
  god=card('god','BE_013',1);god.update(old_god=1,abilities_used=[1,0,0,0])
  self.ui['board']=[god];self.ui['options']=[dict(entity_id='god',error='NONE',targets=[])]
  a=dict(actionName='common_action',card=dict(cardId='BE_013',ZONE_POSITION=1),subOption=dict(cardId='FOURTH'))
  frame=NS(frame_id='1',payload=dict(status=2,optionId=10,choiceId=-1,data=[a]))
  self.flow.start(frame,self.state)
  self.show_choice(1,'FOURTH');self.ui['choice']['parent']['entity_id']='god';self.advance()
  self.ui['choice']['shown']=False;self.ui['option_id']=11;self.advance();self.assertIsNotNone(self.flow.pending)
  god['abilities_used']=[1,0,0,1];self.advance()
  self.assertEqual(self.flow.events[-1]['proof'],'old_god_ability_used_tag_and_options_advanced')
 def test_old_god_target_arrow_takes_priority_over_still_shown_skill_menu(self):
  god=card('god','BE_013',1);god.update(old_god=1,abilities_used=[0,1,0,1])
  self.ui['board']=[god];self.ui['options']=[dict(entity_id='god',error='NONE',targets=[])]
  action=dict(actionName='minion_attack',card=dict(cardId='BE_013'),subOption=dict(cardId='BE_013t3'),**{'opp-target':dict(cardId='ENEMY',position=1)})
  self.flow.start(NS(frame_id='1',payload=dict(status=2,optionId=10,choiceId=-1,data=[action])),self.state)
  self.show_choice(1,'BE_013t3');self.ui['choice']['parent']['entity_id']='god';self.advance()
  skill_id=self.ui['choice']['cards'][0]['entity_id']
  self.ui.update(target_mode=True,response_mode='OPTION_TARGET',selected_source='god',selected_suboption=skill_id)
  self.advance()
  self.assertEqual(self.flow.pending.target_step,1)
  self.clicks.message_input.click.assert_called_with(5,(200,250),'left')
  self.ui.update(target_mode=False,option_id=11);self.ui['choice']['shown']=False;god['abilities_used'][2]=1
  self.advance();self.assertIsNone(self.flow.pending)
  self.assertEqual(self.flow.events[-1]['proof'],'old_god_ability_used_tag_and_options_advanced')
 def test_unsent_skill_choice_rolls_back_selection_and_can_retry(self):
  god=card('god','BE_013',1);god.update(old_god=1,abilities_used=[0,0,0,0])
  self.ui['board']=[god];self.ui['options']=[dict(entity_id='god',error='NONE',targets=[])]
  action=dict(actionName='common_action',card=dict(cardId='BE_013'),subOption=dict(cardId='BE_013t1'))
  self.flow.start(NS(payload=dict(status=2,optionId=10,choiceId=-1,data=[action])),self.state)
  self.show_choice(1,'BE_013t1');self.ui['choice']['parent']['entity_id']='god'
  self.clicks.ui_reader=object();failure=WindowUnavailable('no hit');failure.input_sent=False;self.clicks.click_live_entity.side_effect=failure
  with self.assertRaises(WindowUnavailable):self.advance()
  self.assertEqual(self.flow.pending.selection_step,0);self.assertIsNone(self.flow.pending.choice_sent)
  self.clicks.click_live_entity.side_effect=None;self.advance()
  self.assertEqual(self.flow.pending.selection_step,1)
 def test_existing_god_target_mode_resumes_without_reclicking_source(self):
  god=card('god','BE_013',1);god.update(old_god=1,abilities_used=[0,1,0,1])
  self.ui['board']=[god];self.ui['options']=[dict(entity_id='god',error='NONE',targets=[])]
  self.show_choice(1,'BE_013t3');self.ui['choice']['parent']=god
  self.ui.update(target_mode=True,response_mode='OPTION_TARGET',selected_source='god',selected_suboption=self.ui['choice']['cards'][0]['entity_id'])
  action=dict(actionName='minion_attack',card=dict(cardId='BE_013'),subOption=dict(cardId='BE_013t3'),**{'opp-target':dict(cardId='ENEMY',position=1)})
  self.flow.start(NS(payload=dict(status=2,optionId=10,choiceId=-1,data=[action])),self.state)
  self.clicks.message_input.click.assert_not_called()
  self.advance();self.assertEqual(self.flow.pending.target_step,1)
  self.clicks.message_input.click.assert_called_once_with(5,(200,250),'left')
 def test_unsent_target_does_not_skip_to_next_target(self):
  self.start(**{'opp-target':{'cardId':'ENEMY','position':1}})
  self.ui.update(target_mode=True,held_card=self.src)
  self.clicks.ui_reader=object();failure=WindowUnavailable('no hit');failure.input_sent=False;self.clicks.click_live_entity.side_effect=failure
  with self.assertRaises(WindowUnavailable):self.advance()
  self.assertEqual(self.flow.pending.target_step,0);self.assertFalse(self.flow.pending.awaiting_target)
  self.clicks.click_live_entity.side_effect=None;self.advance();self.assertEqual(self.flow.pending.target_step,1)
 def test_box_minion_attack_with_cthun_suboption_routes_all_four_skills(self):
  for index in range(4):
   with self.subTest(skill=index+1):
    self.setUp()
    god=card('god','BE_013',2);god.update(old_god=1,abilities_used=[0,0,0,0])
    self.ui['board']=[god];self.ui['options']=[dict(entity_id='god',error='NONE',targets=[])]
    ability='BE_013t'+str(index+1)
    action=dict(actionName='minion_attack',card=dict(cardId='BE_013',ZONE_POSITION=2),subOption=dict(cardId=ability))
    frame=NS(frame_id='1',payload=dict(status=2,optionId=10,choiceId=-1,data=[action]))
    self.assertTrue(self.flow.handles(frame));self.flow.start(frame,self.state)
    self.show_choice(1,ability);self.ui['choice']['parent']['entity_id']='god';self.advance()
    self.ui['choice']['shown']=False;self.ui['option_id']=11;self.advance()
    self.assertIsNotNone(self.flow.pending)
    god['abilities_used'][index]=1;self.advance()
    self.assertIsNone(self.flow.pending)
    self.assertEqual(self.flow.events[-1]['proof'],'old_god_ability_used_tag_and_options_advanced')
 def test_normal_attack_does_not_enter_old_god_skill_flow(self):
  for source,sub in [('BE_013',None),('OTHER',dict(cardId='BE_013t1'))]:
   frame=NS(payload=dict(data=[dict(actionName='minion_attack',card=dict(cardId=source),subOption=sub)]))
   self.assertFalse(self.flow.handles(frame))
 def test_unsent_initial_source_is_revalidated_instead_of_waiting_ten_seconds(self):
  self.clicks.ui_reader=object()
  failure=WindowUnavailable('not hit');failure.input_sent=False
  self.clicks.click_live_entity.side_effect=failure
  with self.assertRaises(WindowUnavailable):self.start(**{'opp-target':{'cardId':'ENEMY','position':1}})
  self.assertIsNone(self.flow.pending);self.assertFalse(self.flow.blocked)
  self.assertEqual(self.flow.events[-1]['event'],'source_retryable')
  self.clicks.click_live_entity.side_effect=None
  self.flow.start(self.frame,self.state)
  self.assertIsNotNone(self.flow.pending)
  self.assertEqual(self.flow.events[-1]['event'],'input_submitted')
 def test_uncertain_initial_source_remains_pending_to_prevent_duplicate_click(self):
  self.clicks.ui_reader=object();self.clicks.click_live_entity.side_effect=WindowUnavailable('RPC timeout')
  with self.assertRaises(WindowUnavailable):self.start(**{'opp-target':{'cardId':'ENEMY','position':1}})
  self.assertIsNotNone(self.flow.pending)
  self.assertNotEqual(self.flow.events[-1]['event'],'source_retryable')
 def test_play_old_god_from_hand_finishes_without_spending_an_ability(self):
  god=card('god','BE_013',1,zone='HAND');god.update(old_god=1,abilities_used=[0,0,0,0])
  self.ui['hand']=[god];self.ui['options']=[dict(entity_id='god',error='NONE',targets=[])]
  action=dict(actionName='common_action',card=dict(cardId='BE_013',entityId='god'))
  self.flow.start(NS(payload=dict(status=2,optionId=10,choiceId=-1,data=[action])),self.state)
  self.ui['held_card']=god;self.advance();self.clicks.put_minion.assert_called_once()
  self.ui.update(held_card=None,hand=[],option_id=11)
  self.advance();self.assertIsNotNone(self.flow.pending)
  self.ui['board']=[dict(god,zone='PLAY')];self.advance()
  self.assertIsNone(self.flow.pending)
  self.assertEqual(self.flow.events[-1]['proof'],'old_god_played_to_board_and_options_advanced')
 def test_unavailable_old_god_option_does_not_send_an_extra_use(self):
  god=card('god','BE_013',1);god.update(old_god=1,abilities_used=[1,1,0,0])
  self.ui['board']=[god];self.ui['options']=[dict(entity_id='god',error='REQ_EXHAUSTED',targets=[])]
  a=dict(actionName='common_action',card=dict(cardId='BE_013'),subOption=dict(cardId='THIRD'))
  frame=NS(frame_id='1',payload=dict(status=2,optionId=10,choiceId=-1,data=[a]))
  self.assertEqual(self.flow.start(frame,self.state),'waiting_box_option')
  self.clicks.message_input.click.assert_not_called()

 def test_source_transform_from_shatter_cancels_old_held_card_command(self):
  self.start(target={'cardId':'JAIL_800','position':2});self.ui['held_card']=self.src
  self.src['card_id']='TRANSFORMED';self.advance()
  self.assertIsNone(self.flow.pending);self.clicks.click_middle.assert_not_called()
  self.assertEqual(self.flow.events[-1]['reason'],'source_transformed_in_hand')
 def test_pending_choice_target_arrow_is_not_mistaken_for_an_idle_client(self):
  self.start(**{'opp-target':{'cardId':'ENEMY','position':1}})
  self.ui.update(held_card=None,pending_choice_target=True,target_mode=False)
  self.advance();self.assertEqual(self.flow.pending.target_step,1)
 def test_native_legality_resolves_mixed_target_order_without_assuming_friendly_first(self):
  self.hand['target_legal']=False;self.enemy['target_legal']=True
  self.start(target={'cardId':'JAIL_800','position':2},**{'opp-target':{'cardId':'ENEMY','position':1}})
  self.ui.update(held_card=self.src,target_mode=True);self.advance()
  self.assertEqual(self.flow.pending.targets,('e1','h'))
  self.ui['selected_target']='e1';self.enemy['target_legal']=False;self.hand['target_legal']=True
  self.advance();self.assertEqual(self.flow.pending.target_step,2)
 def test_opponent_hand_reference_without_zone_is_not_bound_to_enemy_board(self):
  self.src.update(card_id='REV_959',card_type='MINION')
  self.start(**{'opp-target':{'position':1}})
  self.assertEqual(self.flow.pending.targets,(None,))
 def test_same_id_different_dark_gifts_use_actual_presented_choice_index(self):
  self.start(subOption={'cardId':'A'});self.ui['held_card']=self.src;self.advance()
  self.show_choice(1,'A');self.advance();self.ui['held_card']=None;self.ui['hand']=[self.hand]
  first=card('gift1','SAME',1);second=card('gift2','SAME',1);first['choice_index']=1;second['choice_index']=2
  self.ui['choice']=dict(shown=True,suboption=False,id=44,instance=2,source='src',cards=[first,second],selected=[],count_min=1,count_max=1)
  frame=NS(frame_id='2',payload=dict(status=2,choiceId=44,data=[dict(actionName='choice',target=dict(cardId='SAME',ZONE_POSITION=2))]))
  self.advance(frame)
  self.assertEqual(self.flow.pending.choice_sent[1],'gift2')

 def test_interactive_choice_does_not_wait_for_normal_turn_input_flag(self):
  self.start(subOption={'cardId':'A'});self.ui['held_card']=self.src;self.advance()
  self.show_choice(1,'A');self.ui.update(input_enabled=False,game_busy=True)
  self.ui['choice']['cards'][0]['choice_ready']=True
  self.advance();self.assertEqual(self.flow.pending.selection_step,1)
 def test_unready_choice_actor_is_not_submitted_or_consumed(self):
  self.start(subOption={'cardId':'A'});self.ui['held_card']=self.src;self.advance()
  self.show_choice(1,'A');self.ui['choice']['cards'][0]['choice_ready']=False
  self.advance();self.assertEqual(self.flow.pending.selection_step,0)
  self.assertEqual(self.clicks.message_input.click.call_count,1)
