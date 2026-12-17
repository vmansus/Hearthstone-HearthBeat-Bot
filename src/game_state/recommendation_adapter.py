"""Map display slots in HSAng instructions to identity-bound manual actions."""

from dataclasses import dataclass, replace

from manual_controller import (
    AttackAction, DiscoverChoiceAction, EndTurnAction, HeroPowerAction,
    PlayCardAction, Target, UseLocationAction,
    HandToDeckAction,
    BoardAbilityAction,
)
from src.recommendation_models import ActionKind
from src.hand_targets import hand_target_profile


class RecommendationStateError(ValueError):
    pass


@dataclass(frozen=True)
class BoardEntry:
    kind: str
    collection_index: int
    entity: object


@dataclass(frozen=True)
class AdaptedAction:
    manual_action: object
    source_entity_id: str | None
    target_entity_id: str | None
    postcondition: str


def ordered_board(state, side):
    minions = state.my_minions if side == "friendly" else state.oppo_minions
    locations = (getattr(state, "my_locations", []) if side == "friendly"
                 else getattr(state, "oppo_locations", []))
    entries = [BoardEntry("minion", i, entity)
               for i, entity in enumerate(minions)]
    entries.extend(BoardEntry("location", i, entity)
                   for i, entity in enumerate(locations))
    positions = [getattr(entry.entity, "zone_pos", 0) for entry in entries]
    if any(position <= 0 for position in positions):
        raise RecommendationStateError("board_position_unknown")
    if len(set(positions)) != len(positions):
        raise RecommendationStateError("duplicate_board_position")
    return tuple(sorted(entries, key=lambda entry: entry.entity.zone_pos))


def board_slot(state, side, one_based_index):
    board = ordered_board(state, side)
    if not 1 <= one_based_index <= len(board):
        raise RecommendationStateError("board_slot_out_of_range")
    return board[one_based_index - 1]


def adapt_action(proposed, state):
    component=getattr(proposed,'component_action',None)
    if not isinstance(component,dict):return _adapt_action_slots(proposed,state)
    from src.component_targets import resolve
    targets=resolve(component,state)
    if not targets:return _adapt_action_slots(proposed,state)
    if proposed.action==ActionKind.ATTACK:
        if len(targets)!=1 or targets[0].side!='enemy' or targets[0].kind not in ('minion','hero'):
            raise RecommendationStateError('invalid_attack_target')
        adapted=_adapt_action_slots(proposed,state)
    else:
        adapted=_adapt_action_slots(replace(proposed,target=None),state)
    action=adapted.manual_action
    if not hasattr(action,'target'):raise RecommendationStateError('unexpected_structured_target')
    changes={'target':targets[0]}
    if hasattr(action,'targets'):changes['targets']=targets
    if hasattr(action,'target_reference_verified'):changes['target_reference_verified']=True
    return replace(adapted,manual_action=replace(action,**changes),target_entity_id=targets[0].entity_id)


