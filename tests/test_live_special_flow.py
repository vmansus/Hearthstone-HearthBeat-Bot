import copy
from contextlib import nullcontext
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock,patch

import click
from manual_controller import ClickExecutor,Target
from src.special_action_flow import SpecialActionFlow,SpecialActionUnavailable,PendingSpecial
from src.window_geometry import WindowGeometry,WindowUnavailable


def card(entity,card_id,x=200,y=300,**fields):
    return dict(entity_id=entity,card_id=card_id,position=1,zone='PLAY',active=True,
                point=dict(x=x,y=y,z=20),cost=5,**fields)


class LiveSpecialFlowTests(unittest.TestCase):
    def setUp(self):
        self.ui=dict(width=1000,height=600,game_ready=True,is_my_turn=True,option_id=10,
            hand=[card('hand','HAND',300,550)],board=[card('source','SOURCE')],
            enemy_board=[card('enemy','ENEMY',500,200)],hero=card('hero','HERO'),power=None,
            enemy_hero=card('enemyhero','ENEMYHERO',500,150),deck_point=dict(x=850,y=350,z=20),
            deck_entity_ids=[],held_card=None,selected_source='',target_mode=False,
            options=[dict(entity_id='source',error='NONE',subs=[]),dict(entity_id='hand',error='NONE',subs=[])],
            choice=dict(shown=False,suboption=False,id=0,cards=[],selected=[],count_min=1,count_max=1))
        self.reader=Mock();self.reader.snapshot.side_effect=lambda _:copy.deepcopy(self.ui)
        self.clicks=Mock();self.clicks.hearthstone_action_session.side_effect=lambda *_:nullcontext()
        self.geometry=WindowGeometry(5,(100,200,1100,800),144)
        self.clock=0
        self.flow=SpecialActionFlow(self.reader,self.clicks,lambda:self.geometry,clock=lambda:self.clock)
        self.state=NS(is_my_turn=True,is_end=False,game_generation=1,game_num_turns_in_play=4)

    def test_first_snapshot_before_journal_and_after_directory_loss(self):
        from pathlib import Path
        import tempfile
        with tempfile.TemporaryDirectory() as root:
            self.flow.journal=Path(root)/'runtime'/'events.jsonl'
            trace=self.flow.journal.with_name('special-ui-latest.json')
            for _ in range(2):
                self.assertEqual(self.flow.snapshot(),(self.geometry,self.ui))
                self.assertTrue(trace.is_file())
                trace.unlink()
                trace.parent.rmdir()
                self.clock+=1

    def test_unwritable_diagnostics_preserve_snapshot_and_action(self):
        from pathlib import Path
        import tempfile
        with tempfile.TemporaryDirectory() as root:
            blocked=Path(root)/'runtime'
            blocked.write_text('blocked')
            self.flow.journal=blocked/'events.jsonl'
            with self.assertLogs('src.special_action_flow',level='WARNING') as log:
                self.assertEqual(self.flow.snapshot(),(self.geometry,self.ui))
                self.flow.record('confirmed',NS(action={'actionName':'choose'},key='key'))
            self.assertEqual(len(log.output),1)
            self.assertEqual(len(self.confirmed()),1)

    def start(self,kind,**args):
        action=dict(actionName=kind,**args)
        payload=dict(status=2,optionId=10,choiceId=-1,data=[action])
        return self.flow.start(NS(payload=payload),self.state)

    def advance(self):return self.flow.advance(self.state)

    def confirmed(self):return [e for e in self.flow.events if e['event']=='confirmed']

    def test_unsent_choice_does_not_enter_verify_or_record_submission(self):
        self.clicks.ui_reader=object()
        error=WindowUnavailable('未命中，未发送点击');error.input_sent=False
        self.clicks.click_live_entity.side_effect=error
        pending=PendingSpecial('k',dict(actionName='choice'),dict(choice=dict(display='Default')),4,1,0,'ability_choice')
        with self.assertRaises(WindowUnavailable):self.flow.press(pending,self.geometry,card('138','BE_013t1'),'ability_selected')
        self.assertEqual(pending.phase,'ability_choice')
        self.assertFalse(any(e['event']=='input_submitted' for e in self.flow.events))
        self.assertEqual(self.flow.events[-1]['event'],'input_not_sent')
        self.clicks.click_live_entity.side_effect=None
        self.flow.press(pending,self.geometry,card('138','BE_013t1'),'ability_selected')
        self.assertEqual(pending.phase,'ability_selected')
        self.assertEqual(self.flow.events[-1]['event'],'input_submitted')

    def test_uncertain_input_is_not_rolled_back_for_duplicate_retry(self):
        self.clicks.ui_reader=object();self.clicks.click_live_entity.side_effect=WindowUnavailable('RPC 未确认')
        pending=PendingSpecial('k',dict(actionName='choice'),dict(choice=dict(display='Default')),4,1,0,'ability_choice')
        with self.assertRaises(WindowUnavailable):self.flow.press(pending,self.geometry,card('138','BE_013t1'),'ability_selected')
        self.assertEqual(pending.phase,'ability_selected')

    def test_unsent_initial_prepare_can_retry_without_timeout_or_block(self):
        self.clicks.ui_reader=object()
        error=WindowUnavailable('not hit');error.input_sent=False
        self.clicks.click_live_entity.side_effect=error
        with self.assertRaises(WindowUnavailable):
            self.start('prepare',card=dict(cardId='HAND',ZONE_POSITION=1))
        self.assertIsNone(self.flow.pending)
        self.assertFalse(self.flow.blocked)
        self.assertFalse(self.confirmed())
        self.clock=11
        self.clicks.click_live_entity.side_effect=None
        self.start('prepare',card=dict(cardId='HAND',ZONE_POSITION=1))
        self.assertEqual(self.flow.pending.phase,'source_selected')
        self.assertFalse(self.flow.blocked)

    def test_uncertain_initial_prepare_remains_pending_for_receipt(self):
        self.clicks.ui_reader=object()
        self.clicks.click_live_entity.side_effect=WindowUnavailable('RPC status unknown')
        with self.assertRaises(WindowUnavailable):
            self.start('prepare',card=dict(cardId='HAND',ZONE_POSITION=1))
        self.assertIsNotNone(self.flow.pending)
        self.assertEqual(self.flow.pending.phase,'source_selected')

    def test_trade_selects_then_deck_then_requires_return_and_actual_draw(self):
        self.start('trade',card=dict(cardId='HAND',ZONE_POSITION=1),target=dict(cardId='HAND',position=1))
        self.assertEqual(self.clicks.message_input.click.call_count,1)
        self.advance();self.assertEqual(self.clicks.message_input.click.call_count,1)
        self.ui['held_card']=self.ui['hand'][0];self.advance()
        self.clicks.message_input.move.assert_called_with(5,(850,350))
        self.advance();self.assertEqual(self.clicks.message_input.click.call_count,1)
        self.ui['held_in_deck_action_area']=True;self.advance()
        self.clicks.message_input.click.assert_called_with(5,(850,350),'left')
        self.ui['option_id']=11;self.advance();self.assertFalse(self.confirmed())
        self.ui['hand']=[card('new','DRAWN')];self.advance();self.assertFalse(self.confirmed())
        self.ui['deck_entity_ids']=['hand'];self.advance()
        self.assertEqual(self.confirmed()[0]['proof'],'source_in_deck_and_new_hand_entity')
        self.assertEqual(self.clicks.message_input.click.call_count,2)

    def test_forge_needs_upgrade_tag_and_new_server_options(self):
        self.start('forge',card=dict(cardId='HAND',ZONE_POSITION=1))
        self.ui['held_card']=self.ui['hand'][0];self.advance()
        self.ui['held_in_deck_action_area']=True;self.advance()
        self.ui['hand'][0].update(card_id='FORGED',forged=1)
        self.advance();self.assertFalse(self.confirmed())
        self.ui['option_id']=11;self.advance();self.assertEqual(len(self.confirmed()),1)

    def test_prepare_checks_real_cost_even_if_card_id_is_unchanged(self):
        self.start('prepare',card=dict(cardId='HAND',ZONE_POSITION=1))
        self.ui['held_card']=self.ui['hand'][0];self.advance()
        self.ui['held_in_deck_action_area']=True;self.advance()
        self.ui['option_id']=11;self.advance();self.assertFalse(self.confirmed())
        self.ui['hand'][0]['cost']=2;self.advance();self.assertEqual(len(self.confirmed()),1)

    def open_ability(self):
        self.ui['choice']=dict(shown=True,suboption=True,id=0,source=7,parent=self.ui['board'][0],
            cards=[card('a','WRONG',100,250),card('b','ABILITY',350,250)],selected=[])
        self.advance()

    def test_titan_lost_source_click_recovers_only_before_suboption_mode(self):
        recover=self.clicks.open_live_minion_abilities=Mock(return_value={'handled':True})
        self.start('titan_power',card=dict(cardId='SOURCE'),subOption=dict(cardId='ABILITY'))
        self.ui.update(response_mode='OPTION',suboption_pending=False,input_enabled=True)
        self.clock=.7;self.advance();recover.assert_called_once()
        self.assertFalse(self.confirmed())
        self.ui.update(response_mode='SUB_OPTION',suboption_pending=True)
        self.clock=1.4;self.advance();recover.assert_called_once()
        self.open_ability();self.advance()
        self.assertEqual(self.flow.pending.clicked_id,'b')
    def test_existing_titan_menu_is_not_toggled_closed_by_source_click(self):
        self.ui['choice']=dict(shown=True,suboption=True,parent=self.ui['board'][0],id=0,cards=[card('b','ABILITY')],selected=[])
        self.start('titan_power',card=dict(cardId='SOURCE'),subOption=dict(cardId='ABILITY'))
        self.clicks.message_input.click.assert_not_called()
        self.advance();self.advance()
        self.clicks.message_input.click.assert_called_once_with(5,(200,300),'left')

    def test_skill_menu_recovery_never_uses_stale_or_enemy_turn_state(self):
        for changes in ({'option_id':11},{'game_busy':True},{'input_enabled':False},{'suboption_pending':True},{'response_mode':'SUB_OPTION'}):
            with self.subTest(changes=changes):
                self.setUp();recover=self.clicks.open_live_minion_abilities=Mock(return_value={'handled':True})
                self.start('titan_power',card=dict(cardId='SOURCE'),subOption=dict(cardId='ABILITY'))
                self.ui.update(response_mode='OPTION',suboption_pending=False,input_enabled=True);self.ui.update(changes)
                self.clock=.8;self.advance();recover.assert_not_called()

    def test_skill_menu_recovery_has_finite_attempt_budget(self):
        recover=self.clicks.open_live_minion_abilities=Mock(return_value={'handled':False})
        self.start('titan_power',card=dict(cardId='SOURCE'),subOption=dict(cardId='ABILITY'))
        self.ui.update(response_mode='OPTION',suboption_pending=False,input_enabled=True)
        for now in (.7,1.4,2.1,2.8):self.clock=now;self.advance()
        self.assertEqual(recover.call_count,2)

    def test_titan_local_suboption_requires_no_general_log_and_uses_live_target(self):
        self.ui['board'][0]['abilities_used']=[0,0,0,0]
        self.start('titan_power',card=dict(cardId='SOURCE',ZONE_POSITION=1),
            subOption=dict(cardId='ABILITY',ZONE_POSITION=99),oppTarget=dict(cardId='ENEMY',position=1))
        self.open_ability();self.advance()
        self.clicks.message_input.click.assert_called_with(5,(350,250),'left')
        self.advance();self.assertEqual(self.clicks.message_input.click.call_count,2)
        self.ui['choice']['shown']=False;self.ui['target_mode']=True;self.advance()
        self.clicks.message_input.click.assert_called_with(5,(500,200),'left')
        self.ui['option_id']=11;self.advance();self.assertFalse(self.confirmed())
        self.ui['board'][0]['abilities_used'][1]=1
        self.advance();self.assertEqual(len(self.confirmed()),1)

    def test_starship_must_select_launch_instead_of_stopping_after_source(self):
        self.ui['board'][0].update(starship=True,launchpad=1)
        self.start('launch_starship',card=dict(cardId='SOURCE',ZONE_POSITION=1))
        self.ui['options'][0]['subs']=[dict(entity_id='launch',error='NONE'),dict(entity_id='cancel',error='NONE')]
        self.ui['choice']=dict(shown=True,suboption=True,id=0,parent=self.ui['board'][0],source=7,
            cards=[card('cancel','CANCEL',150,250,name='取消'),card('launch','LAUNCH',700,250,name='发射星舰')],selected=[])
        self.advance();self.advance()
        self.clicks.message_input.click.assert_called_with(5,(700,250),'left')
        self.assertFalse(self.confirmed())
        self.ui['choice']['shown']=False;self.advance();self.ui['option_id']=11;self.advance()
        self.assertFalse(self.confirmed())
        self.ui['board'][0]['launchpad']=0;self.advance()
        self.assertEqual(len(self.confirmed()),1)

    def test_starship_custom_hud_waits_for_button_then_server_launch(self):
        self.ui['board'][0].update(starship=True,launchpad=1)
        self.ui['options'][0]['subs']=[dict(entity_id='launch',error='NONE')]
        self.start('launch_starship',card=dict(cardId='SOURCE',ZONE_POSITION=1))
        self.ui['starship_hud']=dict(shown=True,source_id='source',friendly=True,launch_entity_id='launch',can_launch=False,launch=dict(active=True,point=dict(x=700,y=350,z=20)))
        self.advance();self.assertEqual(self.clicks.message_input.click.call_count,1)
        self.ui['starship_hud']['can_launch']=True;self.advance()
        self.clicks.message_input.click.assert_called_with(5,(700,350),'left')
        self.advance();self.assertEqual(self.clicks.message_input.click.call_count,2)
        self.ui['option_id']=11;self.advance();self.assertFalse(self.confirmed())
        self.ui['board'][0]['launchpad']=0;self.advance()
        self.assertEqual(self.confirmed()[0]['proof'],'starship_launchpad_cleared_and_options_advanced')

    def test_starship_initial_click_waits_for_turn_transition_only(self):
        self.ui['board'][0].update(starship=True,launchpad=1)
        self.ui['options'][0]['subs']=[dict(entity_id='launch',error='NONE')]
        self.ui['end_turn_ready']=False
        self.assertEqual(self.start('launch_starship',card=dict(cardId='SOURCE')),
                         'game_animation_or_transition')
        self.assertIsNone(self.flow.pending)
        self.clicks.message_input.click.assert_not_called()
        self.ui['end_turn_ready']=True
        self.start('launch_starship',card=dict(cardId='SOURCE'))
        self.ui['end_turn_ready']=False
        self.ui['starship_hud']=dict(shown=True,source_id='source',friendly=True,
            launch_entity_id='launch',can_launch=True,
            launch=dict(active=True,point=dict(x=700,y=350,z=20)))
        self.advance()
        self.clicks.message_input.click.assert_called_with(5,(700,350),'left')

    def test_starship_hud_from_another_source_never_confirms(self):
        self.ui['board'][0].update(starship=True,launchpad=1)
        self.ui['options'][0]['subs']=[dict(entity_id='launch',error='NONE')]
        self.start('launch_starship',card=dict(cardId='SOURCE'))
        self.ui['starship_hud']=dict(shown=True,source_id='other',friendly=True,launch_entity_id='launch',can_launch=True)
        with self.assertRaisesRegex(SpecialActionUnavailable,'source_changed'):self.advance()
        self.assertEqual(self.clicks.message_input.click.call_count,1)

    def test_new_match_with_reused_entity_ids_cannot_confirm_old_input(self):
        self.start('trade',card=dict(cardId='HAND'))
        self.ui['held_card']=self.ui['hand'][0];self.advance()
        self.ui['held_in_deck_action_area']=True;self.advance()
        self.ui['deck_entity_ids']=['hand'];self.ui['hand']=[card('new','DRAWN')];self.ui['option_id']=11
        self.state.game_generation=2;self.advance()
        self.assertIsNone(self.flow.pending);self.assertFalse(self.confirmed())

    def test_common_action_supports_hero_hand_and_board_identity(self):
        for group,entity,identity in [('hero','hero','HERO'),('hand','hand','HAND'),('board','source','SOURCE')]:
            with self.subTest(group=group):
                self.setUp();self.ui['options'].append(dict(entity_id=entity,error='NONE',subs=[]))
                self.start('common_action',card=dict(cardId=identity,ZONE_POSITION=1))
                self.ui['option_id']=11;self.advance();self.advance()
                self.assertEqual(len(self.confirmed()),1)

    def test_played_hand_action_releases_its_followup_choice_without_timeout(self):
        self.ui['hand'][0]['zone']='HAND'
        self.start('common_action',card=dict(cardId='HAND'))
        self.flow.pending.phase='verify'
        self.ui['hand']=[]
        self.ui['option_id']=None
        self.ui['choice'].update(shown=True,source='hand',id=321)
        self.advance()
        self.assertIsNone(self.flow.pending)
        self.assertFalse(self.confirmed())
        self.assertEqual(self.flow.events[-1]['event'],'step_confirmed')

    def test_unrelated_choice_cannot_release_played_hand_action(self):
        self.ui['hand'][0]['zone']='HAND'
        self.start('common_action',card=dict(cardId='HAND'))
        self.flow.pending.phase='verify'
        self.ui['hand']=[];self.ui['option_id']=None
        self.ui['choice'].update(shown=True,source='other',id=321)
        self.advance()
        self.assertIsNotNone(self.flow.pending)
        self.assertFalse(self.confirmed())

    def open_selection(self,minimum=1,maximum=1):
        self.ui['choice']=dict(shown=True,suboption=False,id=123,source=4,
            cards=[card('a','A',100,200),card('b','B',850,450),card('c','C',500,300)],
            selected=[],count_min=minimum,count_max=maximum,
            confirm=dict(active=True,point=dict(x=500,y=550,z=20)))

    def test_choose_uses_current_card_identity_and_actual_position(self):
        self.open_selection();self.start('choose',card=dict(cardId='B',ZONE_POSITION=9))
        self.clicks.message_input.click.assert_called_once_with(5,(850,450),'left')
        self.ui['choice']['shown']=False;self.advance();self.assertFalse(self.confirmed())
        self.ui['option_id']=11;self.advance();self.assertEqual(len(self.confirmed()),1)

    def open_rewind(self,identity='TIME_000tb'):
        self.open_selection()
        self.ui['choice'].update(display='Rewind',cards=[card('rewind',identity,999,1)])
        self.ui['rewind']=dict(shown=True,id=123,closing=False,options=[
            dict(entity_id='rewind',card_id=identity,active=True,point=dict(x=700,y=400,z=20))])

    def test_rewind_and_keep_use_hud_hitboxes_not_hidden_card_actor(self):
        for identity in ('TIME_000ta','TIME_000tb'):
            with self.subTest(identity=identity):
                self.setUp();self.open_rewind(identity)
                self.start('choice',target=dict(cardId=identity))
                self.clicks.message_input.click.assert_called_once_with(5,(700,400),'left')
                self.advance();self.assertEqual(self.clicks.message_input.click.call_count,1)
                self.assertFalse(self.confirmed())
                self.ui['answered_choice_ids']=[123];self.advance();self.assertFalse(self.confirmed())
                self.ui['rewind']['shown']=False;self.ui['choice']['shown']=False
                self.ui['input_enabled']=True;self.ui['option_id']=11;self.advance()
                self.assertEqual(self.confirmed()[0]['proof'],'rewind_hud_closed_and_options_ready')

    def test_rewind_never_falls_back_to_fake_card_coordinates(self):
        for change in ({'shown':False},{'closing':True},{'options':[]}):
            with self.subTest(change=change):
                self.setUp();self.open_rewind();self.ui['rewind'].update(change)
                try:self.start('choice',target=dict(cardId='TIME_000tb'))
                except SpecialActionUnavailable:pass
                self.clicks.message_input.click.assert_not_called()

    def test_rewind_rejects_old_choice_and_wrong_button_identity(self):
        for field,value in (('id',999),('entity_id','stale'),('card_id','TIME_000ta')):
            with self.subTest(field=field):
                self.setUp();self.open_rewind()
                if field=='id':self.ui['rewind'][field]=value
                else:self.ui['rewind']['options'][0][field]=value
                with self.assertRaises(SpecialActionUnavailable):self.start('choice',target=dict(cardId='TIME_000tb'))
                self.clicks.message_input.click.assert_not_called()

    def test_rewind_reprojects_on_resize_before_any_click(self):
        self.open_rewind();self.ui['rewind']['options'][0]['active']=False
        self.start('choice',target=dict(cardId='TIME_000tb'))
        self.clicks.message_input.click.assert_not_called()
        self.ui['rewind']['options'][0].update(active=True,point=dict(x=500,y=300,z=20))
        self.advance();self.clicks.message_input.click.assert_called_once_with(5,(500,300),'left')

    def test_discard_multiselect_waits_for_each_toggle_then_confirms_once(self):
        self.open_selection(2,2)
        self.start('discard',card=[dict(cardId='A'),dict(cardId='C')])
        self.advance();self.assertEqual(self.clicks.message_input.click.call_count,1)
        self.ui['choice']['selected']=[self.ui['choice']['cards'][0]];self.advance()
        self.assertEqual(self.clicks.message_input.click.call_count,2)
        self.ui['choice']['selected']=[self.ui['choice']['cards'][0],self.ui['choice']['cards'][2]];self.advance()
        self.clicks.message_input.click.assert_called_with(5,(500,550),'left')
        self.advance();self.assertEqual(self.clicks.message_input.click.call_count,3)
        self.ui['choice']['shown']=False;self.ui['choice']['id']=0;self.ui['option_id']=11
        self.advance();self.assertEqual(len(self.confirmed()),1)

    def open_assembly(self):
        self.ui['option_id']=None
        self.ui['assemble']=dict(shown=True,id=123,source=90,target=card('result','PREVIEW'),
            selected_id='',submitted=False,closing=False,options=[
                dict(index=i,entity_id=str(i),card_id=('LEFT' if i<=2 else 'RIGHT'),
                     active=True,point=dict(x=(280 if i<=2 else 750),y=(250 if i%2 else 350),z=20))
                for i in range(1,5)],confirm=dict(active=True,point=dict(x=500,y=550,z=20)))

    def start_assembly(self,index=2,identity='LEFT'):
        return self.flow.start(NS(payload=dict(status=2,optionId=-1,choiceId=123,
            data=[dict(actionName='assemble',target=dict(cardId=identity,ZONE_POSITION=index))])),self.state)

    def test_assemble_duplicate_card_ids_selects_attribute_then_confirms_and_requires_visible_result(self):
        self.open_assembly();self.start_assembly()
        self.clicks.message_input.click.assert_called_once_with(5,(280,350),'left')
        self.advance();self.assertEqual(self.clicks.message_input.click.call_count,1)
        self.ui['assemble']['selected_id']='2';self.advance()
        self.clicks.message_input.click.assert_called_with(5,(500,550),'left')
        self.advance();self.assertEqual(self.clicks.message_input.click.call_count,2)
        self.ui['answered_choice_ids']=[123];self.ui['assemble']['shown']=False
        self.ui['assemble']['closing']=True;self.advance();self.assertFalse(self.confirmed())
        self.ui['assemble']['closing']=False;self.ui['option_id']=11
        self.advance();self.assertFalse(self.confirmed())
        self.ui['hand'].append(card('result','PREVIEW'));self.advance()
        self.assertEqual(self.confirmed()[0]['proof'],'assemble_server_ack_and_result_visible')

    def test_assemble_card_identity_mismatch_never_clicks(self):
        self.open_assembly()
        with self.assertRaisesRegex(SpecialActionUnavailable,'identity_mismatch'):self.start_assembly(identity='RIGHT')
        self.clicks.message_input.click.assert_not_called()

    def test_assemble_timeout_default_is_not_our_success(self):
        self.open_assembly();self.start_assembly()
        self.ui['answered_choice_ids']=[123];self.ui['assemble']['shown']=False
        self.ui['option_id']=11;self.ui['hand'].append(card('result','PREVIEW'));self.advance()
        self.assertFalse(self.confirmed());self.assertIsNone(self.flow.pending)
        self.assertEqual(self.clicks.message_input.click.call_count,1)

    def test_assemble_followup_modal_releases_step_without_claiming_finished(self):
        self.open_assembly();self.start_assembly();self.ui['assemble']['selected_id']='2';self.advance()
        self.ui['answered_choice_ids']=[123];self.ui['assemble']['id']=124
        self.advance();self.assertIsNone(self.flow.pending);self.assertFalse(self.confirmed())
        self.assertEqual(self.flow.events[-1]['event'],'step_confirmed')

    def test_deck_drop_waits_for_held_card_inside_actual_action_collider(self):
        self.ui['deck_action_point']=dict(x=900,y=330,z=20)
        self.start('prepare',card=dict(cardId='HAND'))
        self.ui['held_card']=self.ui['hand'][0];self.advance()
        self.clicks.message_input.move.assert_called_once_with(5,(900,330))
        self.advance();self.assertEqual(self.clicks.message_input.click.call_count,1)
        self.ui['held_in_deck_action_area']=True;self.advance()
        self.clicks.message_input.click.assert_called_with(5,(900,330),'left')

    def test_deck_collider_outside_viewport_uses_visible_point_and_client_hit_confirmation(self):
        self.ui['deck_action_point']=dict(x=1385,y=253,z=16)
        self.start('prepare',card=dict(cardId='HAND'))
        self.ui['held_card']=self.ui['hand'][0];self.advance()
        self.clicks.message_input.move.assert_called_once_with(5,(999,253))
        self.advance();self.assertEqual(self.clicks.message_input.click.call_count,1)
        self.ui['held_in_deck_action_area']=True;self.advance()
        self.clicks.message_input.click.assert_called_with(5,(999,253),'left')

    def test_server_chosen_ack_confirms_without_requiring_options_to_change(self):
        self.open_selection();self.ui['answered_choice_ids']=[]
        self.start('choice',target=dict(cardId='B'))
        self.ui['answered_choice_ids']=[123];self.ui['choice']['shown']=False
        self.advance()
        self.assertEqual(self.confirmed()[0]['proof'],'server_entities_chosen_confirmed')

    def test_already_answered_choice_never_clicks_again_or_holds_pending(self):
        self.open_selection();self.ui['answered_choice_ids']=[123]
        self.start('choose',card=dict(cardId='B'))
        self.assertIsNone(self.flow.pending)
        self.clicks.message_input.click.assert_not_called()

    def test_stale_turn_no_source_option_or_hidden_choice_never_clicks(self):
        self.state.is_my_turn=False;self.start('trade',card=dict(cardId='HAND'))
        self.clicks.message_input.click.assert_not_called()
        self.state.is_my_turn=True;self.ui['options']=[];self.start('trade',card=dict(cardId='HAND'))
        self.clicks.message_input.click.assert_not_called()
        self.start('choose',card=dict(cardId='A'));self.clicks.message_input.click.assert_not_called()

    def test_uncertain_input_is_never_blindly_repeated_after_timeout(self):
        self.start('trade',card=dict(cardId='HAND'))
        self.clock=11;self.advance();self.start('trade',card=dict(cardId='HAND'))
        self.clicks.message_input.click.assert_called_once()
        self.assertFalse(self.confirmed())

    def test_changed_window_dimensions_prevent_click(self):
        self.ui['width']=900
        with self.assertRaisesRegex(SpecialActionUnavailable,'ui_geometry_changed'):
            self.start('trade',card=dict(cardId='HAND'))
        self.clicks.message_input.click.assert_not_called()


    def test_rewind_snapshot_is_a_step_not_a_completed_transaction(self):
        self.open_rewind();self.start('choice',target=dict(cardId='TIME_000tb'))
        self.state.timeline_generation=1
        self.ui['choice']['shown']=False;self.ui['rewind']['closing']=True
        self.ui['input_enabled']=False;self.ui['option_id']=11
        self.advance()
        self.assertFalse(self.confirmed());self.assertIsNone(self.flow.pending)
        self.assertEqual(self.flow.events[-1]['proof'],'rewind_snapshot_restored')
        self.assertEqual(self.flow.events[-1]['event'],'step_confirmed')

    def test_reused_choice_id_after_restore_is_not_suppressed_by_dedup(self):
        self.open_rewind();self.start('choice',target=dict(cardId='TIME_000tb'))
        self.state.timeline_generation=1;self.advance()
        self.ui['rewind']['closing']=False
        self.start('choice',target=dict(cardId='TIME_000tb'))
        self.assertEqual(self.clicks.message_input.click.call_count,2)

    def test_forced_keep_after_restore_requires_unique_active_client_choice(self):
        self.state.timeline_generation=1;self.open_rewind('TIME_000ta')
        self.ui['input_enabled']=True
        self.start('choice',target=dict(cardId='TIME_000tb'))
        self.clicks.message_input.click.assert_called_once_with(5,(700,400),'left')
        self.assertTrue(self.flow.pending.rewind_followup)
        self.assertTrue(any(e['event']=='forced_rewind_confirmation' for e in self.flow.events))

    def test_stale_rewind_recommendation_never_overrides_a_second_legal_choice(self):
        self.state.timeline_generation=1;self.open_rewind('TIME_000ta');self.ui['input_enabled']=True
        self.ui['rewind']['options'].append(dict(entity_id='second',card_id='TIME_000tb',active=True))
        with self.assertRaises(SpecialActionUnavailable):self.start('choice',target=dict(cardId='TIME_000tb'))
        self.clicks.message_input.click.assert_not_called()

    def test_closing_rewind_hud_cannot_be_confirmed_by_option_change(self):
        self.open_rewind();self.start('choice',target=dict(cardId='TIME_000tb'))
        self.ui['choice']['shown']=False;self.ui['option_id']=11
        self.ui['rewind']['closing']=True;self.advance()
        self.assertFalse(self.confirmed());self.assertIsNotNone(self.flow.pending)

    def test_forced_keep_is_available_even_when_normal_cards_and_game_input_are_hidden(self):
        self.state.timeline_generation=1;self.open_rewind('TIME_000ta')
        self.ui['choice'].update(shown=False,cards=[])
        self.ui['input_enabled']=False
        self.start('choice',target=dict(cardId='TIME_000tb'))
        self.clicks.message_input.click.assert_called_once_with(5,(700,400),'left')
        self.assertTrue(self.flow.pending.rewind_followup)


    def test_rewind_missing_hud_during_transition_is_not_success_when_input_is_disabled(self):
        self.open_rewind();self.start('choice',target=dict(cardId='TIME_000tb'))
        self.ui['choice']['shown']=False;self.ui['option_id']=11
        self.ui['rewind']['shown']=False;self.ui['input_enabled']=False
        self.advance();self.assertFalse(self.confirmed());self.assertIsNotNone(self.flow.pending)


