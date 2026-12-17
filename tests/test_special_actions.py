from contextlib import nullcontext
import json
from pathlib import Path
from queue import Queue
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock,patch

from manual_controller import ClickExecutor,ManualController
from src.box_component_data import action_text,BoxDataUnavailable
from src.parser.recommendation_parser import RecommendationParser
from src.recommendation_models import OcrEvidence,ActionKind
from src.game_state.recommendation_adapter import adapt_action,RecommendationStateError
from src.flow.recommendation_flow import RecommendationFlow
from src.native_message_input import NativeMessageInputDirect,NativeMessageInput
from src.suboption_sequence import SuboptionSequence
from src.window_geometry import WindowGeometry,WindowUnavailable
from log_op import parse_line
from log_state import LogState,update_state,CardEntity
from strategy import StrategyState


class SpecialActionsTests(unittest.TestCase):
    def state(self):
        return NS(is_my_turn=True,is_end=False,game_num_turns_in_play=6,game_generation=3,
            my_board_slot_num=2,oppo_board_slot_num=1,my_last_mana=5,
            my_hand_cards=[NS(card_id='WW_331t',cardtype='SPELL',entity_id='hand',name='蛇油',current_cost=0)],
            my_minions=[NS(card_id='TITAN',entity_id='ally',zone_pos=1,exhausted=0)],
            my_locations=[NS(card_id='REV_290',entity_id='loc',zone_pos=2,name='赎罪教堂')],
            oppo_minions=[NS(card_id='ENEMY',entity_id='enemy',zone_pos=1)],oppo_locations=[],
            my_hero=NS(entity_id='hero'),oppo_hero=NS(entity_id='opphero'),
            discover_choice_count=None,general_choice_id=None,general_choice_cards={})

    def parse(self,action):
        text=action_text({'status':2,'data':[action]})
        return RecommendationParser().parse(OcrEvidence('f',0,(),text,1,'box','json'),6,1)

    def test_three_deck_actions_do_not_cast_the_source_or_treat_target_as_minion(self):
        for mode in ('trade','forge','prepare'):
            state=self.state();proposed=self.parse({'actionName':mode,'card':{'ZONE_POSITION':1},'target':{'position':1}})
            adapted=adapt_action(proposed,state)
            clicks=Mock();controller=ManualController(executor=ClickExecutor(clicks))
            self.assertTrue(controller.execute(adapted.manual_action,state).executed)
            clicks.drag_card_to_deck.assert_called_once_with(0,1)
            clicks.choose_card.assert_not_called()
            self.assertIsNone(adapted.target_entity_id)
            self.assertEqual(adapted.postcondition,'deck_'+mode)

    def test_stale_hand_identity_does_not_drag(self):
        state=self.state();adapted=adapt_action(self.parse({'actionName':'trade','card':{'ZONE_POSITION':1}}),state)
        state.my_hand_cards[0].entity_id='replaced'
        executor=Mock()
        self.assertFalse(ManualController(executor=executor,output_func=lambda _:None).execute(adapted.manual_action,state).executed)
        executor.hand_to_deck.assert_not_called()

    def test_deck_receipts_distinguish_trade_forge_prepare_and_no_effect(self):
        before=self.state();after=self.state()
        for mode in ('trade','forge','prepare'):
            self.assertFalse(RecommendationFlow._postcondition('deck_'+mode,before,after,'hand'))
        after.my_last_mana=4;after.my_hand_cards=[]
        self.assertTrue(RecommendationFlow._postcondition('deck_trade',before,after,'hand'))
        after=self.state();after.my_hand_cards[0].card_id='FORGED'
        self.assertTrue(RecommendationFlow._postcondition('deck_forge',before,after,'hand'))
        after=self.state();after.my_last_mana=0;after.my_hand_cards[0].current_cost=-1
        self.assertTrue(RecommendationFlow._postcondition('deck_prepare',before,after,'hand'))

    def test_titan_starship_common_action_keep_board_source_and_target(self):
        for kind in ('titan_power','launch_starship','common_action'):
            state=self.state();adapted=adapt_action(self.parse({'actionName':kind,'card':{'ZONE_POSITION':1},'oppTarget':{'position':1}}),state)
            executor=Mock()
            self.assertTrue(ManualController(executor=executor).execute(adapted.manual_action,state).executed)
            args=executor.board_ability.call_args.args
            self.assertEqual(args[:2],(0,2));self.assertEqual(args[2].entity_id,'enemy')

    def test_component_abilities_without_numbered_slot_keep_exact_identity(self):
        for kind in ('titan_power','launch_starship','common_action'):
            for slot in (None,0):
                card={'cardId':'ENTITY'}
                if slot is not None:card['ZONE_POSITION']=slot
                self.assertEqual(action_text({'status':2,'data':[dict(actionName=kind,card=card)]}),
                    ('发射' if kind=='launch_starship' else '操作')+'卡牌ID:ENTITY')
        with self.assertRaises(BoxDataUnavailable):
            action_text({'status':2,'data':[dict(actionName='common_action',card={})]})

    def test_identity_choice_uses_live_modal_card_position_not_packet_deck_position(self):
        for kind in ('choose','discard','assemble'):
            state=self.state();state.discover_choice_count=3;state.general_choice_id='7'
            state.general_choice_cards={0:{'card_id':'A'},1:{'card_id':'PICK','entity_id':'option'},2:{'card_id':'B'}}
            action={'actionName':kind,'card':{'cardId':'PICK','ZONE_POSITION':9},'target':{'cardId':'PICK','ZONE_POSITION':9}}
            adapted=adapt_action(self.parse(action),state)
            self.assertEqual(adapted.manual_action.choice_index,1)
            state.general_choice_id='new'
            executor=Mock()
            self.assertFalse(ManualController(executor=executor,output_func=lambda _:None).execute(adapted.manual_action,state).executed)
            executor.choose_discover_card.assert_not_called()

    def test_draft_or_non_modal_selection_does_not_click_board_or_hand(self):
        proposed=self.parse({'actionName':'choose','card':{'cardId':'PICK'}})
        with self.assertRaisesRegex(RecommendationStateError,'choice_ui_not_ready'):adapt_action(proposed,self.state())
        self.assertTrue(action_text({'status':2,'data':[{'actionName':'discard','card':[{'cardId':'A'},{'cardId':'B'}]}]}).startswith('组件多选:'))

    def test_suboption_waits_for_matching_choice_then_target_and_never_reclicks_source(self):
        before=self.state();proposed=self.parse({'actionName':'titan_power','card':{'ZONE_POSITION':1},
            'subOption':{'cardId':'ABILITY'},'oppTarget':{'position':1}})
        adapted=adapt_action(proposed,before)
        sequence=SuboptionSequence(proposed,adapted,before,None,1,'key',0)
        clicks=Mock();controller=ManualController(executor=ClickExecutor(clicks))
        sequence.begin(controller,before)
        self.assertFalse(sequence.advance(controller,before))
        state=self.state();state.discover_choice_count=3;state.general_choice_id='9'
        state.general_choice_cards={0:{'card_id':'OTHER'},1:{'card_id':'ABILITY'},2:{'card_id':'LAST'}}
        self.assertFalse(sequence.advance(controller,state))
        self.assertFalse(sequence.advance(controller,state))
        clicks.choose_discover_card.assert_called_once_with(1,3)
        state.discover_choice_count=None;state.general_choice_id=None
        self.assertTrue(sequence.advance(controller,state))
        clicks.choose_my_board_entity.assert_called_once_with(0,2)
        clicks.choose_opponent_minion.assert_called_once_with(0,1)

    def test_enemy_placement_is_not_mapped_to_our_board(self):
        state=self.state();state.my_hand_cards[0].cardtype='MINION'
        proposed=self.parse({'actionName':'play_minion','card':{'ZONE_POSITION':1},'using_disguised':1,'position':2})
        adapted=adapt_action(proposed,state);executor=Mock()
        self.assertTrue(ManualController(executor=executor).execute(adapted.manual_action,state).executed)
        executor.play_enemy_minion.assert_called_once()
        executor.play_minion.assert_not_called()

    def test_real_power_choice_line_keeps_identity_into_snapshot(self):
        state=LogState();state.my_player_id='1'
        update_state(state,parse_line('D 03:00:00.0000000 GameState.DebugPrintEntityChoices() - id=9 Player=1 ChoiceType=GENERAL'))
        line='D 03:00:00.0000000 GameState.DebugPrintEntityChoices() -   Entities[0]=[entityName=能力 id=123 zone=SETASIDE zonePos=0 cardId=ABILITY player=1]'
        info=parse_line(line);update_state(state,info)
        self.assertEqual(state.general_choice_cards[0],{'entity_id':'123','card_id':'ABILITY'})
        update_state(state,parse_line('D 03:00:00.0000000 ChoiceCardMgr.WaitThenShowChoices() - id=9 BEGIN'))
        raw=NS(is_end=False,is_my_turn=True,game_num_turns_in_play=6,game_step='MAIN_ACTION',game_state='RUNNING',
            game_generation=4,my_entity=NS(query_tag=lambda _:0),discover_choice_count=1,general_choice_id='9',
            general_choice_cards=state.general_choice_cards,entity_dict={})
        snapshot=StrategyState(raw)
        state.general_choice_cards[0]['card_id']='changed'
        self.assertEqual(snapshot.general_choice_cards[0]['card_id'],'ABILITY')

    def test_suboption_cannot_cross_game_or_turn(self):
        before=self.state();proposed=self.parse({'actionName':'titan_power','card':{'ZONE_POSITION':1},'subOption':{'cardId':'ABILITY'}})
        sequence=SuboptionSequence(proposed,adapt_action(proposed,before),before,None,1,'key',0)
        state=self.state();state.game_generation+=1
        controller=Mock()
        with self.assertRaisesRegex(ValueError,'suboption_context_changed'):sequence.advance(controller,state)
        controller.execute.assert_not_called()

    def test_duplicate_modal_card_identity_is_not_guessed(self):
        state=self.state();state.discover_choice_count=2;state.general_choice_id='7'
        state.general_choice_cards={0:{'card_id':'A'},1:{'card_id':'A'}}
        with self.assertRaisesRegex(RecommendationStateError,'choice_identity_not_unique'):
            adapt_action(self.parse({'actionName':'choose','card':{'cardId':'A'}}),state)


