"""Synthetic protocol/state transitions, never described as live-match proof."""
import base64
from copy import deepcopy
import json
import unittest
from unittest.mock import Mock, patch

from src.battlegrounds import (BattlegroundsUnavailable, PendingAction, can_act,
                               decode_callback, recommended_action, resolve_card, validate_packet, station_adjustments)
from src.battlegrounds_runner import RecruitController, click_hero_entity


def card(entity='shop1', card_id='BG_A', position=1, **extra):
    return dict(entity_id=entity,card_id=card_id,position=position,active=True,
                point=dict(x=200+position*100,y=300,z=1),**extra)


def snapshot():
    return dict(width=1600,height=900,game_busy=False,input_enabled=True,option_id=1,
        hand=[],board=[],enemy_hero=card('bob'),end_turn_ready=True,
        end_turn=dict(active=True,point=dict(x=1300,y=400,z=1)),
        choice=dict(shown=False),answered_choice_ids=[],options=[dict(entity_id='shop1',error='NONE'),dict(entity_id='0',type='END_TURN',error='NONE')],
        battlegrounds=dict(single=True,response_ready=True,phase='recruit',instance=1,waiting=False,tier=1,
            shop=[card()],frozen=False,hand_drop=dict(x=800,y=780,z=1)))


class HeroHitTests(unittest.TestCase):
    def test_click_requires_native_actor_hit(self):
        ui=snapshot();ui['battlegrounds']['heroes']=[card('hero',locked=0,actor_instance=99)]
        wrong=deepcopy(ui);wrong['input_diagnostics']=dict(raycast_actor_instance=55)
        right=deepcopy(ui);right['input_diagnostics']=dict(raycast_actor_instance=99)
        reader=Mock();reader.snapshot.side_effect=[ui,wrong,right]
        move,press=Mock(),Mock()
        click_hero_entity(reader,'hero',move,press)
        self.assertEqual(move.call_count,2);press.assert_called_once()

    def test_no_click_if_all_hits_are_different_actor(self):
        ui=snapshot();ui['battlegrounds']['heroes']=[card('hero',locked=0,actor_instance=99)]
        ui['input_diagnostics']=dict(raycast_actor_instance=55)
        reader=Mock();reader.snapshot.return_value=ui
        move,press=Mock(),Mock()
        with self.assertRaisesRegex(BattlegroundsUnavailable,'hero_raycast_not_on'):
            click_hero_entity(reader,'hero',move,press)
        press.assert_not_called()