def _adapt_action_slots(proposed, state):
    if proposed.turn_number != state.game_num_turns_in_play:
        raise RecommendationStateError("turn_changed")
    if proposed.action == ActionKind.PLAY_CARD:
        return _adapt_play_card(proposed, state)
    if proposed.action == ActionKind.CHOOSE_CARD_ID:
        return _adapt_choice_identity(proposed.choice_card_id,state)
    if proposed.action == ActionKind.USE_BOARD_ABILITY:
        entry=board_slot(state,'friendly',proposed.source.index)
        source=entry.entity
        target,target_id=_adapt_character_target(proposed.target,state)
        return AdaptedAction(BoardAbilityAction(source.zone_pos-1,source.card_id,source.entity_id,target),
            source.entity_id,target_id,'board_ability_changed')
    if proposed.action == ActionKind.HAND_TO_DECK:
        index=proposed.source.index-1
        if not 0<=index<len(state.my_hand_cards):raise RecommendationStateError('hand_slot_out_of_range')
        card=state.my_hand_cards[index]
        entity_id=getattr(card,'entity_id',None)
        if entity_id is None:raise RecommendationStateError('hand_identity_unknown')
        return AdaptedAction(HandToDeckAction(index,card.card_id,proposed.special_mode,entity_id),
            entity_id,None,'deck_'+proposed.special_mode)
    if proposed.action == ActionKind.USE_HERO_POWER:
        power = getattr(state, "my_hero_power", None)
        target=getattr(proposed,'target',None)
        manual_target=None;target_id=None
        if target is not None:
            if target.owner not in ('enemy','friendly'):
                raise RecommendationStateError('hero_power_target_side_unknown')
            if target.kind=='hero':
                entity=getattr(state,'oppo_hero' if target.owner=='enemy' else 'my_hero',None)
                if entity is None:raise RecommendationStateError('hero_power_target_unavailable')
                target_id=getattr(entity,'entity_id',None)
                manual_target=Target(target.owner,'hero',None,target_id)
            elif target.kind=='board_slot':
                entry=board_slot(state,target.owner,target.index)
                if entry.kind!='minion':raise RecommendationStateError('hero_power_target_not_minion')
                target_id=getattr(entry.entity,'entity_id',None)
                manual_target=Target(target.owner,'minion',entry.collection_index,target_id)
            else:raise RecommendationStateError('hero_power_target_unsupported')
        return AdaptedAction(HeroPowerAction(target=manual_target),
                             getattr(power, "entity_id", None), target_id,
                             "hero_power_changed")
    if proposed.action == ActionKind.ATTACK:
        return _adapt_attack(proposed, state)
    if proposed.action == ActionKind.USE_LOCATION:
        entry = board_slot(state, "friendly", proposed.source.index)
        if entry.kind != "location":
            raise RecommendationStateError("source_not_location")
        location = entry.entity
        target,target_id = _adapt_character_target(proposed.target,state)
        manual = UseLocationAction(
            entry.collection_index, location.card_id,
            getattr(location, "entity_id", None),target=target)
        return AdaptedAction(manual, getattr(location, "entity_id", None),
                             target_id, "location_changed")
    if proposed.action == ActionKind.CHOOSE_DISCOVER:
        choice_count = getattr(state, "discover_choice_count", None)
        if choice_count not in range(1,21):
            raise RecommendationStateError("discover_choice_count_unavailable")
        if (proposed.source is None
                or proposed.source.kind != "discover_slot"
                or proposed.source.owner != "friendly"
                or not 1 <= proposed.source.index <= choice_count):
            raise RecommendationStateError("discover_slot_out_of_range")
        return AdaptedAction(
            DiscoverChoiceAction(
                proposed.source.index - 1, choice_count),
            None, None, "choice_resolved")
    if proposed.action == ActionKind.END_TURN:
        return AdaptedAction(EndTurnAction(), None, None, "turn_changed")
    raise RecommendationStateError("unsupported_action")


def _adapt_choice_identity(card_id,state):
    count=getattr(state,'discover_choice_count',None)
    if count not in range(1,21):raise RecommendationStateError('choice_ui_not_ready')
    cards=getattr(state,'general_choice_cards',{})
    matches=[index for index,card in cards.items() if card.get('card_id')==card_id]
    if len(matches)!=1:raise RecommendationStateError('choice_identity_not_unique')
    index=matches[0]
    if not 0<=index<count:raise RecommendationStateError('choice_index_invalid')
    return AdaptedAction(DiscoverChoiceAction(index,count,choice_id=state.general_choice_id,card_id=card_id),
        cards[index].get('entity_id'),None,'choice_resolved')


def _adapt_character_target(target,state):
    if target is None:return None,None
    side=target.owner
    if side not in ('enemy','friendly'):
        raise RecommendationStateError('target_side_unknown')
    if target.kind=='hero':
        entity=getattr(state,'oppo_hero' if side=='enemy' else 'my_hero',None)
        if entity is None:raise RecommendationStateError('target_hero_missing')
        entity_id=getattr(entity,'entity_id',None)
        return Target(side,'hero',None,entity_id),entity_id
    if target.kind not in ('board_slot','minion_slot','location_slot'):raise RecommendationStateError('target_zone_unsupported')
    entry=board_slot(state,side,target.index)
    if target.kind=='minion_slot' and entry.kind!='minion':raise RecommendationStateError('target_not_minion')
    if target.kind=='location_slot' and entry.kind!='location':raise RecommendationStateError('target_not_location')
    entity_id=getattr(entry.entity,'entity_id',None)
    return Target(side,entry.kind,entry.collection_index,entity_id),entity_id


