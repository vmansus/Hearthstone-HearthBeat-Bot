"""Resolve structured recommendation targets without discarding their identities."""
from manual_controller import Target
from src.hand_targets import hand_target_profile

class ComponentTargetError(ValueError):pass

def references(action):
 result=[]
 for aliases,side,zone in ((('target','targets'),'friendly',None),
  (('opp-target','oppTarget'),'enemy',None),
  (('target-hero','targetHero'),'friendly','HERO'),
  (('opp-target-hero','oppTargetHero'),'enemy','HERO')):
  found=[action[k] for k in aliases if action.get(k) is not None]
  if len(found)>1:raise ComponentTargetError('duplicate_target_alias')
  if not found:continue
  for ref in (found[0] if isinstance(found[0],list) else [found[0]]):
   if not isinstance(ref,dict):raise ComponentTargetError('invalid_target_reference')
   explicit=ref.get('ZONE',ref.get('zone',zone))
   if explicit is not None:
    explicit=str(explicit).upper()
    if explicit in ('BOARD','BATTLEFIELD'):explicit='PLAY'
    if explicit not in ('HAND','PLAY','HERO'):raise ComponentTargetError('target_zone_unavailable')
   result.append((side,explicit,ref))
 return tuple(result)

def matches(entity,ref):
 card=ref.get('cardId',ref.get('card_id'))
 identity=ref.get('entityId',ref.get('entity_id'))
 position=ref.get('ZONE_POSITION',ref.get('position'))
 return ((card is None or getattr(entity,'card_id',None)==card)
  and (identity is None or str(getattr(entity,'entity_id',None))==str(identity))
  and (position is None or getattr(entity,'zone_pos',None)==position))

def resolve(action,state):
 output=[]
 source=(action.get('card') or {})
 profile=hand_target_profile(source.get('cardId'))
 for side,zone,ref in references(action):
  if zone is None and side=='enemy' and profile=='opponent_hand':zone='HAND'
  if zone=='HERO':
   hero=getattr(state,'my_hero' if side=='friendly' else 'oppo_hero',None)
   if hero is None or not matches(hero,ref):raise ComponentTargetError('target_identity_changed')
   output.append(Target(side,'hero',None,hero.entity_id));continue
  pool=[]
  prefix='my_' if side=='friendly' else 'oppo_'
  # Legacy slot-only packets keep board semantics. Identity-rich packets can
  # distinguish a hand card from a character at the same numbered slot.
  default_hand=side=='friendly' and profile=='hand_only'
  identity_rich=any(ref.get(k) is not None for k in ('cardId','card_id','entityId','entity_id'))
  for kind,name in (('hand','hand_cards'),('minion','minions'),('location','locations')):
   if zone=='HAND' and kind!='hand':continue
   if zone=='PLAY' and kind=='hand':continue
   if zone is None and default_hand and kind!='hand':continue
   if zone is None and not default_hand and not identity_rich and kind=='hand':continue
   for index,entity in enumerate(getattr(state,prefix+name,())):
    if matches(entity,ref):pool.append(Target(side,kind,index,getattr(entity,'entity_id',None)))
  if len(pool)!=1:raise ComponentTargetError('target_identity_ambiguous' if pool else 'target_identity_changed')
  if pool[0].entity_id is None:raise ComponentTargetError('target_identity_missing')
  output.append(pool[0])
 return tuple(output)