class PreciseTargetTests(unittest.TestCase):
    def test_new_location_rechecks_moving_center_without_clicking_stale_point(self):
        def frame(x,option):
            return dict(width=1000,height=600,option_id=option,moused_entity_id='8',
                        board=[card('8','BE_561',x,300,card_type='LOCATION')])
        geometry=WindowGeometry(10,(0,0,1000,600),96)
        for option in (11,12):
            reader=Mock();bridge=Mock()
            reader.snapshot.side_effect=[frame(500,11),frame(475,11),frame(475,option)]
            with patch.object(click,'ui_reader',reader),patch.object(click,'message_input',bridge),patch.object(click,'get_HS_hwnd',return_value=10),patch.object(click,'read_window_geometry',return_value=geometry):
                if option==11:
                    click.click_live_entity('8')
                    bridge.click.assert_called_once_with(10,(475,300),'left')
                else:
                    with self.assertRaises(WindowUnavailable):click.click_live_entity('8')
                    bridge.click.assert_not_called()

    def test_hand_standin_center_miss_still_tries_card_upper_area(self):
        target=dict(card('30','TTN_932',950,330),zone='HAND',hand_hit_point=dict(x=500,y=550,z=20))
        ui=dict(width=1000,height=600,board=[],enemy_board=[],hand=[target])
        bridge=Mock();reader=Mock();geometry=WindowGeometry(10,(0,0,1000,600),96)
        reader.snapshot.side_effect=lambda _:dict(ui,moused_entity_id='30' if bridge.move.call_args and bridge.move.call_args.args[1][1]<530 else '')
        with patch.object(click,'ui_reader',reader),patch.object(click,'message_input',bridge),patch.object(click,'get_HS_hwnd',return_value=10),patch.object(click,'read_window_geometry',return_value=geometry):click.click_live_entity('30')
        bridge.click.assert_called_once_with(10,(500,514),'left')

    def test_hand_standin_point_beats_enlarged_preview_position(self):
        target=dict(card('30','TTN_932',950,330),zone='HAND',hand_hit_point=dict(x=500,y=550,z=20))
        ui=dict(width=1000,height=600,board=[],enemy_board=[],hand=[target],moused_entity_id='',input_diagnostics=dict(card_raycast=True,raycast_entity_id='30'))
        reader=Mock();reader.snapshot.return_value=ui
        bridge=Mock();geometry=WindowGeometry(10,(0,0,1000,600),96)
        with patch.object(click,'ui_reader',reader),patch.object(click,'message_input',bridge),patch.object(click,'get_HS_hwnd',return_value=10),patch.object(click,'read_window_geometry',return_value=geometry):click.click_live_entity('30')
        bridge.move.assert_called_once_with(10,(500,550))
        bridge.click.assert_called_once_with(10,(500,550),'left')

    def test_hand_card_native_entity_hit_does_not_require_hover_cache(self):
        target=dict(card('30','TTN_932',500,550),zone='HAND')
        ui=dict(width=1000,height=600,board=[],enemy_board=[],hand=[target],moused_entity_id='',input_diagnostics=dict(card_raycast=True,raycast_entity_id='30'))
        reader=Mock();reader.snapshot.return_value=ui
        bridge=Mock();geometry=WindowGeometry(10,(0,0,1000,600),96)
        with patch.object(click,'ui_reader',reader),patch.object(click,'message_input',bridge),patch.object(click,'get_HS_hwnd',return_value=10),patch.object(click,'read_window_geometry',return_value=geometry):click.click_live_entity('30')
        bridge.click.assert_called_once()

    def test_other_native_hand_entity_is_never_clicked(self):
        target=dict(card('30','TTN_932',500,550),zone='HAND')
        ui=dict(width=1000,height=600,board=[],enemy_board=[],hand=[target],moused_entity_id='',input_diagnostics=dict(card_raycast=True,raycast_entity_id='31'))
        reader=Mock();reader.snapshot.return_value=ui
        bridge=Mock();geometry=WindowGeometry(10,(0,0,1000,600),96)
        with patch.object(click,'ui_reader',reader),patch.object(click,'message_input',bridge),patch.object(click,'get_HS_hwnd',return_value=10),patch.object(click,'read_window_geometry',return_value=geometry):
            with self.assertRaises(WindowUnavailable):click.click_live_entity('30')
        bridge.click.assert_not_called()
    def test_presented_choice_uses_popup_actor_instead_of_same_hand_entity(self):
        popup=card('option','M',500,300)
        base=dict(width=1000,height=600,enemy_board=[],board=[],hand=[card('option','M',100,550)],
                  choice=dict(shown=True,cards=[popup]),moused_entity_id='option')
        reader=Mock();reader.snapshot.return_value=base
        bridge=Mock();geometry=WindowGeometry(10,(0,0,1000,600),96)
        with patch.object(click,'ui_reader',reader),patch.object(click,'message_input',bridge),patch.object(click,'get_HS_hwnd',return_value=10),patch.object(click,'read_window_geometry',return_value=geometry):
            click.click_live_entity('option')
        bridge.click.assert_called_once_with(10,(500,300),'left')

    def test_popup_native_actor_hit_works_without_regular_hover_entity(self):
        popup=card('138','BE_013t1',301,331,choice_ready=True,actor_instance=-91,hit_point=dict(x=315,y=320,z=20))
        ui=dict(width=1000,height=600,board=[],enemy_board=[],hand=[],choice=dict(shown=True,id=7,cards=[popup]),moused_entity_id='',input_diagnostics=dict(card_raycast=True,raycast_actor_instance=-91))
        reader=Mock();reader.snapshot.return_value=ui
        bridge=Mock();geometry=WindowGeometry(10,(0,0,1000,600),96)
        with patch.object(click,'ui_reader',reader),patch.object(click,'message_input',bridge),patch.object(click,'get_HS_hwnd',return_value=10),patch.object(click,'read_window_geometry',return_value=geometry):click.click_live_entity('138')
        bridge.click.assert_called_once_with(10,(315,320),'left')

    def test_alternate_popup_actor_bound_to_same_entity_is_accepted(self):
        popup=card('138','BE_013t1',301,331,choice_ready=True,actor_instance=-91)
        ui=dict(width=1000,height=600,board=[],enemy_board=[],hand=[],choice=dict(shown=True,id=7,cards=[popup]),moused_entity_id='',input_diagnostics=dict(card_raycast=True,raycast_actor_instance=-92,raycast_entity_id='138'))
        reader=Mock();reader.snapshot.return_value=ui
        bridge=Mock();geometry=WindowGeometry(10,(0,0,1000,600),96)
        with patch.object(click,'ui_reader',reader),patch.object(click,'message_input',bridge),patch.object(click,'get_HS_hwnd',return_value=10),patch.object(click,'read_window_geometry',return_value=geometry):click.click_live_entity('138')
        bridge.click.assert_called_once_with(10,(301,331),'left')

    def test_wrong_popup_actor_rejects_stale_matching_hover_id(self):
        popup=card('138','BE_013t1',301,331,choice_ready=True,actor_instance=-91)
        ui=dict(width=1000,height=600,board=[],enemy_board=[],hand=[],choice=dict(shown=True,id=7,cards=[popup]),moused_entity_id='138',input_diagnostics=dict(card_raycast=True,raycast_actor_instance=-92))
        reader=Mock();reader.snapshot.return_value=ui
        bridge=Mock();geometry=WindowGeometry(10,(0,0,1000,600),96)
        with patch.object(click,'ui_reader',reader),patch.object(click,'message_input',bridge),patch.object(click,'get_HS_hwnd',return_value=10),patch.object(click,'read_window_geometry',return_value=geometry):
            with self.assertRaises(WindowUnavailable) as failure:click.click_live_entity('138')
        self.assertIs(failure.exception.input_sent,False);bridge.click.assert_not_called()

    def test_manually_closed_choice_cannot_click_same_entity_after_it_moves_to_hand(self):
        popup=card('138','BE_013t1',301,331)
        before=dict(width=1000,height=600,board=[],enemy_board=[],hand=[],choice=dict(shown=True,id=7,cards=[popup]),moused_entity_id='')
        after=copy.deepcopy(before);after.update(hand=[popup],choice=dict(shown=False,id=7,cards=[]),moused_entity_id='138')
        reader=Mock();reader.snapshot.side_effect=[before,after]
        bridge=Mock();geometry=WindowGeometry(10,(0,0,1000,600),96)
        with patch.object(click,'ui_reader',reader),patch.object(click,'message_input',bridge),patch.object(click,'get_HS_hwnd',return_value=10),patch.object(click,'read_window_geometry',return_value=geometry):
            with self.assertRaisesRegex(WindowUnavailable,'选牌界面已变化'):click.click_live_entity('138')
        bridge.click.assert_not_called()

    def test_overlapping_hero_hit_is_rejected_before_trying_another_point(self):
        target=card('minion','M',500,200)
        base=dict(width=1000,height=600,enemy_board=[target],board=[],hand=[],moused_entity_id='hero')
        matched=copy.deepcopy(base);matched['moused_entity_id']='minion'
        reader=Mock();reader.snapshot.side_effect=[base,base,base,matched]
        bridge=Mock();geometry=WindowGeometry(10,(0,0,1000,600),96)
        with patch.object(click,'ui_reader',reader),patch.object(click,'message_input',bridge),patch.object(click,'get_HS_hwnd',return_value=10),patch.object(click,'read_window_geometry',return_value=geometry):
            click.click_live_entity('minion')
        self.assertEqual(bridge.move.call_count,2)
        bridge.click.assert_called_once_with(10,(489,200),'left')

    def test_wrong_hit_never_becomes_an_attack_click(self):
        reader=Mock();reader.snapshot.return_value=dict(width=1000,height=600,enemy_board=[card('minion','M',500,200)],board=[],hand=[],moused_entity_id='hero')
        bridge=Mock();geometry=WindowGeometry(10,(0,0,1000,600),96)
        with patch.object(click,'ui_reader',reader),patch.object(click,'message_input',bridge),patch.object(click,'get_HS_hwnd',return_value=10),patch.object(click,'read_window_geometry',return_value=geometry):
            with self.assertRaises(WindowUnavailable):click.click_live_entity('minion')
        bridge.click.assert_not_called()

    def test_attack_executor_preserves_source_and_target_entity_identity(self):
        module=Mock();module.__dict__['ui_reader']=Mock()
        executor=ClickExecutor(module)
        executor._attack(Target('friendly','minion',0,'source'),Target('enemy','minion',1,'target'),2,3)
        self.assertEqual([c.args[0] for c in module.click_live_entity.call_args_list],['source','target'])