class BattlegroundsProtocolTests(unittest.TestCase):
    def test_both_literal_encodings_and_base64(self):
        body=json.dumps(dict(data=[dict(actionName='buy',card=dict(cardId='BG_A',position=1))]))
        for argument in (json.dumps(body),repr(body),'atob('+json.dumps(base64.b64encode(body.encode()).decode())+')'):
            channel,value=decode_callback('window.onUpdateBattleActionRecommend('+argument+');')
            self.assertEqual(channel,'battlegrounds_actions');self.assertEqual(json.loads(body),value)

    def test_stations_routed_separately(self):
        self.assertEqual(decode_callback('onUpdateBattleStations("{\\"rearrange\\":{\\"data\\":[]}}")')[0],'battlegrounds_stations')

    def test_actual_textdecoder_wrapper_preserves_chinese_card_names(self):
        payload=dict(data=[dict(actionName='buy',card=dict(cardId='BG_A',position=1,cardName='酒馆币'))])
        encoded=base64.b64encode(json.dumps(payload,ensure_ascii=False).encode('utf8')).decode()
        text="if (window.onUpdateBattleActionRecommend != undefined) window.onUpdateBattleActionRecommend(new TextDecoder('utf-8').decode(Uint8Array.from(atob('"+encoded+"'), c => c.charCodeAt(0))));"
        self.assertEqual(decode_callback(text),('battlegrounds_actions',payload))

    def test_expressions_and_other_callbacks_rejected(self):
        for text in ('onUpdateBattleActionRecommend(fetch("x"))','onUpdatePlayerData("{}")',
                     'onUpdateBattleActionRecommend("{}"+evil())'):
            with self.assertRaises((BattlegroundsUnavailable,ValueError)):decode_callback(text)

    def test_candidate_list_is_not_a_sequence(self):
        first=dict(actionName='buy');second=dict(actionName='sell')
        self.assertIs(recommended_action(dict(data=[first,second])),first)

    def test_duo_and_token_reroll_rejected(self):
        for name in ('pass','replace','made_up'):
            with self.assertRaises(BattlegroundsUnavailable):recommended_action(dict(data=[dict(actionName=name)]))

    def test_hero_uses_selection_suggestion_and_never_reroll_suggestion(self):
        reroll=dict(actionName='replace',card=dict(cardId='TB_BaconShop_HERO_78',position=3))
        choice=dict(actionName='choice',card=dict(cardId='BG23_HERO_305',position=2))
        payload=dict(optionId=-1,turnNum=-1,choiceId=1,data=[reroll,choice])
        self.assertIs(recommended_action(payload),choice)
        with self.assertRaisesRegex(BattlegroundsUnavailable,'no_reroll'):
            recommended_action(dict(payload,data=[reroll]))

    def test_hero_recommendation_covers_selection_countdown(self):
        payload=dict(optionId=-1,turnNum=-1,choiceId=1,data=[dict(actionName='choice')])
        packet=dict(channel='battlegrounds_actions',game_pid=3,match_id='m',received_at=100,payload=payload)
        self.assertEqual(validate_packet(packet,game_pid=3,match_id='m',now=160,entered_at=99)['actionName'],'choice')
        with self.assertRaisesRegex(BattlegroundsUnavailable,'stale'):
            validate_packet(packet,game_pid=3,match_id='m',now=221,entered_at=99)

    def test_new_options_accept_recommendation_received_before_ui_receipt(self):
        packet=dict(channel='battlegrounds_actions',game_pid=3,match_id='m',received_at=100,
                    payload=dict(optionId=8,data=[dict(actionName='refresh')]))
        self.assertEqual(validate_packet(packet,game_pid=3,match_id='m',now=100.2,entered_at=90,option_id=8)['actionName'],'refresh')
        with self.assertRaisesRegex(BattlegroundsUnavailable,'option_packet_not_current'):
            validate_packet(packet,game_pid=3,match_id='m',now=100.2,entered_at=90,option_id=9)

    def test_current_option_token_remains_valid_through_delayed_client_readiness(self):
        packet=dict(channel='battlegrounds_actions',game_pid=3,match_id='m',received_at=100,
                    payload=dict(optionId=8,data=[dict(actionName='upgrade')]))
        self.assertEqual(validate_packet(packet,game_pid=3,match_id='m',now=150,entered_at=120,option_id=8)['actionName'],'upgrade')
        with self.assertRaises(BattlegroundsUnavailable):
            validate_packet(packet,game_pid=3,match_id='m',now=150,entered_at=120,option_id=9)

    def test_identity_and_position_both_required(self):
        self.assertEqual(resolve_card(dict(cardId='BG_A',position=1),[card()])['entity_id'],'shop1')
        for ref in (dict(cardId='BG_B',position=1),dict(cardId='BG_A',position=2),dict(cardId='BG_A',position=True)):
            with self.assertRaises(BattlegroundsUnavailable):resolve_card(ref,[card()])

    def test_duplicate_identity_is_ambiguous(self):
        with self.assertRaises(BattlegroundsUnavailable):resolve_card(dict(cardId='BG_A',position=1),[card(),card()])

    def test_only_single_recruit_or_hero_can_act(self):
        ui=snapshot();self.assertTrue(can_act(ui))
        for change in (dict(phase='combat'),dict(single=False),dict(phase='unknown')):
            altered=deepcopy(ui);altered['battlegrounds'].update(change);self.assertFalse(can_act(altered))
        ui['game_busy']=True;self.assertFalse(can_act(ui))

    def test_packet_binding_and_freshness(self):
        packet=dict(channel='battlegrounds_actions',game_pid=3,match_id='m',session_id='s',
            received_at=100,payload=dict(data=[dict(actionName='refresh')]))
        args=dict(game_pid=3,match_id='m',session_id='s',now=101,entered_at=99)
        self.assertEqual(validate_packet(packet,**args)['actionName'],'refresh')
        for change in (dict(game_pid=4),dict(match_id='other'),dict(session_id='other'),
                       dict(received_at=98),dict(received_at=102),dict(channel='ladder')):
            with self.assertRaises(BattlegroundsUnavailable):validate_packet(dict(packet,**change),**args)

    def test_stations_translate_current_positions_after_each_move(self):
        board=[card('a','A',1),card('b','B',2),card('c','C',3)]
        moves=station_adjustments(dict(rearrange=dict(data=[dict(cardId='C'),dict(cardId='B'),dict(cardId='A')])),board)
        self.assertEqual(moves,[dict(who=dict(cardId='C',position=3),moveTo=1),dict(who=dict(cardId='B',position=3),moveTo=2)])

    def test_independent_readers_share_log_session_not_local_uuid(self):
        packet=dict(channel='battlegrounds_actions',game_pid=3,match_id='m',session_id='Hearthstone_2026_12_07:collector',
            received_at=100,payload=dict(data=[dict(actionName='refresh')]))
        action=validate_packet(packet,game_pid=3,match_id='m',session_id='Hearthstone_2026_12_07:worker',now=101,entered_at=99)
        self.assertEqual(action['actionName'],'refresh')

    def test_ambiguous_stations_do_not_guess(self):
        with self.assertRaisesRegex(BattlegroundsUnavailable,'ambiguous'):
            station_adjustments(dict(rearrange=dict(data=[dict(cardId='BG_A'),dict(cardId='BG_A')])),[card('a'),card('b',position=2)])


