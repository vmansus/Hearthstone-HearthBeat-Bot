"""Staged, identity-bound interactions for structured multi-step box actions."""
from dataclasses import dataclass, field
from functools import lru_cache
import json
from src.card_catalog import data_root
from src.component_targets import references
from src.hand_targets import hand_target_profile
from src.special_action_flow import PendingSpecial, SpecialActionUnavailable, match_card, all_sources

PLAYS=frozenset(('play_minion','play_special','play_weapon','play_hero','play_location'))
SOURCES=PLAYS|{'hero_skill','location_power'}

@lru_cache(maxsize=1)
def traits():
 result={}
 for c in json.loads((data_root()/'cards.json').read_text(encoding='utf8')):
  if c.get('type')=='MINION':
   result[c['id']]={'magnetic':'MAGNETIC' in c.get('mechanics',()),'old_god':'<b>古神</b>' in c.get('text',''),'races':tuple(c.get('races') or ([c['race']] if c.get('race') else [])),'text':c.get('text','') if 'MAGNETIC' in c.get('mechanics',()) else ''}
 return result

def handles(frame):
 payload=getattr(frame,'payload',None)
 if not isinstance(payload,dict) or not payload.get('data'):return False
 a=payload['data'][0];kind=a.get('actionName')
 # Box encodes on-board Old God abilities as attacks with a subOption,
 # including abilities without an attack target. Ordinary attacks must still
 # use the attack parser and its required-target checks.
 if kind=='minion_attack':
  return bool(a.get('subOption') and traits().get((a.get('card') or {}).get('cardId'),{}).get('old_god'))
 if kind in ('titan_power','common_action'):
  return bool(isinstance(a.get('subOption'),list) or any(isinstance(a.get(k),list) for k in ('target','targets','opp-target','oppTarget')) or traits().get((a.get('card') or {}).get('cardId'),{}).get('old_god'))
 if kind not in SOURCES:return False
 if kind=='location_power':return True
 return bool(references(a) or a.get('subOption') or traits().get((a.get('card') or {}).get('cardId'),{}).get('magnetic'))

def choice_token(choice):
 return (choice.get('id'),choice.get('instance'),choice.get('source'),
  (choice.get('parent') or {}).get('entity_id'),tuple(c.get('entity_id') for c in choice.get('cards',())),
  tuple(choice.get('local_selected_ids',())))

@dataclass
class PendingInteraction(PendingSpecial):
 structured: bool = True
 targets: tuple = ()
 target_step: int = 0
 awaiting_target: bool = False
 target_token: object = None
 placement_sent: bool = False
 cast_sent: bool = False
 selections: list = field(default_factory=list)
 selection_step: int = 0
 choice_sent: object = None
 last_progress: float = 0
 source_left: bool = False
 magnetic_host: object = None
 packet_sequence: object = None
 expected_choices: set = field(default_factory=set)
 location_retries: int = 0
 spell_retries: int = 0