def _adapt_play_card(proposed, state):
    index = proposed.source.index - 1
    if not 0 <= index < len(state.my_hand_cards):
        raise RecommendationStateError("hand_slot_out_of_range")
    card = state.my_hand_cards[index]
    gap = None
    manual_target = None
    target_id = None
    if card.cardtype in {"MINION", "LOCATION"}:
        placement_side=proposed.destination.owner if proposed.destination is not None else 'friendly'
        if placement_side not in ('friendly','enemy') or (placement_side=='enemy' and card.cardtype!='MINION'):
            raise RecommendationStateError('invalid_placement_side')
        board_count = len(ordered_board(state, placement_side))
        gap = (board_count if proposed.destination is None
               else proposed.destination.index - 1)
        if not 0 <= gap <= board_count:
            raise RecommendationStateError("minion_destination_out_of_range")
    if proposed.target is not None:
        if (getattr(proposed,'component_action',None) is None
                and hand_target_profile(card.card_id)=='opponent_hand'):
            raise RecommendationStateError('public_opponent_hand_choice_required')
        if (getattr(proposed,'component_action',None) is None
                and hand_target_profile(card.card_id)=='hand_or_board'
                and proposed.target.kind=='board_slot'):
            raise RecommendationStateError('target_zone_ambiguous')
        if (proposed.target.kind=='hand_slot'
                or (hand_target_profile(card.card_id)=='hand_only'
                    and proposed.target.owner=='friendly' and proposed.target.kind=='board_slot')):
            if proposed.target.owner!='friendly' or hand_target_profile(card.card_id) not in ('hand_only','hand_or_board'):
                raise RecommendationStateError('hand_target_not_supported')
            target_index = proposed.target.index - 1
            if not 0<=target_index<len(state.my_hand_cards) or target_index==index:
                raise RecommendationStateError('hand_target_out_of_range')
            target_id=getattr(state.my_hand_cards[target_index],'entity_id',None)
            manual_target = Target(
                "friendly", "hand", target_index,target_id)
        elif proposed.card_type in ("SPELL","MINION"):
            manual_target,target_id=_adapt_character_target(proposed.target,state)
        else:
            raise RecommendationStateError("targeted_action_unsupported")
    manual = PlayCardAction(
        index, card.card_id, card.cardtype, gap_index=gap,
        target=manual_target,
        hand_entity_id=getattr(card, "entity_id", None),
        placement_side=proposed.destination.owner if proposed.destination is not None else 'friendly')
    return AdaptedAction(
        manual, getattr(card, "entity_id", None), target_id,
                         "hand_card_left")


def _adapt_attack(proposed, state):
    if proposed.source.kind == "hero":
        hero = getattr(state, "my_hero", None)
        if hero is None:
            raise RecommendationStateError("friendly_hero_missing")
        source_target = Target(
            "friendly", "hero", None, getattr(hero, "entity_id", None))
        source_id = getattr(hero, "entity_id", None)
    else:
        source = board_slot(state, "friendly", proposed.source.index)
        if source.kind != "minion":
            raise RecommendationStateError("source_not_minion")
        source_id = getattr(source.entity, "entity_id", None)
        source_target = Target(
            "friendly", "minion", source.collection_index, source_id)
    if proposed.target.kind == "hero":
        hero = getattr(state, "oppo_hero", None)
        if hero is None:
            raise RecommendationStateError("enemy_hero_missing")
        target_id = getattr(hero, "entity_id", None)
        manual_target = Target("enemy", "hero", None, target_id)
    else:
        target = board_slot(state, "enemy", proposed.target.index)
        if target.kind != "minion":
            raise RecommendationStateError("target_not_minion")
        target_id = getattr(target.entity, "entity_id", None)
        manual_target = Target("enemy", "minion", target.collection_index,
                               target_id)
    postcondition = ("hero_combat_state_changed"
                     if proposed.source.kind == "hero"
                     else "combat_state_changed")
    return AdaptedAction(AttackAction(source_target, manual_target),
                         source_id, target_id, postcondition)
