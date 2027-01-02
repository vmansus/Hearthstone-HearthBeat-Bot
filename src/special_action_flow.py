"""Execute component actions against live visible UI and await server progress.

No coordinates, card ordering, or choice counts are inferred from OCR here.
"""
from dataclasses import dataclass
import json
from pathlib import Path
import time
import os

SPECIAL_ACTIONS=frozenset(('trade','forge','prepare','titan_power','launch_starship',
    'common_action','discard','choose','assemble','choice'))


class SpecialActionUnavailable(ValueError):
    pass


def choice_key(ui):
    choice=ui.get('choice') or {}
    return (bool(choice.get('suboption')),choice.get('id'),choice.get('source'),
            (choice.get('parent') or {}).get('entity_id'))


def match_card(cards,reference,presented=False):
    if not isinstance(reference,dict):raise SpecialActionUnavailable('card_reference_missing')
    card_id=reference.get('cardId')
    if not any(reference.get(k) is not None for k in ('cardId','entityId','entity_id','ZONE_POSITION','position')):
        raise SpecialActionUnavailable('card_reference_missing')
    candidates=[c for c in cards if c.get('card_id')==card_id] if card_id else list(cards)
    zone=reference.get('ZONE',reference.get('zone'))
    if zone is not None and not presented:candidates=[c for c in candidates if c.get('zone')==zone]
    entity=reference.get('entityId',reference.get('entity_id'))
    if entity is not None:candidates=[c for c in candidates if c.get('entity_id')==str(entity)]
    if len(candidates)>1:
        position=reference.get('ZONE_POSITION',reference.get('position'))
        if position is not None:candidates=[c for c in candidates if c.get('choice_index',c.get('position'))==position]
    if len(candidates)!=1:raise SpecialActionUnavailable('card_identity_not_unique')
    return candidates[0]


def all_sources(ui):
    return list(ui.get('hand',[]))+list(ui.get('board',[]))+[
        c for c in (ui.get('hero'),ui.get('power')) if c]


def normalize_rewind_choice(ui):
    """The dedicated HUD stays live when the ordinary choice cards are hidden."""
    hud=ui.get('rewind') or {};choice=ui.get('choice') or {}
    if not hud.get('shown') or hud.get('closing') or not isinstance(hud.get('id'),int) or hud['id']<=0:return ui
    if choice.get('shown') and choice.get('id') not in (0,None,hud['id']):return ui
    if choice.get('shown') and choice.get('cards'):return ui
    cards=[b for b in hud.get('options',[]) if b.get('entity_id') and b.get('card_id') in ('TIME_000ta','TIME_000tb')]
    if not cards or not any(b.get('active') is True for b in cards):return ui
    result=dict(ui)
    result['choice']=dict(choice,shown=True,display='Rewind',suboption=False,parent=None,
        id=hud['id'],cards=cards,count_min=1,count_max=1,selected=[])
    return result


def normalize_target_choice(ui):
    choice=ui.get('choice') or {}
    if (not ui.get('pending_choice_target') or choice.get('suboption')
            or not isinstance(choice.get('id'),int) or choice['id']<=0):return ui
    eligible={str(x) for x in choice.get('entity_ids') or []}
    cards=[]
    for side,pool in (('friendly',list(ui.get('board',[]))+list(ui.get('hand',[]))+[ui.get('hero')]),
                      ('enemy',list(ui.get('enemy_board',[]))+[ui.get('enemy_hero')])):
        for card in pool:
            if not card or card.get('entity_id') is None:continue
            entity=str(card['entity_id'])
            legal=card.get('target_legal')
            if legal is False or (eligible and entity not in eligible):continue
            if legal is not True and entity not in eligible:continue
            # Board targets do not have the popup's IsChoiceCardReady flag.
            # Use the live targeting list and actor instead, never stale skill cards.
            cards.append(dict(card,owner_side=side,choice_ready=card.get('active') is True))
    if not cards:
        result=dict(ui);result['choice']=dict(choice,shown=False,cards=[])
        return result
    result=dict(ui);result['choice']=dict(choice,shown=True,display='Target',suboption=False,cards=cards)
    return result


def target_card(action,ui):
    references=[(action.get('oppTarget') or action.get('opp-target'),ui.get('enemy_board',[])),
        (action.get('oppTargetHero') or action.get('opp-target-hero'),[ui.get('enemy_hero')]),
        (action.get('targetHero') or action.get('target-hero'),[ui.get('hero')]),
        (action.get('target'),ui.get('board',[])+ui.get('hand',[]))]
    actual=[(r,[c for c in cards if c]) for r,cards in references if r]
    if not actual:return None
    if len(actual)!=1:raise SpecialActionUnavailable('ambiguous_target')
    return match_card(actual[0][1],actual[0][0])