class PreciseHandTests(unittest.TestCase):
    def test_hand_source_uses_current_entity_instead_of_reference_coordinates(self):
        reader=Mock();reader.snapshot.return_value=dict(hand=[dict(position=1,entity_id='hand-real')],held_card=None)
        with patch.object(click,'ui_reader',reader),patch.object(click,'message_input',Mock()),patch.object(click,'click_live_entity') as entity,patch.object(click,'left_click') as fixed:
            click.choose_card(0,1)
            entity.assert_called_once_with('hand-real');fixed.assert_not_called()

    def test_hand_change_blocks_stale_source(self):
        reader=Mock();reader.snapshot.return_value=dict(hand=[],held_card=None)
        with patch.object(click,'ui_reader',reader),patch.object(click,'message_input',Mock()),patch.object(click,'click_live_entity') as entity:
            with self.assertRaises(WindowUnavailable):click.choose_card(0,1)
            entity.assert_not_called()

    def test_already_held_card_is_not_toggled_off(self):
        reader=Mock();reader.snapshot.return_value=dict(hand=[dict(position=1,entity_id='h')],held_card=dict(entity_id='h'))
        with patch.object(click,'ui_reader',reader),patch.object(click,'message_input',Mock()),patch.object(click,'click_live_entity') as entity:
            click.choose_card(0,1)
            entity.assert_not_called()