class RecruitTransitionTests(unittest.TestCase):
    def setUp(self):
        self.cards=Mock();self.points=Mock();self.drag=Mock()
        self.controller=RecruitController(self.cards,self.points,self.drag,Mock())
        self.ui=snapshot()

    def action(self,name,**extra):
        return dict(actionName=name,card=dict(cardId='BG_A',position=1),**extra)

    def test_buy_waits_for_exact_entity_in_hand(self):
        c=self.controller;c.tick(self.ui,self.action('buy'),10,now=0)
        self.cards.assert_called_once_with('shop1');self.drag.assert_not_called()
        c.tick(self.ui,self.action('buy'),11,now=1)
        self.assertEqual(self.cards.call_count,1)
        changed=deepcopy(self.ui);changed['hand']=[card()];changed['option_id']=2
        self.assertEqual(c.tick(changed,now=2),'shop_card_entered_hand')
        c.tick(changed,self.action('buy'),10,now=3)
        self.assertEqual(self.cards.call_count,1)

    def test_timeout_never_replays_purchase(self):
        self.controller.tick(self.ui,self.action('buy'),10,now=0)
        with self.assertRaisesRegex(BattlegroundsUnavailable,'receipt_timeout'):
            self.controller.tick(self.ui,now=9)
        self.assertEqual(self.cards.call_count,1)

    def test_buy_receipt_waits_for_server_options_before_another_cost_action(self):
        p=PendingAction(1,'buy',deepcopy(self.ui),'shop1')
        self.ui['hand']=[card()]
        self.assertIsNone(p.receipt(self.ui))
        self.ui['option_id']=2
        self.assertEqual(p.receipt(self.ui),'shop_card_entered_hand')

    def test_combat_does_not_buy(self):
        self.ui['battlegrounds']['phase']='combat'
        self.controller.tick(self.ui,self.action('buy'),1)
        self.drag.assert_not_called()

    def test_cached_shop_options_do_not_allow_input_while_response_is_blocked(self):
        self.ui['battlegrounds'].update(response_ready=False,response_mode='NONE',response_blocked=True)
        self.controller.tick(self.ui,self.action('buy'),1)
        self.cards.assert_not_called();self.points.assert_not_called()
        self.assertIsNone(self.controller.pending)

    def test_constructed_waiting_button_does_not_block_recruit(self):
        self.ui['battlegrounds']['waiting']=True
        self.controller.tick(self.ui,self.action('buy'),1)
        self.cards.assert_called_once_with('shop1')

    def test_timer_ended_recruit_never_clicks_invalid_end_button(self):
        self.ui['options']=[dict(entity_id='0',type='END_TURN',error='INVALID')]
        self.ui['end_turn_ready']=False;self.ui['battlegrounds']['waiting']=True
        self.controller.tick(self.ui,self.action('end_turn'),1,now=0)
        self.points.assert_not_called()
        self.assertIsNone(self.controller.tick(self.ui,now=90))
        self.assertIsNotNone(self.controller.pending)
        self.ui['battlegrounds']['phase']='combat'
        self.assertEqual(self.controller.tick(self.ui,now=100),'recruit_completed')

    def test_illegal_source_does_not_buy(self):
        self.ui['options']=[]
        with self.assertRaisesRegex(BattlegroundsUnavailable,'legal_options'):
            self.controller.tick(self.ui,self.action('buy'),1)
        self.drag.assert_not_called()

    def test_sell_receipt_requires_options_and_entity_removal(self):
        self.ui['board']=[card()]
        p=PendingAction(1,'sell',deepcopy(self.ui),'shop1')
        self.ui['board']=[];self.assertIsNone(p.receipt(self.ui))
        self.ui['option_id']=2;self.assertEqual(p.receipt(self.ui),'minion_sold')

    def test_new_game_does_not_confirm_old_action(self):
        p=PendingAction(1,'buy',deepcopy(self.ui),'shop1')
        self.ui['hand']=[card()];self.ui['battlegrounds']['instance']=2
        self.assertIsNone(p.receipt(self.ui))

    def test_freeze_then_end_only_after_freeze_confirmed(self):
        bg=self.ui['battlegrounds'];bg['freeze']=card('freeze')
        self.ui['options'].append(dict(entity_id='freeze',error='NONE'))
        self.controller.tick(self.ui,self.action('freeze'),1,now=0)
        self.cards.assert_called_once_with('freeze');self.points.assert_not_called()
        self.controller.tick(self.ui,now=1);self.points.assert_not_called()
        bg['frozen']=True
        self.controller.tick(self.ui,now=2);self.assertEqual(self.points.call_count,1)
        self.controller.tick(self.ui,now=3);self.assertEqual(self.points.call_count,1)
        bg['phase']='combat'
        self.assertEqual(self.controller.tick(self.ui,now=4),'recruit_completed')

    def test_power_opened_its_own_discover_is_a_receipt(self):
        p=PendingAction(1,'hero_skill',self.ui,'power1')
        self.ui['choice']=dict(shown=True,id=3,source='power1',suboption=False)
        self.assertEqual(p.receipt(self.ui),'source_choice_opened')
        self.ui['choice']['source']='another-power'
        self.assertIsNone(p.receipt(self.ui))
        self.ui['choice'].update(source='power1',suboption=True)
        self.assertIsNone(p.receipt(self.ui))

    def test_hero_server_confirmation_is_a_receipt_before_other_players_finish(self):
        self.ui['battlegrounds'].update(phase='hero_select',heroes=[card()])
        p=PendingAction(1,'hero_select',self.ui,'shop1')
        self.ui['battlegrounds']['tentative_hero_id']='shop1'
        self.assertIsNone(p.receipt(self.ui))
        self.ui['battlegrounds']['confirmed_hero_id']='shop1'
        self.assertEqual(p.receipt(self.ui),'hero_confirmation_acknowledged')

    def test_hero_confirm_requires_actual_selection(self):
        bg=self.ui['battlegrounds'];bg.update(phase='hero_select',hero_intro=False,heroes=[card(locked=0)],
            hero_confirm=dict(active=True,point=dict(x=800,y=600,z=1)))
        self.controller.tick(self.ui,self.action('choice'),1,now=0)
        self.cards.assert_called_once_with('shop1');self.points.assert_not_called()
        self.controller.tick(self.ui,now=1);self.points.assert_not_called()
        bg['tentative_hero_id']='shop1'
        self.controller.tick(self.ui,now=2);self.points.assert_called_once()
        self.controller.tick(self.ui,now=3);self.points.assert_called_once()
        self.controller.tick(self.ui,now=35);self.points.assert_called_once()
        self.assertIsNotNone(self.controller.pending)
        bg['phase']='recruit';self.ui['hero']=card()
        self.assertEqual(self.controller.tick(self.ui,now=36),'hero_selection_completed')

    def test_locked_hero_is_never_chosen(self):
        self.ui['battlegrounds'].update(phase='hero_select',hero_intro=False,heroes=[card(locked=1)])
        with self.assertRaisesRegex(BattlegroundsUnavailable,'hero_locked'):
            self.controller.tick(self.ui,self.action('choice'),1)
        self.cards.assert_not_called()

    def test_overlapping_hidden_hero_actors_are_not_clicked(self):
        self.ui['battlegrounds'].update(phase='hero_select',hero_intro=False,heroes=[card(locked=0),card('other','OTHER',locked=0)])
        with self.assertRaisesRegex(BattlegroundsUnavailable,'display_positions_not_ready'):
            self.controller.tick(self.ui,self.action('choice'),1)
        self.cards.assert_not_called()

    def test_native_hover_target_without_actor_collider_still_uses_legal_role(self):
        self.controller.tick(self.ui,self.action('buy'),1,now=0)
        self.ui['held_card']=card()
        self.ui['battlegrounds']['move_targets']=[card('buy_target','TB_BaconShop_DragBuy',collider_enabled=None)]
        self.ui['options'].append(dict(entity_id='buy_target',error='NONE',targets=['shop1']))
        self.controller.tick(self.ui,now=1)
        self.points.assert_called_once()

    def test_upgrade_receipt_needs_tier_increase(self):
        p=PendingAction(1,'upgrade',deepcopy(self.ui))
        self.ui['option_id']=2;self.assertIsNone(p.receipt(self.ui))
        self.ui['battlegrounds']['tier']=2;self.assertEqual(p.receipt(self.ui),'tavern_upgraded')

    def test_refresh_requires_new_shop_and_new_options(self):
        p=PendingAction(1,'refresh',deepcopy(self.ui))
        self.ui['battlegrounds']['shop']=[card('new')]
        self.assertIsNone(p.receipt(self.ui))
        self.ui['option_id']=2;self.assertEqual(p.receipt(self.ui),'shop_replaced')

    def test_geometry_is_native_not_fixed_resolution(self):
        self.ui['width']=3200;self.ui['height']=1800
        self.ui['battlegrounds']['shop'][0]['point']=dict(x=1700,y=600,z=1)
        self.ui['battlegrounds']['hand_drop']=dict(x=2400,y=1500,z=1)
        self.controller.tick(self.ui,self.action('buy'),1,now=0)
        self.ui['held_card']=card()
        self.ui['battlegrounds']['move_targets']=[card('buy_target','TB_BaconShop_DragBuy',collider_enabled=True)]
        self.ui['battlegrounds']['move_targets'][0]['point']=dict(x=2300,y=1200,z=1)
        self.ui['options'].append(dict(entity_id='buy_target',error='NONE',targets=['shop1']))
        self.controller.tick(self.ui,now=1)
        self.points.assert_called_once_with(2300,1200);self.drag.assert_not_called()

    def test_offscreen_source_does_not_send_input(self):
        self.ui['battlegrounds']['shop'][0]['point']['x']=-1
        with self.assertRaisesRegex(BattlegroundsUnavailable,'point_unavailable'):
            self.controller.tick(self.ui,self.action('buy'),1)
        self.drag.assert_not_called()

    def test_reorder_verifies_entity_order_before_play(self):
        self.ui['board']=[card('a',position=1),card('b',position=2)]
        action=self.action('buy',preAdjustPosition=[dict(who=dict(cardId='BG_A',position=1),moveTo=2)])
        self.controller.tick(self.ui,action,1,now=0)
        self.assertEqual(self.drag.call_count,1)
        self.controller.tick(self.ui,now=1);self.assertEqual(self.drag.call_count,1)
        self.ui['board']=[card('b',position=1),card('a',position=2)]
        self.controller.tick(self.ui,now=2)
        self.assertEqual(self.drag.call_count,1);self.cards.assert_called_once_with('shop1')
        self.assertEqual(self.controller.pending.name,'buy')

    def test_buy_waits_for_held_card_and_legal_buy_target(self):
        self.controller.tick(self.ui,self.action('buy'),1,now=0)
        self.ui['battlegrounds']['move_targets']=[card('buy_target','TB_BaconShop_DragBuy',collider_enabled=True)]
        self.ui['options'].append(dict(entity_id='buy_target',error='NONE',targets=['shop1']))
        self.controller.tick(self.ui,now=1);self.points.assert_not_called()
        self.ui['held_card']=card('other')
        self.controller.tick(self.ui,now=2);self.points.assert_not_called()
        self.ui['held_card']=card()
        self.ui['options'][-1]['error']='NOT_ENOUGH_MANA'
        self.controller.tick(self.ui,now=3);self.points.assert_not_called()
        self.ui['options'][-1]['error']='NONE'
        self.controller.tick(self.ui,now=4);self.points.assert_called_once()
        self.controller.tick(self.ui,now=5);self.points.assert_called_once()

    def test_discover_confirm_requires_selected_entity_then_server_ack(self):
        self.ui['choice']=dict(shown=True,id=17,cards=[card(choice_index=1,choice_ready=True)],
            confirm=dict(active=True,point=dict(x=800,y=700,z=1)),local_selected_ids=[])
        self.controller.tick(self.ui,self.action('choice'),1,now=0)
        self.cards.assert_called_once_with('shop1');self.points.assert_not_called()
        self.ui['choice']['local_selected_ids']=['shop1']
        self.controller.tick(self.ui,now=1)
        self.points.assert_called_once()
        self.ui['choice']=dict(shown=False,id=0);self.ui['answered_choice_ids']=[17]
        self.assertEqual(self.controller.tick(self.ui,now=2),'choice_acknowledged')

    def test_target_waits_until_legal_then_acknowledged(self):
        source=card('spell','SPELL',1,zone='HAND');self.ui['hand']=[source]
        self.ui['options']=[dict(entity_id='spell',error='NONE')]
        self.ui['battlegrounds']['board_drop']=dict(x=800,y=500,z=1)
        self.ui['board']=[card('ally','ALLY',1,target_legal=False)]
        action=dict(actionName='play',card=dict(cardId='SPELL',position=1),target=dict(cardId='ALLY',position=1,zoneName='play'))
        self.controller.tick(self.ui,action,1,now=0)
        self.cards.assert_called_once_with('spell');self.cards.reset_mock()
        self.controller.tick(self.ui,now=.2);self.points.assert_not_called()
        self.ui['held_card']=source
        self.controller.tick(self.ui,now=.5);self.points.assert_called_once_with(800,500)
        self.ui['target_mode']=True
        self.controller.tick(self.ui,now=1);self.cards.assert_not_called()
        self.ui['board'][0]['target_legal']=True
        self.controller.tick(self.ui,now=2);self.cards.assert_called_once_with('ally')
        self.ui['hand']=[];self.ui['target_mode']=False;self.ui['option_id']=2
        self.controller.tick(self.ui,now=3);self.assertIsNone(self.controller.pending)

    def test_targeted_spell_does_not_drop_onto_first_board_minion(self):
        source=card('spell','SPELL',1,zone='HAND',card_type='SPELL')
        self.ui['hand']=[source];self.ui['options']=[dict(entity_id='spell',error='NONE')]
        self.ui['board']=[card('wrong','WRONG',1),card('right','RIGHT',2,target_legal=True)]
        action=dict(actionName='special',card=dict(cardId='SPELL',position=1),target=dict(cardId='RIGHT',position=2,zoneName='play'))
        self.controller.tick(self.ui,action,1,now=0)
        self.cards.assert_called_once_with('spell');self.points.assert_not_called()
        self.ui['target_mode']=True
        self.controller.tick(self.ui,now=1)
        self.assertEqual(self.cards.call_args.args,('right',));self.points.assert_not_called()

    def test_black_market_choice_without_position_uses_unique_native_identity(self):
        self.ui['choice']=dict(shown=True,id=3,cards=[card('market','BG34_Treasure_300',0,choice_index=4,choice_ready=True)])
        self.controller.tick(self.ui,dict(actionName='choice',card=dict(cardId='BG34_Treasure_300')),1,now=0)
        self.cards.assert_called_once_with('market')

    def test_choice_without_position_rejects_duplicate_identity(self):
        self.ui['choice']=dict(shown=True,id=3,cards=[card('a','SAME',0,choice_index=1,choice_ready=True),card('b','SAME',0,choice_index=2,choice_ready=True)])
        with self.assertRaisesRegex(BattlegroundsUnavailable,'choice_identity_ambiguous'):
            self.controller.tick(self.ui,dict(actionName='choice',card=dict(cardId='SAME')),1,now=0)
        self.cards.assert_not_called()

    def test_choice_without_card_identity_never_selects_unknown_card(self):
        self.ui['choice']=dict(shown=True,id=3,cards=[card('unknown',None,0,choice_index=1,choice_ready=True)])
        with self.assertRaisesRegex(BattlegroundsUnavailable,'card_identity_missing'):
            self.controller.tick(self.ui,dict(actionName='choice',card={}),1,now=0)
        self.cards.assert_not_called()

    def test_buddy_receipt_requires_new_hand_entity(self):
        p=PendingAction(1,'buddy_meter',deepcopy(self.ui))
        self.ui['option_id']=2;self.assertIsNone(p.receipt(self.ui))
        self.ui['hand']=[card('buddy')];self.assertEqual(p.receipt(self.ui),'buddy_added_to_hand')

    def test_dark_gift_receipt_requires_new_visible_choice(self):
        p=PendingAction(1,'dark_gift',deepcopy(self.ui))
        self.ui['choice']=dict(shown=True,id=21)
        self.assertEqual(p.receipt(self.ui),'new_choice_opened')

    def test_constructed_queue_cannot_handle_battlegrounds(self):
        from unittest.mock import patch
        from src.special_validation_plan import ensure_validation_queue
        from src.deck_selection import match_bound_queue
        with patch('src.queue_mode.effective_queue_mode',return_value='battlegrounds_solo'):
            self.assertFalse(ensure_validation_queue('missing-bg-plan'))
            self.assertFalse(match_bound_queue())


