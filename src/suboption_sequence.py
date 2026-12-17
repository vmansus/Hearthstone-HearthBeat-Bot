"""Advance a validated source → live identity-bound option → target sequence."""
from dataclasses import dataclass

from manual_controller import PlayCardAction,HeroPowerAction,UseLocationAction,BoardAbilityAction,Target
from src.game_state.recommendation_adapter import _adapt_choice_identity


@dataclass
class SuboptionSequence:
    proposed: object
    adapted: object
    before: object
    frame: object
    revision: int
    key: object
    began: float
    phase: str = 'choice'
    selected_choice_id: object = None
    live_reader: object = None
    selected_entity_id: object = None
    opening_submitted: bool = False
    placement_submitted: bool = False

    def begin(self,controller,state):
        action=self.adapted.manual_action
        clicks=controller.executor.click
        if self.live_reader is not None:
            ui=self.live_reader.snapshot(0);choice=ui.get('choice') or {}
            if choice.get('shown') and choice.get('suboption'):
                if (choice.get('parent') or {}).get('entity_id')!=self.adapted.source_entity_id:
                    raise ValueError('suboption_parent_changed')
                return
        if isinstance(action,PlayCardAction):
            clicks.choose_card(action.hand_index,len(state.my_hand_cards))
        elif isinstance(action,HeroPowerAction):clicks.click_skill()
        elif isinstance(action,UseLocationAction):
            location=state.my_locations[action.location_index]
            clicks.choose_my_board_entity(location.zone_pos-1,controller._board_slot_count(state,'friendly'))
        elif isinstance(action,BoardAbilityAction):
            clicks.choose_my_board_entity(action.screen_index,controller._board_slot_count(state,'friendly'))
        else:raise ValueError('suboption_source_unsupported')

    def advance(self,controller,state,geometry=None):
        if (not state.is_my_turn or getattr(state,'is_end',False)
                or state.game_num_turns_in_play!=self.before.game_num_turns_in_play
                or getattr(state,'game_generation',None)!=getattr(self.before,'game_generation',None)):
            raise ValueError('suboption_context_changed')
        if self.live_reader is not None:return self.advance_live(controller,state,geometry)
        if self.phase=='choice':
            if getattr(state,'discover_choice_count',None) not in range(1,21):return False
            selected=_adapt_choice_identity(self.proposed.sub_option_card_id,state)
            result=controller.execute(selected.manual_action,state)
            if not result.executed:raise ValueError('suboption_selection_rejected')
            self.selected_choice_id=state.general_choice_id
            self.phase='target'
            return False
        if (getattr(state,'general_choice_id',None)==self.selected_choice_id
                and getattr(state,'discover_choice_count',None) is not None):return False
        action=self.adapted.manual_action
        # Check identity again; modal choices can summon/remove/reorder minions.
        target=getattr(action,'target',None)
        if target is not None and target.kind=='minion':
            collection=state.my_minions if target.side=='friendly' else state.oppo_minions
            matches=[(i,e) for i,e in enumerate(collection) if e.entity_id==target.entity_id]
            if len(matches)!=1:raise ValueError('suboption_target_changed')
            target=Target(target.side,'minion',matches[0][0],target.entity_id)
        if not controller._target_exists(target,state):raise ValueError('suboption_target_changed')
        if isinstance(action,PlayCardAction):
            # Some choice cards remain held until a placement/target is supplied.
            still_held=any(c.entity_id==self.adapted.source_entity_id for c in state.my_hand_cards)
            if still_held and action.cardtype in ('MINION','LOCATION'):
                if action.placement_side=='enemy':
                    controller.executor.click.put_enemy_minion(action.gap_index,controller._board_slot_count(state,'enemy'))
                else:controller.executor.click.put_minion(action.gap_index,controller._board_slot_count(state,'friendly'))
            elif still_held and target is None:controller.executor.click.click_middle()
        if target is not None:
            controller.executor.choose_target(controller._target_for_click(target,state),
                controller._board_slot_count(state,'friendly'),controller._board_slot_count(state,'enemy'))
        return True

    def advance_live(self,controller,state,geometry):
        if self.phase=='complete':return True
        ui=self.live_reader.snapshot(0);choice=ui.get('choice') or {}
        geometry=geometry or getattr(self.frame,'window_geometry',None)
        if geometry is None or (ui.get('width'),ui.get('height'))!=geometry.size:
            raise ValueError('suboption_geometry_changed')
        if ui.get('is_my_turn') is not True:return False
        clicks=controller.executor.click
        parent=(choice.get('parent') or {}).get('entity_id')
        local=choice.get('shown') and choice.get('suboption')
        if local and parent!=self.adapted.source_entity_id:raise ValueError('suboption_parent_changed')
        if self.phase=='choice':
            if not local:
                # Picking up a Choose One card only holds it in the hand.
                # The client opens its options after the normal play click.
                # Wait for identity-bound pickup, then submit that click once.
                held=(ui.get('held_card') or {}).get('entity_id')
                action=self.adapted.manual_action
                if (isinstance(action,PlayCardAction)
                        and held==self.adapted.source_entity_id
                        and not choice.get('shown')
                        and not self.opening_submitted
                        and ui.get('input_enabled') is not False):
                    self.opening_submitted=True
                    if action.cardtype in ('MINION','LOCATION'):
                        self.placement_submitted=True
                        if action.placement_side=='enemy':
                            clicks.put_enemy_minion(action.gap_index,controller._board_slot_count(state,'enemy'))
                        else:clicks.put_minion(action.gap_index,controller._board_slot_count(state,'friendly'))
                    else:clicks.click_middle()
                    print('抉择卡牌打出已提交，等待选项界面。',flush=True)
                return False
            options=[c for c in choice.get('cards',[]) if c.get('card_id')==self.proposed.sub_option_card_id]
            if len(options)!=1:raise ValueError('suboption_identity_not_unique')
            selected=options[0];p=selected.get('point') or {}
            if selected.get('active') is not True or p.get('z',0)<=0:return False
            x,y=round(p.get('x',-1)),round(p.get('y',-1));w,h=geometry.size
            if not 0<=x<w or not 0<=y<h:raise ValueError('suboption_point_outside_client')
            self.selected_entity_id=selected['entity_id']
            if ui.get('selected_suboption')==self.selected_entity_id:
                self.phase='option_selected';return False
            # Preserve the phase before RPC so an uncertain response never
            # blindly replays a click that may already have selected an option.
            self.phase='option_selected'
            clicks.message_input.click(geometry.handle,(x,y),'left')
            print('抉择选项已提交：'+str(selected.get('name') or selected['card_id']),flush=True)
            return False
        if (local and ui.get('selected_suboption')!=self.selected_entity_id
                and ui.get('target_mode') is not True):return False
        if self.phase=='placement_sent' and ui.get('target_mode') is not True:
            return False
        action=self.adapted.manual_action;target=getattr(action,'target',None)
        if target is not None and target.kind=='minion':
            collection=state.my_minions if target.side=='friendly' else state.oppo_minions
            matches=[(i,e) for i,e in enumerate(collection) if e.entity_id==target.entity_id]
            if len(matches)!=1:raise ValueError('suboption_target_changed')
            target=Target(target.side,'minion',matches[0][0],target.entity_id)
        if not controller._target_exists(target,state):raise ValueError('suboption_target_changed')
        held=(ui.get('held_card') or {}).get('entity_id')==self.adapted.source_entity_id
        if (isinstance(action,PlayCardAction) and held
                and action.cardtype in ('MINION','LOCATION') and not self.placement_submitted):
            if action.placement_side=='enemy':
                clicks.put_enemy_minion(action.gap_index,controller._board_slot_count(state,'enemy'))
            else:clicks.put_minion(action.gap_index,controller._board_slot_count(state,'friendly'))
            self.phase='complete' if target is None else 'placement_sent'
            return target is None
        if held and self.placement_submitted and target is None:return False
        if target is not None:
            if ui.get('target_mode') is not True:return not held and not local
            controller.executor.choose_target(controller._target_for_click(target,state),
                controller._board_slot_count(state,'friendly'),controller._board_slot_count(state,'enemy'))
        elif held:clicks.click_middle()
        self.phase='complete'
        return True
