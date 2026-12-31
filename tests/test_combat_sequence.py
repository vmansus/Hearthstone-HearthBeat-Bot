import copy
from contextlib import redirect_stdout
from io import StringIO
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock
from src.recommendation_models import OcrEvidence,ProposedAction,ValidationResult

from src.combat_sequence import CombatSequence
from src.flow.recommendation_flow import RecommendationFlow
from src.window_geometry import WindowGeometry,WindowUnavailable
from src.recommendation_models import ActionKind


class CombatSequenceTests(unittest.TestCase):
    def setUp(self):
        self.geometry=WindowGeometry(1,(0,0,1200,800),144)
        self.ui=dict(width=1200,height=800,is_my_turn=True,game_ready=True,
            input_enabled=True,game_busy=False,target_mode=False,selected_source='',selected_target=None,
            board=[dict(entity_id='10')],enemy_board=[dict(entity_id='20',target_legal=False)])
        self.reader=NS(snapshot=lambda _:copy.deepcopy(self.ui))
        self.clicks=Mock()
        self.before=NS(is_my_turn=True,is_end=False,game_generation=1,timeline_generation=0,
            game_num_turns_in_play=4,my_minions=[NS(entity_id='10',num_attacks_this_turn=0)],
            oppo_minions=[NS(entity_id='20')],my_hero=None,oppo_hero=None)
        self.adapted=NS(source_entity_id='10',target_entity_id='20',postcondition='combat_state_changed')
        self.frame=NS(window_geometry=self.geometry,pixels=None,exact_hash='old')
        self.proposed=NS(normalized_instruction='attack',turn_number=4,action=ActionKind.ATTACK)
        self.sequence=CombatSequence(self.proposed,self.adapted,self.frame,self.before,1,'key',0)

    def selected(self):
        self.ui.update(target_mode=True,selected_source='10')
        self.ui['enemy_board'][0]['target_legal']=True

    def tick(self,now=0,geometry=None):
        return self.sequence.advance(self.reader,self.clicks,geometry or self.geometry,now)

    def test_ready_selection_has_no_extra_wait_or_source_click(self):
        self.selected();self.tick()
        self.clicks.click_live_entity.assert_called_once_with('20')
        self.assertEqual(self.sequence.phase,'target_pending')

    def test_normal_source_ack_can_send_target_in_same_tick(self):
        self.clicks.click_live_entity.side_effect=lambda identity:self.selected() if identity=='10' else None
        self.tick()
        self.assertEqual([x.args[0] for x in self.clicks.click_live_entity.call_args_list],['10','20'])
        self.clicks.cancel_click.assert_not_called()

    def test_delayed_selection_does_not_toggle_source(self):
        self.tick()
        for now in (.1,.2,.4):self.tick(now)
        self.clicks.click_live_entity.assert_called_once_with('10')
        self.selected();self.tick(.5)
        self.assertEqual([x.args[0] for x in self.clicks.click_live_entity.call_args_list],['10','20'])

    def test_cleared_arrow_waits_for_combat_log_without_reselection(self):
        self.selected();self.tick()
        self.ui.update(target_mode=False,selected_source='')
        for now in (.2,1.3,2,4,8):self.tick(now)
        self.clicks.click_live_entity.assert_called_once_with('20')

    def test_only_unaccepted_target_is_retried_and_only_while_legal(self):
        self.selected();self.tick();self.tick(.3);self.tick(.8)
        self.assertEqual([x.args[0] for x in self.clicks.click_live_entity.call_args_list],['20','20'])
        self.ui['selected_target']='20'
        self.tick(3);self.tick(8)
        self.assertEqual(self.clicks.click_live_entity.call_count,2)

    def test_target_hit_miss_keeps_source_selection(self):
        self.selected()
        error=WindowUnavailable('target raycast not ready');error.input_sent=False
        self.clicks.click_live_entity.side_effect=[error,None]
        self.tick();self.tick(.2)
        self.assertEqual([x.args[0] for x in self.clicks.click_live_entity.call_args_list],['20','20'])
        self.clicks.cancel_click.assert_not_called()

    def test_unknown_target_delivery_does_not_restart_whole_attack(self):
        self.selected();self.clicks.click_live_entity.side_effect=RuntimeError('delivery unknown')
        self.tick();self.ui.update(target_mode=False,selected_source='')
        self.tick(3)
        self.clicks.click_live_entity.assert_called_once_with('20')

    def test_wrong_source_illegal_target_and_animation_never_click(self):
        for change in (dict(selected_source='other'),dict(game_busy=True),dict(input_enabled=False),
                       dict(held_card=dict(entity_id='card')),dict(choice=dict(shown=True))):
            with self.subTest(change=change):
                self.setUp();self.selected();self.ui.update(change);self.tick()
                self.clicks.click_live_entity.assert_not_called()
        self.setUp();self.selected();self.ui['enemy_board'][0]['target_legal']=False;self.tick()
        self.clicks.click_live_entity.assert_not_called()

    def test_resize_uses_live_projection_and_changed_handle_is_rejected(self):
        self.selected();self.ui.update(width=800,height=600)
        self.tick(0,WindowGeometry(1,(0,0,800,600),192))
        self.clicks.click_live_entity.assert_called_once_with('20')
        self.setUp();self.tick(0,WindowGeometry(2,(0,0,1200,800),144))
        self.clicks.click_live_entity.assert_not_called()

    def test_attempts_are_bounded_and_timeout_warns_once(self):
        for now in (0,1,3,5,8):self.tick(now)
        self.assertEqual(self.clicks.click_live_entity.call_count,3)
        stream=StringIO()
        with redirect_stdout(stream):
            self.tick(11);self.tick(12);self.tick(15)
        self.assertEqual(stream.getvalue().count('[WARN]'),1)
        self.assertEqual(self.clicks.click_live_entity.call_count,3)

    def test_confirmation_clears_pending_even_after_long_delay_without_ui_query(self):
        self.sequence.retry_limited=True
        after=copy.deepcopy(self.before);after.my_minions[0].num_attacks_this_turn=1
        capture=Mock();controller=Mock()
        flow=RecommendationFlow(capture,None,None,None,None,None,controller)
        flow.pending_attack=self.sequence
        result=flow._advance_attack(after,2)
        self.assertIsNone(flow.pending_attack)
        self.assertEqual(result.diagnostics,'waiting_recommendation_update')
        controller.executor.click.ui_reader.snapshot.assert_not_called()
        capture.capture.assert_not_called()

    def test_turn_and_timeline_changes_abandon_sequence_without_input(self):
        for field,value in (('is_my_turn',False),('is_end',True),('game_generation',2),
                            ('timeline_generation',1),('game_num_turns_in_play',6)):
            after=copy.deepcopy(self.before);setattr(after,field,value)
            self.assertFalse(self.sequence.same_turn(after))

    def test_flow_dispatch_and_delayed_combat_do_not_replay_pair_after_old_timeout(self):
        capture=NS(capture=lambda:self.frame,crop_recommendation=lambda frame:None,window_reader=lambda:self.geometry)
        self.frame.frame_id='frame'
        def read(supplier,crop):
            supplier();return OcrEvidence('frame',0,(),'attack',1.,'test','raw')
        text=NS(read=read,read_frame=Mock())
        proposed=ProposedAction('p','frame',0,4,1,'attack','attack',ActionKind.ATTACK,
                                ocr_confidence=1.,semantic_confidence=1.)
        self.adapted.manual_action=object()
        live=NS(ui_reader=self.reader,message_input=object(),click_live_entity=self.clicks.click_live_entity)
        controller=NS(executor=NS(click=live),execute=Mock())
        now=[0.];current=[self.before,1]
        flow=RecommendationFlow(capture,text,NS(parse=lambda *args:proposed),
            lambda:(current[0],current[1]),lambda *args:self.adapted,
            NS(validate=lambda *args:ValidationResult.allow((self.adapted,'key'))),controller,clock=lambda:now[0])
        self.clicks.click_live_entity.side_effect=lambda entity:self.selected() if entity=='10' else None
        flow.run_player_turn_step()
        self.assertEqual([x.args[0] for x in self.clicks.click_live_entity.call_args_list],['10','20'])
        self.ui.update(target_mode=False,selected_source='')
        now[0]=2;current[1]=2
        flow.run_player_turn_step()
        self.assertEqual(self.clicks.click_live_entity.call_count,2)
        controller.execute.assert_not_called()
        after=copy.deepcopy(self.before);after.my_minions[0].num_attacks_this_turn=1
        current[:]=[after,3]
        flow.run_player_turn_step()
        self.assertIsNone(flow.pending_attack)

    def test_new_recommendation_cancels_only_unsent_owned_selection(self):
        self.selected();self.sequence.phase='source_pending'
        frame=NS(pixels=None,exact_hash='new')
        capture=NS(capture=lambda:frame,window_reader=lambda:self.geometry)
        live=NS(ui_reader=self.reader,cancel_click=self.clicks.cancel_click)
        flow=RecommendationFlow(capture,None,None,None,None,None,NS(executor=NS(click=live)))
        flow.pending_attack=self.sequence
        flow._advance_attack(self.before,1)
        self.assertIsNone(flow.pending_attack);self.clicks.cancel_click.assert_called_once()
        self.clicks.click_live_entity.assert_not_called()

    def test_animation_defers_cancellation_of_owned_selection(self):
        self.selected();self.sequence.phase='source_pending';self.ui['game_busy']=True
        self.assertFalse(self.sequence.cancel_selection(self.reader,self.clicks,self.geometry))
        self.clicks.cancel_click.assert_not_called()
        self.ui['game_busy']=False
        self.assertTrue(self.sequence.cancel_selection(self.reader,self.clicks,self.geometry))
        self.clicks.cancel_click.assert_called_once()

    def test_recreated_window_discards_old_geometry_without_input(self):
        capture=NS(window_reader=lambda:WindowGeometry(2,(0,0,800,600),192))
        flow=RecommendationFlow(capture,None,None,None,None,None,NS(executor=NS(click=self.clicks)))
        flow.pending_attack=self.sequence
        self.assertEqual(flow._advance_attack(self.before,1).diagnostics,'attack_client_changed')
        self.assertIsNone(flow.pending_attack);self.clicks.click_live_entity.assert_not_called()

    def test_new_box_and_idle_client_option_retire_uncertain_attack_without_false_success(self):
        self.frame.payload=dict(optionId=1)
        self.sequence.phase='target_pending';self.sequence.last_sent=0
        self.ui['option_id']=2
        next_frame=NS(pixels=None,exact_hash='new',payload=dict(optionId=2))
        capture=NS(window_reader=lambda:self.geometry,capture=lambda:next_frame)
        flow=RecommendationFlow(capture,None,None,None,None,None,NS(executor=NS(click=NS(ui_reader=self.reader))),clock=lambda:2)
        flow.pending_attack=self.sequence
        result=flow._advance_attack(self.before,1)
        self.assertIsNone(flow.pending_attack)
        self.assertFalse(flow.consumed.contains('key'))
        self.assertEqual(result.diagnostics,'waiting_box_option')

    def test_changed_text_cannot_cancel_accepted_or_animating_target(self):
        self.frame.payload=dict(optionId=1)
        self.sequence.phase='target_pending'
        self.selected();self.ui['selected_target']='20';self.ui['option_id']=1
        next_frame=NS(pixels=None,exact_hash='new',payload=dict(optionId=1))
        capture=NS(window_reader=lambda:self.geometry,capture=lambda:next_frame)
        flow=RecommendationFlow(capture,None,None,None,None,None,NS(executor=NS(click=NS(ui_reader=self.reader))),clock=lambda:2)
        flow.pending_attack=self.sequence
        flow._advance_attack(self.before,1)
        self.assertIs(flow.pending_attack,self.sequence)
        self.ui.update(game_busy=True,option_id=2)
        next_frame.payload['optionId']=2
        flow._advance_attack(self.before,1)
        self.assertIs(flow.pending_attack,self.sequence)

    def test_selected_play_zone_attacker_may_remain_held_during_target_selection(self):
        self.selected();self.ui['held_card']=dict(entity_id='10',zone='PLAY')
        self.tick()
        self.clicks.click_live_entity.assert_called_once_with('20')

    def test_held_attacker_without_network_selection_is_not_reclicked(self):
        self.ui['held_card']=dict(entity_id='10',zone='PLAY')
        self.tick();self.tick(2)
        self.clicks.click_live_entity.assert_not_called()

    def test_long_preinput_animation_does_not_latch_and_ready_ui_resumes(self):
        self.ui['game_busy']=True
        output=StringIO()
        with redirect_stdout(output):self.tick(0);self.tick(15)
        self.clicks.click_live_entity.assert_not_called()
        self.assertFalse(self.sequence.retry_limited)
        self.assertIn('client_animation_pending',output.getvalue())
        self.assertIn('来源点击 0 次',output.getvalue())
        self.ui['game_busy']=False
        self.clicks.click_live_entity.side_effect=lambda entity:self.selected() if entity=='10' else None
        self.tick(16)
        self.assertEqual([x.args[0] for x in self.clicks.click_live_entity.call_args_list],['10','20'])

    def test_readiness_wait_before_first_advance_does_not_spend_input_timeout(self):
        ready=[False];now=[0]
        capture=NS(window_reader=lambda:self.geometry,capture=lambda:self.frame)
        clicks=NS(ui_reader=self.reader,click_live_entity=self.clicks.click_live_entity)
        flow=RecommendationFlow(capture,None,None,None,None,None,NS(executor=NS(click=clicks)),
            readiness=lambda state:(ready[0],'client_animation_pending'),clock=lambda:now[0])
        flow.pending_attack=self.sequence
        flow._advance_attack(self.before,1)
        now[0]=20;ready[0]=True
        self.clicks.click_live_entity.side_effect=lambda entity:self.selected() if entity=='10' else None
        flow._advance_attack(self.before,1)
        self.assertEqual([x.args[0] for x in self.clicks.click_live_entity.call_args_list],['10','20'])

    def test_late_selection_ack_resumes_target_after_source_retry_budget(self):
        for now in (0,1,3):self.tick(now)
        with redirect_stdout(StringIO()):self.tick(15)
        self.assertTrue(self.sequence.retry_limited)
        self.selected();self.tick(20)
        self.assertEqual([x.args[0] for x in self.clicks.click_live_entity.call_args_list],['10','10','10','20'])
        self.assertFalse(self.sequence.retry_limited)

    def test_inactive_network_source_is_not_an_active_selection_conflict(self):
        self.ui['selected_source']='previous_card'
        self.clicks.click_live_entity.side_effect=lambda entity:self.selected() if entity=='10' else None
        self.tick()
        self.assertEqual([x.args[0] for x in self.clicks.click_live_entity.call_args_list],['10','20'])

    def test_idle_advanced_option_can_retain_inactive_source_metadata(self):
        self.ui.update(option_id=2,selected_source='previous_card')
        self.assertTrue(self.sequence.advanced_option_ready(self.reader,self.geometry,2))
        self.ui['target_mode']=True
        self.assertFalse(self.sequence.advanced_option_ready(self.reader,self.geometry,2))

    def test_late_raycast_readiness_resumes_without_manual_input(self):
        error=WindowUnavailable('raycast not ready');error.input_sent=False
        self.clicks.click_live_entity.side_effect=error
        self.tick(0)
        with redirect_stdout(StringIO()):self.tick(15)
        self.assertEqual(self.sequence.source_attempts,0)
        self.clicks.click_live_entity.reset_mock()
        self.clicks.click_live_entity.side_effect=lambda entity:self.selected() if entity=='10' else None
        self.tick(16)
        self.assertEqual([x.args[0] for x in self.clicks.click_live_entity.call_args_list],['10','20'])


if __name__=='__main__':unittest.main()