class BattlegroundsStartupTests(unittest.TestCase):
    def test_actual_recruit_snapshot_is_not_blocked_by_constructed_button(self):
        from pathlib import Path
        ui=json.loads((Path(__file__).parent/'fixtures/bg-recruit-native-20261207.json').read_text(encoding='utf8'))
        self.assertTrue(ui['battlegrounds']['waiting'])
        self.assertFalse(ui['end_turn_ready'])
        self.assertFalse(can_act(ui))  # Older captured snapshot has no response-readiness field.
        ui['battlegrounds']['response_ready']=True
        self.assertTrue(can_act(ui))
        clicks,drag=Mock(),Mock()
        controller=RecruitController(clicks,clicks,drag,Mock())
        controller.tick(ui,dict(actionName='end_turn'),1,now=0)
        clicks.assert_not_called();drag.assert_not_called()
        self.assertEqual(controller.stage,'await_combat')

    def test_real_binding_string_path_initializes_before_stopped_loop(self):
        from pathlib import Path
        from types import SimpleNamespace
        import threading
        import FSM_action as fsm
        from src.battlegrounds_runner import run
        stopped=threading.Event();stopped.set()
        bound=SimpleNamespace(pid=123,executable=r'C:\Games\Hearthstone\Hearthstone.exe')
        tools=Mock()
        with patch('get_screen.get_bound_client',return_value=bound), \
             patch('click.configure_client_ui',return_value=Mock()), \
             patch('click.message_input',SimpleNamespace(is_isolated=True)), \
             patch('src.client_session_tools.ClientSessionTools',return_value=tools) as factory, \
             patch('src.game_state.displayed_match.DisplayedMatchReader') as matches, \
             patch.object(fsm,'shutdown_event',stopped), \
             patch.dict('os.environ',{'HS_BOX_COMPONENT_PACKET':'runtime/box-component-123.json'}):
            run()
        matches.assert_called_once_with(Path(bound.executable).parent/'Logs')
        self.assertEqual(factory.call_count,3)
        tools.execute.assert_not_called()
        self.assertEqual(tools.close.call_count,3)


if __name__=='__main__':unittest.main()
