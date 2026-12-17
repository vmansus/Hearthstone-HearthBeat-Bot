"""Validate recommendation evidence immediately before execution."""

from src.recommendation_config import RecommendationConfig
from src.recommendation_models import ValidationResult


class ConsumedActionStore:
    def __init__(self):
        self._keys = set()

    @staticmethod
    def key_for(proposed, adapted):
        return (
            proposed.turn_number, proposed.log_revision,
            proposed.normalized_instruction, adapted.source_entity_id,
            adapted.target_entity_id,
        )

    def contains(self, key):
        return key in self._keys

    def mark_consumed(self, key):
        self._keys.add(key)


class RecommendationValidator:
    def __init__(self, config=None):
        self.config = config or RecommendationConfig()

    def validate(self, proposed, adapted, stable_frame, current_frame,
                 current_ocr, state, log_revision,
                 flow_state, consumed, stopped):
        # State/identity freshness must be checked before frame/control gates.
        if proposed.turn_number != state.game_num_turns_in_play:
            return ValidationResult.reject("turn_changed")
        if proposed.log_revision != log_revision:
            return ValidationResult.reject("revision_changed")
        if proposed.ocr_confidence < self.config.min_ocr_confidence:
            return ValidationResult.reject("ocr_confidence")
        if proposed.semantic_confidence < 1.0:
            return ValidationResult.reject("semantic_confidence")
        if not getattr(state, "is_my_turn", False):
            return ValidationResult.reject("not_player_turn")
        if stable_frame.frame_id != proposed.frame_id:
            return ValidationResult.reject("stale_frame")
        if current_ocr.frame_id != current_frame.frame_id:
            return ValidationResult.reject("current_ocr_frame")
        if current_ocr.normalized_text != proposed.normalized_instruction:
            return ValidationResult.reject("recommendation_changed")
        if current_frame.window_geometry is None:
            return ValidationResult.reject("window")
        if stable_frame.window_geometry != current_frame.window_geometry:
            return ValidationResult.reject("window_geometry_changed")
        if stopped:
            return ValidationResult.reject("stopped")
        if flow_state != "PLAYER_TURN":
            return ValidationResult.reject("flow_state")
        if not self.component_source_matches(current_frame,adapted,state):
            return ValidationResult.reject('component_source_not_ready')
        if not self.component_targets_match(current_frame,adapted,state):
            return ValidationResult.reject('component_target_not_ready')
        key = consumed.key_for(proposed, adapted)
        if consumed.contains(key):
            return ValidationResult.reject("already_consumed")
        return ValidationResult.allow((adapted, key))

    @staticmethod
    def component_targets_match(frame,adapted,state):
        payload=getattr(frame,'payload',None)
        if not isinstance(payload,dict) or not payload.get('data'):return True
        action=payload['data'][0]
        if action.get('actionName') in ('trade','forge','prepare','choice','choose','discard','assemble'):return True
        from src.component_targets import resolve
        try:targets=resolve(action,state)
        except ValueError:return False
        if not targets:return True
        actual=getattr(adapted.manual_action,'targets',()) or (getattr(adapted.manual_action,'target',None),)
        if actual and getattr(adapted.manual_action,'target',None)!=actual[0]:return False
        if actual and adapted.target_entity_id!=getattr(actual[0],'entity_id',None):return False
        return len(actual)==len(targets) and all(a==b for a,b in zip(actual,targets))

    @staticmethod
    def component_source_matches(frame,adapted,state):
        payload=getattr(frame,'payload',None)
        if not isinstance(payload,dict) or not payload.get('data'):return True
        if payload['data'][0].get('actionName') in ('choose','discard','assemble'):
            # The adapter resolved the selected card against this exact live
            # choice. These packets describe an option, not a board source.
            action=adapted.manual_action
            return (getattr(action,'choice_id',None)==getattr(state,'general_choice_id',None)
                and getattr(action,'choice_id',None) is not None
                and getattr(state,'general_choice_cards',{}).get(action.choice_index,{}).get('card_id')==action.card_id)
        expected=payload['data'][0].get('card')
        if not isinstance(expected,dict):return True
        if not expected.get('cardId') and expected.get('entityId',expected.get('entity_id')) is None:return True
        entities=[]
        for name in ('my_hand_cards','my_minions','my_locations'):
            entities.extend(getattr(state,name,()))
        for name in ('my_hero','my_hero_power'):
            entity=getattr(state,name,None)
            if entity is not None:entities.append(entity)
        source=next((x for x in entities if getattr(x,'entity_id',None)==adapted.source_entity_id),None)
        if source is None:return False
        from src.component_targets import matches
        if not matches(source,expected):return False
        zone=expected.get('ZONE',expected.get('zone'))
        if zone is not None:
            in_hand=any(getattr(c,'entity_id',None)==adapted.source_entity_id for c in getattr(state,'my_hand_cards',()))
            if str(zone).upper()=='HAND' and not in_hand:return False
            if str(zone).upper() in ('PLAY','BOARD','BATTLEFIELD') and in_hand:return False
        return True