@dataclass
class PendingSpecial:
    key: str
    action: dict
    before: dict
    turn: int
    generation: object
    began: float
    phase: str
    source: object = None
    target_id: object = None
    choice: object = None
    desired: object = None
    selected_before: object = None
    clicked_id: object = None
    sent_at: float = 0
    timeline_generation: int = 0
    rewind_followup: bool = False


class SpecialActionFlow:
    def __init__(self,reader,click_module,window_reader,journal=None,clock=time.monotonic):
        self.reader=reader;self.click=click_module;self.window_reader=window_reader
        self.journal=Path(journal) if journal else None;self.clock=clock
        self.pending=None;self.completed=set();self.blocked={};self.events=[]

    def _diagnostic_error(self, error):
        # An optional disk trace must never cause an action to be replayed.
        if not getattr(self,'_trace_warning',False):
            self._trace_warning=True
            import logging
            logging.getLogger(__name__).warning('无法保存交互诊断，继续执行当前动作 (%s)',type(error).__name__)

    def record(self,event,pending,**details):
        pid=getattr(self.reader,'pid',None)
        value=dict(at=time.time(),event=event,action=pending.action['actionName'],key=pending.key,
                   worker_pid=os.getpid(),game_pid=pid if isinstance(pid,int) else None,
                   generation=getattr(pending,'generation',None),turn=getattr(pending,'turn',None),
                   validation_origin=pending.action.get('_validation_origin','box_recommendation'),**details)
        self.events.append(value)
        if self.journal:
            try:
                self.journal.parent.mkdir(parents=True,exist_ok=True)
                with self.journal.open('a',encoding='utf8') as stream:stream.write(json.dumps(value,ensure_ascii=False)+'\n')
            except OSError as error:
                self._diagnostic_error(error)

    @staticmethod
    def handles(frame):
        payload=getattr(frame,'payload',{})
        if payload.get('data') and payload['data'][0].get('actionName') in SPECIAL_ACTIONS:return True
        from src.structured_interaction import handles
        return handles(frame)

    def structured_chain(self):
        if not hasattr(self,'_structured_chain'):
            from src.structured_interaction import StructuredInteraction
            self._structured_chain=StructuredInteraction(self)
        return self._structured_chain

    def dynamic_handles(self,frame):
        payload=getattr(frame,'payload',None)
        if not isinstance(payload,dict) or not payload.get('data'):return False
        action=payload['data'][0]
        if action.get('actionName')!='play_minion':return False
        ui=self.reader.snapshot(.08)
        if not isinstance(ui,dict):return False
        try:source=match_card(ui.get('hand',[]),action.get('card'))
        except SpecialActionUnavailable:return False
        return bool(source.get('magnetic'))

    def snapshot(self):
        geometry=self.window_reader();ui=normalize_target_choice(normalize_rewind_choice(self.reader.snapshot(0)))
        if (ui.get('width'),ui.get('height'))!=geometry.size:
            raise SpecialActionUnavailable('ui_geometry_changed')
        if ui.get('game_ready') is not True:raise SpecialActionUnavailable('ui_game_not_ready')
        if self.journal and self.clock()-getattr(self,'_debug_at',-10)>.5:
            from src.component_packet_store import PacketPublisher
            if not hasattr(self,'_debug_writer'):self._debug_writer=PacketPublisher(self.journal.parent/'special-ui-latest.json')
            self._debug_at=self.clock()
            try:
                self._debug_writer.publish(dict(at=time.time(),ui=ui))
            except OSError as error:
                self._diagnostic_error(error)
        return geometry,ui

    def press(self,pending,geometry,card,next_phase):
        point=card.get('point') if isinstance(card,dict) else None
        if not point or point.get('z',0)<=0 or card.get('active') is False:
            raise SpecialActionUnavailable('ui_point_not_visible')
        x,y=round(point['x']),round(point['y'])
        if not (0<=x<geometry.size[0] and 0<=y<geometry.size[1]):
            raise SpecialActionUnavailable('ui_point_outside_client')
        if self.window_reader()!=geometry:raise SpecialActionUnavailable('ui_geometry_changed')
        # Preserve an uncertain submitted input, but roll back a positively unsent one.
        previous_phase,previous_sent=pending.phase,pending.sent_at
        pending.phase=next_phase;pending.sent_at=self.clock()
        self.record('input_attempt',pending,entity_id=card.get('entity_id'),point=[x,y],phase=next_phase)
        try:
            with self.click.hearthstone_action_session(geometry):
                entity_choice=(next_phase in ('choice_pending','verify','ability_selected')
                               and (pending.before.get('choice') or {}).get('display')!='Rewind')
                if ((next_phase in ('source_selected','target_pending') or entity_choice or card.get('owner_side') is not None) and card.get('entity_id') is not None
                        and getattr(self.click,'__dict__',{}).get('ui_reader') is not None):
                    self.click.click_live_entity(card['entity_id'])
                else:self.click.message_input.click(geometry.handle,(x,y),'left')
        except Exception as error:
            if getattr(error,'input_sent',None) is False:
                pending.phase,pending.sent_at=previous_phase,previous_sent
                self.record('input_not_sent',pending,entity_id=card.get('entity_id'),phase=previous_phase,
                    reason=str(error),hits=getattr(error,'hit_observations',[]))
            raise
        self.record('input_submitted',pending,entity_id=card.get('entity_id'),point=[x,y],phase=next_phase)

    def observe_skill_ui(self,p,ui):
        target=p.action.get('target') or {}
        if not (p.action['actionName']=='titan_power' or (p.source or {}).get('old_god')
                or (isinstance(target,dict) and str(target.get('cardId','')).startswith('BE_'))):return
        choice=ui.get('choice') or {}
        view=dict(phase=p.phase,response_mode=ui.get('response_mode'),suboption_pending=ui.get('suboption_pending'),
            option_id=ui.get('option_id'),input_enabled=ui.get('input_enabled'),game_busy=ui.get('game_busy'),
            held=(ui.get('held_card') or {}).get('entity_id'),selected_source=ui.get('selected_source'),
            selected_suboption=ui.get('selected_suboption'),choice_id=choice.get('id'),shown=choice.get('shown'),
            parent=(choice.get('parent') or {}).get('entity_id'),
            cards=[{k:c.get(k) for k in ('entity_id','card_id','actor_instance','choice_ready','active','hit_point')} for c in choice.get('cards',[])])
        signature=json.dumps(view,sort_keys=True)
        if signature!=getattr(p,'_skill_ui_signature',None):
            p._skill_ui_signature=signature;self.record('skill_ui',p,ui=view)

    def recover_skill_menu(self,p,ui):
        source=p.source or {}
        if p.phase!='source_selected' or not (p.action['actionName']=='titan_power' or source.get('old_god')):return False
        if ((ui.get('choice') or {}).get('shown') or ui.get('suboption_pending') is not False
                or ui.get('response_mode')!='OPTION' or ui.get('target_mode') or ui.get('held_card')
                or ui.get('game_busy') or ui.get('input_enabled') is not True
                or ui.get('option_id')!=p.before.get('option_id')):return False
        now=self.clock()
        if now-p.sent_at<.65 or now-getattr(p,'menu_recovery_at',-10)<.65 or getattr(p,'menu_recovery_attempts',0)>=2:return False
        current=next((c for c in ui.get('board',[]) if c.get('entity_id')==source.get('entity_id')),None)
        if current is None or current.get('card_id')!=source.get('card_id'):return False
        recover=getattr(self.click,'__dict__',{}).get('open_live_minion_abilities')
        if not callable(recover):return False
        sub=p.action.get('subOption')
        if isinstance(sub,list):sub=sub[0] if sub else None
        if not isinstance(sub,dict) or not isinstance(sub.get('cardId'),str):return False
        p.menu_recovery_at=now;p.menu_recovery_attempts=getattr(p,'menu_recovery_attempts',0)+1
        result=recover(source,ui['option_id'],sub['cardId'])
        self.record('skill_menu_recovery',p,source=source['entity_id'],result=result)
        if result.get('handled') is True and hasattr(p,'last_progress'):p.last_progress=now
        return result.get('handled') is True

    @staticmethod
    def deck_drop_point(ui,geometry):
        point=ui.get('deck_action_point') or ui.get('deck_point')
        if not point or point.get('z',0)<=0:raise SpecialActionUnavailable('deck_point_unavailable')
        # The collider may extend outside the viewport. Drop only after the
        # client confirms the held card is inside that collider.
        return dict(point,x=max(0,min(geometry.size[0]-1,round(point['x']))),
                    y=max(0,min(geometry.size[1]-1,round(point['y']))))

    def start(self,frame,state):
        from src.structured_interaction import handles
        if handles(frame) or self.dynamic_handles(frame):return self.structured_chain().start(frame,state)
        payload=frame.payload;action=payload['data'][0]
        key=json.dumps([getattr(state,'game_generation',None),state.game_num_turns_in_play,
            payload.get('choiceId'),payload.get('optionId'),action,getattr(state,'timeline_generation',0)],sort_keys=True,ensure_ascii=False)
        if key in self.completed:return 'waiting_recommendation_update'
        if key in self.blocked:return 'special_action_blocked:'+self.blocked[key]
        geometry,ui=self.snapshot()
        if not ui.get('is_my_turn') or not state.is_my_turn:return 'opponent_turn'
        kind=action['actionName']
        if payload.get('choiceId',-1)<0 and payload.get('optionId')!=ui.get('option_id'):
            return 'waiting_box_option'
        p=PendingSpecial(key,action,ui,state.game_num_turns_in_play,getattr(state,'game_generation',None),self.clock(),'start')
        p.timeline_generation=getattr(state,'timeline_generation',0)
        if kind=='assemble':
            assembly=ui.get('assemble') or {}
            if not assembly.get('shown'):return 'waiting_result'
            if payload.get('choiceId',-1)>=0 and payload['choiceId']!=assembly.get('id'):
                return 'waiting_box_option'
            if assembly.get('closing') or assembly.get('submitted'):return 'waiting_result'
            reference=action.get('target') or {};index=reference.get('ZONE_POSITION',reference.get('position'))
            if not isinstance(index,int) or not 1<=index<=4:raise SpecialActionUnavailable('assemble_choice_position_missing')
            choices=[c for c in assembly.get('options',[]) if c.get('index')==index and c.get('card_id')==reference.get('cardId')]
            if len(choices)!=1 or (reference.get('entityId') is not None and
                    str(reference['entityId'])!=str(choices[0].get('entity_id'))):
                raise SpecialActionUnavailable('assemble_choice_identity_mismatch')
            p.choice=('assemble',assembly.get('id'),(assembly.get('target') or {}).get('entity_id'))
            p.source=assembly.get('target');p.desired=choices[0]['entity_id'];p.clicked_id=index
            self.pending=p;p.phase='assemble_select';return self.advance(state)
        if kind in ('choice','choose','discard'):
            if not (ui.get('choice') or {}).get('shown'):return 'waiting_result'
            if payload.get('choiceId',-1)>=0 and payload['choiceId']!=(ui.get('choice') or {}).get('id'):
                return 'waiting_box_option'
            self.pending=p
            p.phase='select';return self.advance(state)
        if getattr(state,'game_state','RUNNING')!='RUNNING' or getattr(state,'game_step','MAIN_ACTION')!='MAIN_ACTION':
            return 'game_animation_or_transition'
        legal={o.get('entity_id') for o in ui.get('options',[]) if o.get('error')=='NONE'}
        if not legal:return 'waiting_box_option'
        pool=ui.get('hand',[]) if kind in ('trade','forge','prepare') else all_sources(ui)
        if kind=='common_action':pool=pool+list(ui.get('enemy_board',[]))+[c for c in (ui.get('enemy_hero'),) if c]
        if legal:pool=[c for c in pool if c.get('entity_id') in legal]
        source=match_card(pool,action.get('card'));p.source=source
        held=(ui.get('held_card') or {}).get('entity_id')
        if held is not None and held!=source['entity_id']:
            with self.click.hearthstone_action_session(geometry):self.click.cancel_click()
            return 'waiting_result'
        if kind not in ('trade','forge','prepare'):
            target=target_card(action,ui);p.target_id=target.get('entity_id') if target else None
        if (kind=='launch_starship' and not (ui.get('starship_hud') or {}).get('shown')
                and ui.get('end_turn_ready') is False):
            return 'game_animation_or_transition'
        self.pending=p
        self.record('validated',p,source=source.get('entity_id'),target=p.target_id,
                    option_id=ui.get('option_id'))
        if (kind=='titan_power' and (ui.get('choice') or {}).get('suboption')
                and ((ui.get('choice') or {}).get('parent') or {}).get('entity_id')==source['entity_id']):
            p.phase='source_selected'
            return 'waiting_result'
        if kind=='launch_starship' and (ui.get('starship_hud') or {}).get('shown'):
            p.phase='source_selected'
            return self.advance(state)
        if kind in ('trade','forge','prepare') and held==source['entity_id']:
            p.phase='source_selected'
            return self.advance(state)
        try:
            self.press(p,geometry,source,'source_selected')
        except Exception as error:
            if getattr(error,'input_sent',None) is False:
                # No source click was sent. Revalidate the next recommendation
                # against fresh UI instead of timing out an impossible receipt.
                self.record('source_retryable',p,reason='initial_input_not_sent')
                self.pending=None
            raise
        return 'waiting_result'

    def finish(self,p,proof):
        details={}
        if (p.before.get('choice') or {}).get('display')=='Target' and p.desired:
            after=self.reader.cached if isinstance(getattr(self.reader,'cached',None),dict) else {}
            before_pool=all_sources(p.before)+p.before.get('enemy_board',[])+[c for c in (p.before.get('enemy_hero'),) if c]
            after_pool=all_sources(after)+after.get('enemy_board',[])+[c for c in (after.get('enemy_hero'),) if c]
            changes=[]
            for identity in p.desired:
                b=next((c for c in before_pool if c.get('entity_id')==identity),None)
                a=next((c for c in after_pool if c.get('entity_id')==identity),None)
                if b:changes.append(dict(entity_id=identity,card_id=b.get('card_id'),before_health=b.get('health'),before_damage=b.get('damage'),after_health=(a or {}).get('health'),after_damage=(a or {}).get('damage'),removed=bool(after) and a is None))
            details['target_changes']=changes
        self.completed.add(p.key);self.record('confirmed',p,proof=proof,**details)
        self.pending=None
        return 'waiting_recommendation_update'

    def receipt(self,p,ui,state):
        kind=p.action['actionName'];old=p.before
        advanced=ui.get('option_id') is not None and ui.get('option_id')!=old.get('option_id')
        if getattr(state,'is_end',False):return None
        if kind=='common_action' and p.phase=='verify' and (p.source or {}).get('zone')=='HAND':
            choice=ui.get('choice') or {};source_id=p.source['entity_id']
            if (choice.get('shown') and not (old.get('choice') or {}).get('shown')
                    and str(choice.get('source'))==str(source_id)
                    and not any(c.get('entity_id')==source_id for c in ui.get('hand',[]))):
                return 'played_card_followup_choice_visible'
        if kind=='assemble':
            assembly=ui.get('assemble') or {};choice=ui.get('choice') or {}
            if p.phase!='assemble_confirm_pending' or not p.choice:return None
            answered=p.choice[1] in ui.get('answered_choice_ids',[]) and p.choice[1] not in old.get('answered_choice_ids',[])
            if not answered:return None
            if assembly.get('shown') and assembly.get('id')!=p.choice[1]:return 'assemble_next_choice_acknowledged'
            if choice.get('shown') and choice.get('id')!=p.choice[1]:return 'assemble_next_choice_acknowledged'
            if assembly.get('shown') or assembly.get('closing') or choice.get('shown') or ui.get('option_id') is None:return None
            target_id=(p.source or {}).get('entity_id');owned=all_sources(ui)
            direct=any(c.get('entity_id')==target_id for c in owned)
            old_ids={c['entity_id'] for c in all_sources(old)};creator=(old.get('assemble') or {}).get('source')
            generated=any(c.get('assembled') and c['entity_id'] not in old_ids and str(c.get('creator'))==str(creator) for c in owned)
            if direct or generated:return 'assemble_server_ack_and_result_visible'
            return None
        if kind in ('choice','choose','discard'):
            choice=ui.get('choice') or {}
            reference=p.action.get('target') or {}
            if isinstance(reference,dict) and reference.get('cardId') in ('TIME_000ta','TIME_000tb'):
                hud=ui.get('rewind') or {}
                if getattr(state,'timeline_generation',0)!=p.timeline_generation:
                    return 'rewind_snapshot_restored'
                # The ordinary choice UI is hidden while the rewind HUD is still
                # active. That temporary disappearance is not completion.
                if hud.get('shown') or hud.get('closing'):return None
                if p.choice is not None and not choice.get('shown') and ui.get('input_enabled') is True and advanced:
                    return 'rewind_hud_closed_and_options_ready'
                return None
            if (p.choice is not None and not p.choice[0] and p.choice[1]
                    in ui.get('answered_choice_ids',[])
                    and p.choice[1] not in old.get('answered_choice_ids',[])):
                return 'server_entities_chosen_confirmed'
            if p.choice is not None and choice_key(ui)!=p.choice and (advanced or choice.get('shown') or ui.get('pending_choice_target')):
                return 'choice_replaced_after_selection'
            if p.choice is not None and not choice.get('shown') and advanced:return 'choice_closed_and_options_advanced'
            return None
        if not advanced:return None
        if kind in ('trade','forge','prepare') and p.phase!='verify':return None
        source=p.source;entity_id=source['entity_id'];hand=ui.get('hand',[])
        current=next((c for c in all_sources(ui) if c.get('entity_id')==entity_id),None)
        if kind=='trade':
            drawn={c['entity_id'] for c in hand}-{c['entity_id'] for c in old.get('hand',[])}
            if entity_id in ui.get('deck_entity_ids',[]) and drawn:return 'source_in_deck_and_new_hand_entity'
        elif kind=='forge':
            if current and current.get('card_id')!=source.get('card_id') and current.get('forged'):
                return 'source_upgraded_and_forged_tag'
        elif kind=='prepare':
            if current:
                if any((current.get(tag) or 0)>(source.get(tag) or 0) for tag in ('preparing','prepared')):
                    return 'source_preparation_tag_and_options_advanced'
                if isinstance(source.get('cost'),int) and isinstance(current.get('cost'),int) and current['cost']<source['cost']:
                    return 'source_cost_reduced_and_options_advanced'
        elif kind=='titan_power' or source.get('old_god'):
            before=source.get('abilities_used',[]);after=(current or {}).get('abilities_used',[])
            if p.phase=='verify' and len(before)==len(after) and any(b>a for a,b in zip(before,after)):
                return ('old_god_ability_used_tag_and_options_advanced' if source.get('old_god')
                        else 'titan_ability_used_tag_and_options_advanced')
        elif kind=='launch_starship':
            if p.phase=='verify' and source.get('launchpad'):
                if current and current.get('starship') and current.get('launchpad')==0:
                    return 'starship_launchpad_cleared_and_options_advanced'
                old_ids={c['entity_id'] for c in old.get('board',[])}
                if current is None and any(c.get('starship') and c.get('launchpad')==0 and c['entity_id'] not in old_ids for c in ui.get('board',[])):
                    return 'new_launched_starship_entity_and_options_advanced'
        elif p.phase=='verify':return 'server_options_advanced_after_completed_input_sequence'
        return None

    def advance(self,state,frame=None):
        p=self.pending
        if p is None:return 'waiting_recommendation_update'
        if getattr(p,'structured',False) is True:return self.structured_chain().advance(state,frame)
        if getattr(state,'game_generation',None)!=p.generation:
            self.record('cancelled',p,reason='context_changed');self.pending=None
            return 'opponent_turn'
        geometry,ui=self.snapshot()
        self.observe_skill_ui(p,ui)
        proof=self.receipt(p,ui,state)
        if proof:
            if proof in ('assemble_next_choice_acknowledged','played_card_followup_choice_visible','rewind_snapshot_restored'):
                self.completed.add(p.key);self.record('step_confirmed',p,proof=proof);self.pending=None
                return 'waiting_recommendation_update'
            return self.finish(p,proof)
        if (not state.is_my_turn or not ui.get('is_my_turn')
                or state.game_num_turns_in_play!=p.turn
                or getattr(state,'game_generation',None)!=p.generation):
            self.record('cancelled',p,reason='context_changed');self.pending=None
            return 'opponent_turn'
        if self.clock()-p.began>10:
            self.blocked[p.key]='unconfirmed_input';self.record('unconfirmed',p,phase=p.phase)
            self.pending=None;return 'special_action_blocked:unconfirmed_input'
        kind=p.action['actionName'];choice=ui.get('choice') or {}
        if kind=='assemble':return self.assemble(p,geometry,ui)
        if p.phase=='verify':return 'waiting_result'
        if p.phase=='source_selected':
            if self.recover_skill_menu(p,ui):return 'waiting_result'
            source_id=p.source['entity_id']
            if kind in ('trade','forge','prepare'):
                held=(ui.get('held_card') or {}).get('entity_id')
                if held!=source_id and ui.get('selected_source')!=source_id:return 'waiting_result'
                point=self.deck_drop_point(ui,geometry)
                with self.click.hearthstone_action_session(geometry):
                    self.click.message_input.move(geometry.handle,(round(point['x']),round(point['y'])))
                p.phase='deck_hover'
                return 'waiting_result'
            hud=ui.get('starship_hud') or {}
            if kind=='launch_starship' and hud.get('shown'):
                if hud.get('source_id')!=source_id or hud.get('friendly') is not True:
                    raise SpecialActionUnavailable('starship_hud_source_changed')
                legal_subs={v.get('entity_id') for o in p.before.get('options',[]) if o.get('entity_id')==source_id for v in o.get('subs',[]) if v.get('error')=='NONE'}
                if hud.get('launch_entity_id') not in legal_subs:
                    raise SpecialActionUnavailable('starship_hud_launch_identity_changed')
                launch=hud.get('launch') or {}
                if hud.get('can_launch') is not True or launch.get('active') is not True:return 'waiting_result'
                self.press(p,geometry,launch,'verify')
                return 'waiting_result'
            if choice.get('shown') and choice.get('cards'):
                parent=(choice.get('parent') or {}).get('entity_id')
                if choice.get('suboption') and parent!=source_id:
                    raise SpecialActionUnavailable('suboption_parent_changed')
                p.phase='ability_choice'
            elif ui.get('target_mode') or (ui.get('held_card') or {}).get('entity_id')==source_id:
                p.phase='after_choice'
            elif ui.get('option_id')!=p.before.get('option_id'):
                p.phase='verify'
                proof=self.receipt(p,ui,state)
                if proof:return self.finish(p,proof)
            return 'waiting_result'
        if p.phase=='deck_hover':
            if (ui.get('held_card') or {}).get('entity_id')!=p.source['entity_id']:return 'waiting_result'
            if ui.get('held_in_deck_action_area') is not True:return 'waiting_result'
            self.press(p,geometry,{'point':self.deck_drop_point(ui,geometry)},'verify')
            return 'waiting_result'
        if p.phase=='ability_choice':
            if not choice.get('shown'):return 'waiting_result'
            sub=p.action.get('subOption')
            if sub:
                selected=match_card(choice.get('cards',[]),sub)
            elif kind=='launch_starship':
                legal_subs={s['entity_id'] for o in ui.get('options',[]) if o.get('entity_id')==p.source['entity_id']
                    for s in o.get('subs',[]) if s.get('error')=='NONE'}
                cards=[c for c in choice.get('cards',[]) if c.get('entity_id') in legal_subs]
                launch=[c for c in cards if any(n in str(c.get('name','')).lower() for n in ('launch','发射')) and not any(n in str(c.get('name','')).lower() for n in ('cancel','取消'))]
                if len(launch)==1:selected=launch[0]
                elif len(cards)==1:selected=cards[0]
                else:raise SpecialActionUnavailable('launch_option_not_unique')
            else:raise SpecialActionUnavailable('ability_suboption_missing')
            p.choice=choice_key(ui);p.clicked_id=selected['entity_id']
            self.press(p,geometry,selected,'ability_selected')
            return 'waiting_result'
        if p.phase=='ability_selected':
            if (choice.get('shown') and choice_key(ui)==p.choice
                    and not ui.get('target_mode')
                    and ui.get('selected_suboption')!=p.clicked_id):return 'waiting_result'
            p.phase='after_choice'
        if p.phase=='after_choice':
            if ui.get('target_mode'):
                if not p.target_id:raise SpecialActionUnavailable('ability_target_missing')
                cards=list(ui.get('board',[]))+list(ui.get('hand',[]))+list(ui.get('enemy_board',[]))+[
                    c for c in (ui.get('hero'),ui.get('enemy_hero')) if c]
                matches=[c for c in cards if c.get('entity_id')==p.target_id]
                if len(matches)!=1:raise SpecialActionUnavailable('ability_target_changed')
                self.press(p,geometry,matches[0],'verify');return 'waiting_result'
            held=ui.get('held_card') or {}
            if held.get('entity_id')==p.source['entity_id']:
                reference=p.action.get('position')
                if reference is None and held.get('card_type') in ('MINION','LOCATION'):
                    reference=len(ui.get('board',[]))+1
                if reference is not None:
                    enemy=p.action.get('using_disguised')==1
                    count=len(ui.get('enemy_board' if enemy else 'board',[]))
                    gap=int(reference)-1
                    if not 0<=gap<=count<7:raise SpecialActionUnavailable('placement_invalid')
                    with self.click.hearthstone_action_session(geometry):
                        (self.click.put_enemy_minion if enemy else self.click.put_minion)(gap,count)
                elif p.target_id:
                    selected=next((c for c in ui.get('board',[])+ui.get('enemy_board',[])+[c for c in (ui.get('hero'),ui.get('enemy_hero')) if c] if c.get('entity_id')==p.target_id),None)
                    if selected is None:raise SpecialActionUnavailable('ability_target_changed')
                    self.press(p,geometry,selected,'verify');return 'waiting_result'
                elif held.get('card_type') in ('SPELL','WEAPON','HERO'):
                    with self.click.hearthstone_action_session(geometry):self.click.click_middle()
                    p.phase='verify';return 'waiting_result'
                else:raise SpecialActionUnavailable('held_card_destination_missing')
                p.phase='source_selected';return 'waiting_result'
            p.phase='verify';return 'waiting_result'
        if p.phase in ('select','toggle_pending','confirm_pending'):
            return self.select(p,geometry,ui)
        return 'waiting_result'

    def assemble(self,p,geometry,ui):
        assembly=ui.get('assemble') or {}
        if p.phase=='assemble_confirm_pending':return 'waiting_result'
        if not assembly.get('shown') or assembly.get('id')!=p.choice[1]:
            self.record('cancelled',p,reason='assemble_context_changed');self.pending=None
            return 'waiting_recommendation_update'
        if (assembly.get('target') or {}).get('entity_id')!=p.choice[2]:raise SpecialActionUnavailable('assemble_target_changed')
        if assembly.get('submitted') or assembly.get('closing'):return 'waiting_result'
        if p.phase=='assemble_select':
            if assembly.get('selected_id')==p.desired:p.phase='assemble_select_pending'
            else:
                options=[c for c in assembly.get('options',[]) if c.get('entity_id')==p.desired and c.get('index')==p.clicked_id]
                if len(options)!=1:raise SpecialActionUnavailable('assemble_choice_changed')
                self.press(p,geometry,options[0],'assemble_select_pending');return 'waiting_result'
        if p.phase=='assemble_select_pending':
            if assembly.get('selected_id')!=p.desired:return 'waiting_result'
            if assembly.get('submitted') or assembly.get('closing'):return 'waiting_result'
            confirm=assembly.get('confirm') or {}
            if confirm.get('active') is not True:return 'waiting_result'
            self.press(p,geometry,confirm,'assemble_confirm_pending')
        return 'waiting_result'

    def select(self,p,geometry,ui):
        choice=ui.get('choice') or {}
        if not choice.get('shown') or not choice.get('cards'):return 'waiting_result'
        current_key=choice_key(ui)
        if p.choice is not None and current_key!=p.choice:
            raise SpecialActionUnavailable('selection_context_changed')
        p.choice=current_key
        if not choice.get('suboption') and choice.get('id') in ui.get('answered_choice_ids',[]):
            self.completed.add(p.key);self.record('already_answered',p,choice_id=choice.get('id'))
            self.pending=None
            return 'waiting_recommendation_update'
        references=((p.action.get('target') or p.action.get('opp-target') or p.action.get('oppTarget'))
                    if p.action['actionName'] in ('assemble','choice') else p.action.get('card'))
        if isinstance(references,dict):references=[references]
        if not isinstance(references,list):raise SpecialActionUnavailable('selection_reference_missing')
        if p.desired is None:
            # After a real timeline restore the client can leave only Keep
            # actionable while the box still repeats its pre-rewind packet.
            # Complete this forced confirmation only when it is the sole live
            # choice, never choose Keep over an actionable Rewind button.
            reference=references[0] if len(references)==1 else {}
            hud=ui.get('rewind') or {}
            if (p.timeline_generation>0 and reference.get('cardId')=='TIME_000tb'
                    and hud.get('shown') and not hud.get('closing')
                    and hud.get('id')==choice.get('id')):
                active=[b for b in hud.get('options',[]) if b.get('active') is True]
                if len(active)==1 and active[0].get('card_id')=='TIME_000ta':
                    eligible=[c for c in choice['cards'] if c.get('entity_id')==active[0].get('entity_id')
                              and c.get('card_id')=='TIME_000ta']
                    if len(eligible)==1:
                        references=[dict(cardId='TIME_000ta',entityId=eligible[0]['entity_id'])]
                        p.rewind_followup=True
                        self.record('forced_rewind_confirmation',p,entity_id=eligible[0]['entity_id'],origin='client_only_legal_choice')
            if choice.get('display')=='Target' and p.action['actionName']=='choice':
                from src.component_targets import references as target_references
                desired=[]
                for side,zone,reference in target_references(p.action):
                    pool=[c for c in choice['cards'] if c.get('owner_side')==side]
                    if zone=='HAND':pool=[c for c in pool if c.get('zone')=='HAND']
                    if zone=='HERO':pool=[c for c in pool if c.get('card_type')=='HERO']
                    desired.append(match_card(pool,reference,presented=True))
            else:desired=[match_card(choice['cards'],r,presented=True) for r in references]
            p.desired={c['entity_id'] for c in desired}
            if len(p.desired)!=len(desired):raise SpecialActionUnavailable('duplicate_selection_reference')
        selected={c['entity_id'] for c in choice.get('selected',[])}
        if p.phase=='toggle_pending':
            if selected==p.selected_before:return 'waiting_result'
            expected=p.selected_before^{p.clicked_id}
            if selected!=expected:raise SpecialActionUnavailable('selection_toggled_unexpectedly')
            p.phase='select'
        if p.phase=='confirm_pending':return 'waiting_result'
        minimum,maximum=choice.get('count_min'),choice.get('count_max')
        suboption=choice.get('suboption')
        if not suboption and (not isinstance(minimum,int) or not isinstance(maximum,int)):
            raise SpecialActionUnavailable('selection_bounds_missing')
        if not suboption and not minimum<=len(p.desired)<=maximum:
            raise SpecialActionUnavailable('selection_count_out_of_bounds')
        if suboption or maximum==minimum==1:
            if len(p.desired)!=1:raise SpecialActionUnavailable('single_choice_requires_one_card')
            card=next(c for c in choice['cards'] if c['entity_id'] in p.desired)
            if card.get('choice_ready') is False:return 'waiting_result'
            if choice.get('display')=='Rewind' or card.get('card_id') in ('TIME_000ta','TIME_000tb'):
                hud=ui.get('rewind') or {}
                if not hud.get('shown') or hud.get('closing'):return 'waiting_result'
                if hud.get('id')!=choice.get('id'):
                    raise SpecialActionUnavailable('rewind_choice_context_changed')
                buttons=[b for b in hud.get('options',[]) if b.get('entity_id')==card['entity_id']
                         and b.get('card_id')==card['card_id']]
                if len(buttons)!=1:raise SpecialActionUnavailable('rewind_button_identity_missing')
                if buttons[0].get('active') is not True:return 'waiting_result'
                card=buttons[0]
            self.press(p,geometry,card,'verify');return 'waiting_result'
        difference=p.desired^selected
        if difference:
            card=next(c for c in choice['cards'] if c['entity_id'] in difference)
            if card.get('choice_ready') is False:return 'waiting_result'
            p.selected_before=selected;p.clicked_id=card['entity_id']
            self.press(p,geometry,card,'toggle_pending');return 'waiting_result'
        confirm=choice.get('confirm')
        if not confirm or not confirm.get('active'):return 'waiting_result'
        self.press(p,geometry,confirm,'confirm_pending');return 'waiting_result'