class MessageDragTests(unittest.TestCase):
    def bridge(self):
        bridge=object.__new__(NativeMessageInputDirect)
        bridge.ensure_ready=Mock();bridge.library=Mock();bridge.previous=(0,0)
        return bridge

    def test_drag_sends_only_window_messages_with_button_held_and_always_releases(self):
        geometry=WindowGeometry(10,(100,100,2020,1180),144)
        bridge=self.bridge()
        with patch('win32gui.PostMessage') as send,patch('src.window_geometry.read_window_geometry',return_value=geometry),patch('src.native_message_input.time.sleep'):
            bridge.drag(10,(885,1000),(1650,760))
        calls=send.call_args_list
        self.assertEqual([calls[0].args[1],calls[-1].args[1]],[0x201,0x202])
        self.assertEqual(len([c for c in calls if c.args[1]==0x200 and c.args[2]==1]),8)
        self.assertTrue(all(call.args[-1]==0 for call in bridge.library.simulateHumanMoveMouse.call_args_list))

    def test_resize_releases_button_without_continuing_old_drag(self):
        bridge=self.bridge();original=WindowGeometry(10,(0,0,1920,1080),96);resized=WindowGeometry(10,(0,0,960,540),96)
        with patch('win32gui.PostMessage') as send,patch('src.window_geometry.read_window_geometry',side_effect=[original,resized]),patch('src.native_message_input.time.sleep'):
            with self.assertRaises(WindowUnavailable):bridge.drag(10,(885,1000),(1650,760))
        self.assertEqual([c.args[1] for c in send.call_args_list],[0x201,0x202])

    def test_parent_upgrades_only_old_input_child_before_sending_drag(self):
        bridge=NativeMessageInput(Path('native'));bridge._legacy_helper=True
        with patch.object(bridge,'_close_worker') as close,patch.object(bridge,'_request') as request:
            bridge.drag(10,(1,2),(3,4));bridge.drag(10,(1,2),(3,4))
        close.assert_called_once();self.assertEqual(request.call_count,2)
        self.assertEqual(request.call_args.args[0]['operation'],'drag')