class StructuredInteraction:
 def __init__(self,owner):self.owner=owner

 def _targets(self,action,ui,source):
  result=[]
  for side,zone,ref in references(action):
   if zone is None and side=='enemy' and hand_target_profile(source.get('card_id'))=='opponent_hand':zone='HAND'
   if zone=='HERO':pool=[ui.get('hero' if side=='friendly' else 'enemy_hero')]
   elif side=='enemy' and zone=='HAND':
    choice=ui.get('choice') or {}
    if not choice.get('shown'):
     result.append(None);continue
    pool=choice.get('cards',[])
   else:
    board=ui.get('board' if side=='friendly' else 'enemy_board',[])
    hand=ui.get('hand',[]) if side=='friendly' else []
    if zone=='HAND':pool=hand
    elif zone=='PLAY':pool=board
    elif side=='friendly' and hand_target_profile(source.get('card_id'))=='hand_only':pool=hand
    else:pool=board+hand
    # Real legal target IDs may disambiguate two copies in different zones.
    legal={t for o in ui.get('options',[]) if o.get('entity_id')==source.get('entity_id') for t in o.get('targets',[])}
    if legal:pool=[c for c in pool if c.get('entity_id') in legal]
   result.append(match_card([c for c in pool if c],ref)['entity_id'])
  return tuple(result)

 def start(self,frame,state):
  o=self.owner;a=frame.payload['data'][0];geometry,ui=o.snapshot()
  if not ui.get('is_my_turn') or not state.is_my_turn:return 'opponent_turn'
  if ui.get('input_enabled') is False:return 'client_animation_pending'
  if getattr(state,'game_state','RUNNING')!='RUNNING' or getattr(state,'game_step','MAIN_ACTION')!='MAIN_ACTION':return 'game_animation_or_transition'
  if frame.payload.get('optionId')!=ui.get('option_id'):return 'waiting_box_option'
  key=json.dumps([getattr(state,'game_generation',None),getattr(state,'timeline_generation',0),state.game_num_turns_in_play,frame.payload,a],sort_keys=True,ensure_ascii=False)
  if key in o.completed:return 'waiting_recommendation_update'
  if key in o.blocked:
   # A delayed targeting arrow can still complete this exact interaction.
   # Do not clear the block for an idle screen or replay the source.
   late=getattr(o,'late_spell',None)
   if not (late and late.key==key and ui.get('target_mode')
           and ui.get('selected_source')==late.source['entity_id']
           and not (ui.get('choice') or {}).get('shown')
           and any(c.get('entity_id')==late.targets[0] and c.get('target_legal') is True
                   for c in all_sources(ui)+ui.get('enemy_board',[])+[ui.get('enemy_hero') or {}])):
    return 'special_action_blocked:'+o.blocked[key]
   o.late_spell=None
   late.last_progress=o.clock()
   o.pending=late
   o.record('late_spell_arrow',late,option_id=ui['option_id'])
   return 'waiting_result'
  kind=a['actionName'];pool=ui.get('hand',[]) if kind in PLAYS else ([ui.get('power')] if kind=='hero_skill' else ui.get('board',[]))
  if kind=='common_action':pool=list(ui.get('hand',[]))+list(ui.get('board',[]))
  legal={v.get('entity_id') for v in ui.get('options',[]) if v.get('error')=='NONE'}
  pool=[c for c in pool if c and c.get('entity_id') in legal]
  if not pool:return 'waiting_box_option'
  source=match_card(pool,a.get('card'))
  p=PendingInteraction(key,a,ui,state.game_num_turns_in_play,getattr(state,'game_generation',None),o.clock(),'source_selected',source=source)
  p.timeline_generation=getattr(state,'timeline_generation',0);p.last_progress=o.clock()
  p.targets=self._targets(a,ui,source);p.packet_sequence=getattr(frame,'frame_id',None)
  p.target_references=references(a)
  visible=all_sources(ui)+ui.get('enemy_board',[])+[c for c in (ui.get('enemy_hero'),) if c]
  p.target_cards=tuple(next((c.get('card_id') for c in visible if c.get('entity_id')==identity),p.target_references[i][2].get('cardId')) for i,identity in enumerate(p.targets))
  if source['entity_id'] in p.targets and kind in PLAYS:raise SpecialActionUnavailable('source_cannot_target_itself_in_hand')
  sub=a.get('subOption');p.selections=list(sub) if isinstance(sub,list) else ([sub] if sub else [])
  if kind=='play_minion' and (source.get('magnetic') or traits().get(source.get('card_id'),{}).get('magnetic')):
   gap=int(a.get('position',len(ui.get('board',[]))+1))-1;board=ui.get('board',[])
   if gap<len(board) and gap>=0 and a.get('using_disguised')!=1:
    host=board[gap];races=traits().get(host.get('card_id'),{}).get('races',())
    allowed={'MECHANICAL'}
    text=traits().get(source['card_id'],{}).get('text','')
    if '野兽' in text:allowed.add('BEAST')
    if '亡灵' in text:allowed.add('UNDEAD')
    compatible=(source['entity_id'] in host['magnetic_sources'] if 'magnetic_sources' in host else bool(allowed.intersection(races) or 'ALL' in races))
    if compatible:p.magnetic_host=host['entity_id']
  held=(ui.get('held_card') or {}).get('entity_id')
  if held and held!=source['entity_id']:return 'client_animation_pending'
  choice=ui.get('choice') or {}
  existing_skill_menu=(source.get('zone')=='PLAY' and source.get('old_god') and choice.get('suboption')
      and (choice.get('parent') or {}).get('entity_id')==source['entity_id'])
  if existing_skill_menu and ui.get('target_mode'):
   selected=next((c for c in choice.get('cards',[]) if c.get('entity_id')==ui.get('selected_suboption')),None)
   if not selected or not p.selections or selected.get('card_id')!=p.selections[0].get('cardId'):return 'waiting_box_option'
   p.selection_step=1
  o.pending=p;o.record('validated',p,source=source['entity_id'],targets=list(p.targets),structured=True,magnetic_host=p.magnetic_host)
  if held!=source['entity_id'] and not existing_skill_menu:
   try:o.press(p,geometry,source,'source_selected')
   except Exception as error:
    if getattr(error,'input_sent',None) is False:
     # No input from this interaction has been submitted. Retaining pending
     # here makes advance wait for a selection that can never arrive, then
     # permanently block the recommendation as unconfirmed. The next poll
     # must instead rebuild and validate it against fresh client state.
     o.record('source_retryable',p,reason='initial_input_not_sent')
     o.pending=None
    raise
  return 'waiting_result'

 def _finish(self,p,ui):
  o=self.owner
  if ((ui.get('choose_both') or p.source.get('choose_both'))
      and p.action['actionName'] in PLAYS
      and not (ui.get('choice') or {}).get('shown')
      and not any(c.get('entity_id')==p.source['entity_id'] for c in ui.get('hand',[]))):
   p.selection_step=len(p.selections)
  if p.target_step<len(p.targets) or p.selection_step<len(p.selections):return False
  if not p.expected_choices.issubset({str(x) for x in ui.get('answered_choice_ids',[])}):return False
  choice=ui.get('choice') or {}
  if choice.get('shown') or ui.get('target_mode') or ui.get('pending_choice_target') or ui.get('game_busy') or (ui.get('held_card') or {}).get('entity_id')==p.source['entity_id'] or ui.get('input_enabled') is False:return False
  if ui.get('option_id') is None or ui.get('option_id')==p.before.get('option_id'):return False
  if p.action['actionName'] in PLAYS:
   if any(c.get('entity_id')==p.source['entity_id'] for c in ui.get('hand',[])):return False
   if p.magnetic_host:
    if any(c.get('entity_id')==p.source['entity_id'] for c in ui.get('board',[])):raise SpecialActionUnavailable('magnetic_not_merged')
    host=next((c for c in ui.get('board',[]) if c.get('entity_id')==p.magnetic_host),None)
    if not host:return False
    if not any(str(e.get('creator'))==p.source['entity_id'] and str(e.get('attached'))==p.magnetic_host for e in host.get('enchantments',[])):return False
    o.finish(p,'magnetic_source_merged_into_intended_host');return True
  if p.source.get('old_god'):
   current=next((c for c in ui.get('board',[]) if c.get('entity_id')==p.source['entity_id']),None)
   if p.source.get('zone')=='HAND' and current is not None:
    o.finish(p,'old_god_played_to_board_and_options_advanced');return True
   before=p.source.get('abilities_used',[]);after=(current or {}).get('abilities_used',[])
   if not before or len(before)!=len(after) or not any(b>a for a,b in zip(before,after)):return False
   o.finish(p,'old_god_ability_used_tag_and_options_advanced');return True
  o.finish(p,'structured_steps_complete_and_server_options_advanced');return True

 def _update_recommendation(self,p,ui,frame):
  if frame is None or getattr(frame,'frame_id',None)==p.packet_sequence:return
  payload=frame.payload;a=payload['data'][0];choice=ui.get('choice') or {}
  if not choice.get('shown'):return
  if a.get('actionName') in ('choice','choose','discard'):
   if payload.get('choiceId')!=choice.get('id'):return
   refs=(a.get('target') or a.get('opp-target') or a.get('oppTarget')) if a.get('actionName')=='choice' else a.get('card')
   p._choice_references=refs if isinstance(refs,list) else [refs]
  elif (choice.get('parent') or {}).get('entity_id')==p.source['entity_id'] and (a.get('card') or {}).get('cardId')==p.source.get('card_id'):
   sub=a.get('subOption')
   token=choice_token(choice)
   if sub and p.selection_step>=len(p.selections) and token not in getattr(p,'_planned_tokens',set()):
    if ui.get('selected_suboption') in ('',None):p.selections.extend(sub if isinstance(sub,list) else [sub])
  p.packet_sequence=getattr(frame,'frame_id',None)

 def _choice(self,p,geometry,ui):
  o=self.owner;c=ui.get('choice') or {};token=choice_token(c)
  if p.choice_sent is not None:
   old_token,entity,before_selected,confirm=p.choice_sent
   selected={x.get('entity_id') for x in c.get('selected',[])}
   if confirm=='single':
    if token==old_token:return 'waiting_result'
    if token[:5]==old_token[:5] and ui.get('selected_suboption')==entity:return 'waiting_result'
   elif token==old_token and (confirm=='confirm' or selected==before_selected):return 'waiting_result'
   p.choice_sent=None
  rollback=(p.choice_sent,p.selection_step,p.target_step,getattr(p,'_choice_references',None),set(p.expected_choices),set(getattr(p,'_planned_tokens',set())))
  def press_step(card):
   try:o.press(p,geometry,card,'choice_pending')
   except Exception as error:
    if getattr(error,'input_sent',None) is False:
     p.choice_sent,p.selection_step,p.target_step,p._choice_references,p.expected_choices,p._planned_tokens=rollback
    raise
  refs=getattr(p,'_choice_references',None)
  if refs is None:
   if not c.get('suboption') and str(c.get('source'))!=p.source['entity_id']:return 'waiting_box_option'
   if p.selection_step<len(p.selections):refs=[p.selections[p.selection_step]]
   elif p.target_step<len(p.targets):
    entity=next((x for x in all_sources(ui)+ui.get('enemy_board',[]) if x.get('entity_id')==p.targets[p.target_step]),None)
    if entity:refs=[{'cardId':entity['card_id']}]
    elif p.targets[p.target_step] is None:refs=[p.target_references[p.target_step][2]]
   if refs is None:return 'waiting_box_option'
  desired=[match_card(c.get('cards',[]),r,presented=True) for r in refs]
  if any(card.get('choice_ready') is False for card in desired):return 'waiting_result'
  minimum,maximum=c.get('count_min'),c.get('count_max')
  single=c.get('suboption') or minimum==maximum==1
  selected={x.get('entity_id') for x in c.get('selected',[])}
  if single:
   if len(desired)!=1:raise SpecialActionUnavailable('single_choice_requires_one_card')
   card=desired[0];p.choice_sent=(token,card['entity_id'],selected,'single')
   if not c.get('suboption'):p.expected_choices.add(str(c.get('id')))
   if not hasattr(p,'_planned_tokens'):p._planned_tokens=set()
   p._planned_tokens.add(token)
   if refs==getattr(p,'_choice_references',None):
    p._choice_references=None
    if (p.selection_step<len(p.selections)
        and card.get('card_id')==p.selections[p.selection_step].get('cardId')):
     p.selection_step+=1
    elif (p.target_step<len(p.targets)
        and str(c.get('source'))==p.source['entity_id']
        and (p.target_cards[p.target_step] in (None,'',card.get('card_id')))):
     p.target_step+=1
   elif p.selection_step<len(p.selections):p.selection_step+=1
   elif p.target_step<len(p.targets):p.target_step+=1
   press_step(card);p.last_progress=o.clock();return 'waiting_result'
  if not isinstance(minimum,int) or not isinstance(maximum,int) or not minimum<=len(desired)<=maximum:raise SpecialActionUnavailable('selection_count_out_of_bounds')
  desired_ids={x['entity_id'] for x in desired}
  if len(desired_ids)!=len(desired):raise SpecialActionUnavailable('duplicate_selection_reference')
  different=selected^desired_ids
  if different:
   card=next(x for x in c['cards'] if x['entity_id'] in different);p.choice_sent=(token,card['entity_id'],selected,'toggle')
   press_step(card);p.last_progress=o.clock();return 'waiting_result'
  confirm=c.get('confirm') or {}
  if not confirm.get('active'):return 'waiting_result'
  p.choice_sent=(token,None,selected,'confirm');p._choice_references=None
  p.expected_choices.add(str(c.get('id')))
  press_step(confirm);p.last_progress=o.clock();return 'waiting_result'

 def advance(self,state,frame=None):
  o=self.owner;p=o.pending;geometry,ui=o.snapshot()
  o.observe_skill_ui(p,ui)
  if (getattr(state,'game_generation',None)!=p.generation or getattr(state,'timeline_generation',0)!=p.timeline_generation or not state.is_my_turn or not ui.get('is_my_turn') or state.game_num_turns_in_play!=p.turn or getattr(state,'is_end',False)):
   o.record('cancelled',p,reason='interaction_context_changed');o.pending=None;return 'opponent_turn'
  held_source=ui.get('held_card') or {}
  source_in_hand=next((c for c in ui.get('hand',[]) if c.get('entity_id')==p.source['entity_id']),None)
  current_source=source_in_hand or (held_source if held_source.get('entity_id')==p.source['entity_id'] else None)
  if current_source and current_source.get('card_id')!=p.source.get('card_id'):
   o.record('cancelled',p,reason='source_transformed_in_hand');o.pending=None;return 'waiting_box_option'
  self._update_recommendation(p,ui,frame)
  if self._finish(p,ui):return 'waiting_recommendation_update'
  if o.recover_skill_menu(p,ui):return 'waiting_result'
  choice=ui.get('choice') or {}
  visible_choice=choice.get('shown') and any(c.get('active') is not False and c.get('choice_ready') is not False for c in choice.get('cards',[]))
  visible_arrow=(ui.get('target_mode') or ui.get('pending_choice_target')) and any(c.get('target_legal') is True for c in all_sources(ui)+ui.get('enemy_board',[]))
  if (ui.get('game_busy') or ui.get('input_enabled') is False) and not (visible_choice or visible_arrow):
   if not hasattr(p,'_pause_since'):p._pause_since=o.clock()
   return 'client_animation_pending'
  if hasattr(p,'_pause_since'):
   p.last_progress+=o.clock()-p._pause_since;del p._pause_since
  # A submitted source click is not evidence that the client picked it up.
  # Retry only an unchanged, single-target hand spell on an idle client.
  if (p.phase=='source_selected' and p.action['actionName']=='play_special'
      and len(p.targets)==1 and not p.selections and not p.target_step
      and not p.cast_sent and not p.awaiting_target and not p.source_left
      and not choice.get('shown') and not ui.get('pending_choice_target')
      and not ui.get('target_mode') and not ui.get('held_card')
      and ui.get('selected_source') in (None,'',0,'0')
      and ui.get('option_id')==p.before.get('option_id')
      and ui.get('input_enabled') is True and ui.get('game_busy') is False
      and p.spell_retries<2 and o.clock()-p.last_progress >= 1.25*(1+p.spell_retries)):
   src=p.source['entity_id']
   sources=[c for c in ui.get('hand',[]) if c.get('entity_id')==src
            and c.get('card_id')==p.source.get('card_id') and c.get('active') is True
            and c.get('position')==p.source.get('position')]
   legal=any(v.get('entity_id')==src and v.get('error')=='NONE'
             and not v.get('subs') and p.targets[0] in (v.get('targets') or [])
             for v in ui.get('options',[]))
   if len(sources)==1 and legal and self._targets(p.action,ui,sources[0])==p.targets:
    p.spell_retries+=1
    p.last_progress=o.clock()
    o.record('spell_source_retry',p,attempt=p.spell_retries,option_id=ui['option_id'])
    o.press(p,geometry,sources[0],'source_selected')
    return 'waiting_result'
  # Revalidate a missed location activation once. Never replay a target or an
  # activation whose options, cooldown or selection state already changed.
  if (p.action['actionName']=='location_power' and p.phase=='source_selected'
      and p.location_retries==0 and o.clock()-p.last_progress>=1
      and ui.get('input_enabled') is True and not ui.get('game_busy')
      and ui.get('option_id')==p.before.get('option_id')
      and not choice.get('shown') and not ui.get('target_mode')
      and not ui.get('pending_choice_target') and not ui.get('held_card')
      and ui.get('selected_source')==p.before.get('selected_source')
      and p.target_step==0 and p.selection_step==0):
   sources=[c for c in ui.get('board',[]) if c.get('entity_id')==p.source['entity_id']
            and c.get('card_id')==p.source.get('card_id') and c.get('card_type')=='LOCATION'
            and c.get('exhausted')==0 and c.get('active') is True]
   legal=any(v.get('entity_id')==p.source['entity_id'] and v.get('error')=='NONE' for v in ui.get('options',[]))
   if len(sources)==1 and legal:
    p.location_retries+=1
    o.record('location_source_retry',p,reason='unchanged_legal_location',option_id=ui.get('option_id'))
    o.press(p,geometry,sources[0],'source_selected')
    p.last_progress=o.clock();return 'waiting_result'
  # Process a late arrow before timing out. Never resend an accepted target.
  late_arrow=(p.phase=='source_selected' and p.target_step==0 and p.targets
              and ui.get('target_mode') and ui.get('selected_source')==p.source['entity_id']
              and ui.get('option_id')==p.before.get('option_id') and not choice.get('shown'))
  if o.clock()-p.last_progress>10 and not late_arrow:
   if (p.phase=='source_selected' and p.action['actionName']=='play_special'
       and len(p.targets)==1 and not p.target_step and not p.selections):
    o.late_spell=p
    o.record('spell_source_timeout',p,held=held_source.get('entity_id'),selected=ui.get('selected_source'),
             target_mode=ui.get('target_mode'),option_id=ui.get('option_id'),retries=p.spell_retries)
   o.blocked[p.key]='unconfirmed_interaction';o.record('unconfirmed',p,phase=p.phase);o.pending=None;return 'special_action_blocked:unconfirmed_interaction'
  selected_skill_target=(choice.get('suboption') and ui.get('target_mode')
      and ui.get('response_mode') in ('OPTION_TARGET','OPTION_REVERSE_TARGET')
      and str(ui.get('selected_source'))==str(p.source['entity_id'])
      and any(c.get('entity_id')==ui.get('selected_suboption') for c in choice.get('cards',[])))
  if choice.get('shown') and not selected_skill_target:
   if choice.get('suboption') and (choice.get('parent') or {}).get('entity_id')!=p.source['entity_id']:raise SpecialActionUnavailable('suboption_parent_changed')
   return self._choice(p,geometry,ui)
  if p.choice_sent is not None:p.choice_sent=None;p.last_progress=o.clock()
  if ui.get('target_mode') or ui.get('pending_choice_target'):
   if p.action['actionName']=='play_special' and not p.selections:
    if ui.get('selected_source') not in (None,'','0',0,p.source['entity_id']):return 'waiting_result'
    if ui.get('option_id')!=p.before.get('option_id'):return 'waiting_result'
   if p.target_step>=len(p.targets):return 'waiting_box_option'
   # Wait for an observed target transition before sending the next arrow.
   legal_targets=tuple(sorted(c['entity_id'] for c in all_sources(ui)+ui.get('enemy_board',[]) if c.get('target_legal') is True))
   token=(ui.get('option_id'),ui.get('selected_source'),ui.get('selected_target'),ui.get('pending_choice_target'),choice.get('id'),choice.get('instance'),legal_targets)
   if p.awaiting_target and token==p.target_token:return 'waiting_result'
   entity_id=p.targets[p.target_step]
   pool=all_sources(ui)+ui.get('enemy_board',[])+[x for x in (ui.get('enemy_hero'),) if x]
   groups={side for side,_,_ in p.target_references}
   if len(groups)>1 and not any(isinstance(p.action.get(k),list) for k in ('target','targets','opp-target','oppTarget')):
    legal=[identity for identity in p.targets[p.target_step:] if any(c.get('entity_id')==identity and c.get('target_legal') is True for c in pool)]
    if len(legal)!=1:raise SpecialActionUnavailable('target_order_ambiguous')
    index=p.targets.index(legal[0],p.target_step)
    if index!=p.target_step:
     for name in ('targets','target_cards','target_references'):
      values=list(getattr(p,name));values[index],values[p.target_step]=values[p.target_step],values[index];setattr(p,name,tuple(values))
    entity_id=p.targets[p.target_step]
   cards=[x for x in pool if x.get('entity_id')==entity_id]
   if len(cards)!=1:raise SpecialActionUnavailable('interaction_target_changed')
   expected_card=p.target_cards[p.target_step]
   if expected_card and cards[0].get('card_id')!=expected_card:raise SpecialActionUnavailable('interaction_target_transformed')
   if cards[0].get('target_legal') is False:raise SpecialActionUnavailable('interaction_target_not_legal')
   old_target=(p.awaiting_target,p.target_token,p.target_step)
   p.awaiting_target=True;p.target_token=token;p.target_step+=1
   try:o.press(p,geometry,cards[0],'target_pending')
   except Exception as error:
    if getattr(error,'input_sent',None) is False:p.awaiting_target,p.target_token,p.target_step=old_target
    raise
   p.last_progress=o.clock();return 'waiting_result'
  if p.awaiting_target:p.awaiting_target=False;p.last_progress=o.clock()
  held=(ui.get('held_card') or {}).get('entity_id')
  if held==p.source['entity_id']:
   if p.source.get('card_type') in ('MINION','LOCATION'):
    if p.placement_sent:return 'waiting_result'
    enemy=p.action.get('using_disguised')==1;count=len(ui.get('enemy_board' if enemy else 'board',[]));gap=int(p.action.get('position',count+1))-1
    if not 0<=gap<=count<7:raise SpecialActionUnavailable('placement_invalid')
    p.placement_sent=True
    with o.click.hearthstone_action_session(geometry):(o.click.put_enemy_minion if enemy else o.click.put_minion)(gap,count)
   elif not p.cast_sent:
    p.cast_sent=True
    with o.click.hearthstone_action_session(geometry):o.click.click_middle()
   else:return 'waiting_result'
   p.last_progress=o.clock();return 'waiting_result'
  return 'waiting_result'
