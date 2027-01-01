"""Execute exactly one validated recommendation and verify its result."""

from contextlib import nullcontext
from dataclasses import dataclass, replace
from enum import Enum
import hashlib
import os
import time

import cv2

from src.recommendation_models import ActionKind
from src.safety.recommendation_validator import ConsumedActionStore


class FlowStepStatus(str, Enum):
    EXECUTED = "executed"
    OBSERVE = "observe"
    RETRY = "retry"


class ResultStatus(str, Enum):
    COMPLETED = "completed"
    WAITING_RECOMMENDATION = "waiting_recommendation"
    RETRY = "retry"


@dataclass(frozen=True)
class FlowStepResult:
    status: FlowStepStatus
    diagnostics: str = ""


class RecommendationFlow:
    def __init__(self, capture, reader, parser, state_supplier, adapter,
                 validator, controller, sleep=time.sleep, clock=time.time,
                 result_timeout=5.0, stopped=lambda: False,
                 consumed=None, action_context=nullcontext, readiness=None):
        self.capture = capture
        self.reader = reader
        self.parser = parser
        self.state_supplier = state_supplier
        self.adapter = adapter
        self.validator = validator
        self.controller = controller
        self.action_context = action_context
        self.readiness = readiness
        self.sleep = sleep
        self.clock = clock
        # Kept for constructor compatibility; result verification no longer
        # waits for a timeout window, it checks once and retries immediately.
        self.result_timeout = result_timeout
        self.stopped = stopped
        self.consumed = consumed or ConsumedActionStore()
        self.waiting_instruction = None
        self.waiting_action_signature = None
        self.waiting_turn_number = None
        self.waiting_action_kind = None
        self.waiting_since = None
        self.pending_result = None
        self.pending_suboption = None
        self.pending_attack = None
        self.special_actions=None

    def observe_opponent_turn(self,state):
        if state.is_my_turn:return
        special=getattr(self,'special_actions',None)
        pending=getattr(special,'pending',None)
        if getattr(pending,'structured',False) is True:
            special.record('cancelled',pending,reason='opponent_turn')
            special.pending=None
        self.pending_suboption=None
        self.pending_attack=None
        if self.pending_result is not None and self.pending_result[0].action==ActionKind.END_TURN:
            print('自动结束回合：已观察到游戏切换回合。',flush=True)
        self.pending_result=None
        self._clear_waiting()

    def run_player_turn_step(self):
        state=None
        try:
            state, revision = self.state_supplier()
            timeline=(getattr(state,'game_generation',None),getattr(state,'timeline_generation',0))
            if getattr(self,'_timeline_key',timeline)!=timeline:
                self.pending_result=None;self.pending_suboption=None;self.pending_attack=None
                self._clear_waiting();self.consumed=ConsumedActionStore()
            self._timeline_key=timeline
            if self.clock()<getattr(self,'_retry_source_at',0) and state.is_my_turn:
                return FlowStepResult(FlowStepStatus.OBSERVE,'client_animation_pending')
            if self.pending_attack is not None:
                if self.stopped():return FlowStepResult(FlowStepStatus.OBSERVE,'stopped')
                return self._advance_attack(state,revision)
            special=getattr(self,'special_actions',None)
            if special is not None:
                if self.stopped():return FlowStepResult(FlowStepStatus.OBSERVE,'stopped')
                if special.pending is not None:
                    if getattr(special.pending,'structured',False) is True:
                        current=None
                        p=special.pending
                        planned=(getattr(self.capture,'uses_planned_choices',False) is True
                                 and (p.selection_step<len(p.selections) or p.target_step<len(p.targets)))
                        if state.is_my_turn and not planned:
                            try:current=self.capture.capture()
                            except Exception as exc:
                                if type(exc).__name__!='BoxDataUnavailable':raise
                        return FlowStepResult(FlowStepStatus.OBSERVE,special.advance(state,current))
                    return FlowStepResult(FlowStepStatus.OBSERVE,special.advance(state))
                if (state.is_my_turn and self.pending_suboption is None
                        and getattr(self.capture,'window_reader',None) is not None):
                    component_frame=self.capture.capture()
                    if special.handles(component_frame) or special.dynamic_handles(component_frame):
                        kind=component_frame.payload['data'][0]['actionName']
                        if kind not in ('choice','choose','discard','assemble') and self.readiness is not None:
                            ready,reason=self.readiness(state)
                            if not ready:return FlowStepResult(FlowStepStatus.OBSERVE,reason)
                        return FlowStepResult(FlowStepStatus.OBSERVE,special.start(component_frame,state))
            if not state.is_my_turn:
                self.observe_opponent_turn(state)
                return FlowStepResult(FlowStepStatus.OBSERVE, "opponent_turn")
            sequence=getattr(self,'pending_suboption',None)
            if sequence is not None:
                if self.stopped():return FlowStepResult(FlowStepStatus.OBSERVE,'stopped')
                if self.clock()-sequence.began>10:
                    self.pending_suboption=None
                    raise ValueError('suboption_ui_timeout')
                geometry_reader=getattr(self.capture,'window_reader',None)
                geometry=(geometry_reader() if geometry_reader is not None else self.capture.capture().window_geometry)
                if geometry.handle!=sequence.frame.window_geometry.handle:
                    raise ValueError('suboption_client_changed')
                with self.action_context(geometry):
                    done=sequence.advance(self.controller,state,geometry)
                if done:
                    self.pending_suboption=None
                    self.pending_result=(sequence.proposed,sequence.adapted,sequence.frame,
                        sequence.before,sequence.revision,sequence.key,self.clock())
                return FlowStepResult(FlowStepStatus.OBSERVE,'waiting_result')
            if self.readiness is not None:
                ready,reason = self.readiness(state)
                if not ready:
                    return FlowStepResult(FlowStepStatus.OBSERVE,reason)
            if self.pending_result is not None:
                proposed, adapted, before_frame, before_state, before_revision, key, submitted_at = self.pending_result
                if self._postcondition(
                        adapted.postcondition, before_state, state,
                        adapted.source_entity_id, adapted.target_entity_id) and revision > before_revision:
                    self.consumed.mark_consumed(key)
                    self._set_waiting(proposed, before_frame)
                    self.pending_result = None
                elif self.clock() - submitted_at < 1.2:
                    return FlowStepResult(FlowStepStatus.OBSERVE,
                                          "waiting_result")
                else:
                    self.pending_result = None
            if (self.waiting_turn_number is not None
                    and self.waiting_turn_number
                    != state.game_num_turns_in_play):
                self._clear_waiting()
            first_frame = None
            previous_waiting_instruction = None
            previous_waiting_action_kind = None
            if self.waiting_instruction is not None:
                first_frame = self.capture.capture()
                signature = self._action_signature(first_frame)
                if (signature == self.waiting_action_signature
                        and self.clock() - self.waiting_since < 2.0):
                    if (self.waiting_action_kind == ActionKind.CHOOSE_DISCOVER
                            and getattr(state, "discover_choice_count", None)
                            in range(1,21)
                            and self.clock() - self.waiting_since >= 1.0):
                        self._clear_waiting()
                    else:
                        return FlowStepResult(
                            FlowStepStatus.OBSERVE,
                            "waiting_recommendation_update")
                else:
                    # A new structured packet may repeat the same slot text
                    # for a different card after the previous card left hand.
                    previous_waiting_instruction = (
                        None if first_frame.pixels is None
                        and signature != self.waiting_action_signature
                        else self.waiting_instruction)
                    previous_waiting_action_kind = self.waiting_action_kind
                    self._clear_waiting()
                    self.reader.invalidate_cache()
            observed = {}
            def frame_supplier():
                nonlocal first_frame
                observed["frame"] = first_frame or self.capture.capture()
                first_frame = None
                return observed["frame"]
            evidence = self.reader.read(
                frame_supplier, self.capture.crop_recommendation)
            stable_frame = observed["frame"]
            if (previous_waiting_instruction is not None
                    and evidence.normalized_text == previous_waiting_instruction):
                if (previous_waiting_action_kind == ActionKind.CHOOSE_DISCOVER
                        and getattr(state, "discover_choice_count", None)
                        in range(1,21)):
                    return FlowStepResult(FlowStepStatus.RETRY,
                                          "discover_choice_still_open")
                self._set_waiting_text(evidence.normalized_text, stable_frame,
                                       state.game_num_turns_in_play,
                                       previous_waiting_action_kind)
                return FlowStepResult(FlowStepStatus.OBSERVE,
                                      "waiting_recommendation_update")
            proposed = self.parser.parse(
                evidence, state.game_num_turns_in_play, revision)
            if proposed.action == ActionKind.MULLIGAN:
                return FlowStepResult(
                    FlowStepStatus.OBSERVE,
                    "stale_mulligan_recommendation")
            adapted = self.adapter(proposed, state)
            fresh_state, fresh_revision = self.state_supplier()
            current_frame = self.capture.capture()
            if (self._action_signature(stable_frame)
                    != self._action_signature(current_frame)):
                checked = self.reader.read_frame(
                    current_frame, self.capture.crop_recommendation)
                if checked.normalized_text != evidence.normalized_text:
                    return FlowStepResult(
                        FlowStepStatus.RETRY, "recommendation_changed")
            current_evidence = replace(evidence,
                                       frame_id=current_frame.frame_id)
            validation = self.validator.validate(
                proposed, adapted, stable_frame, current_frame,
                current_evidence,
                fresh_state, fresh_revision, "PLAYER_TURN", self.consumed,
                self.stopped())
            if not validation.accepted:
                if validation.code=='component_source_not_ready':
                    return FlowStepResult(FlowStepStatus.OBSERVE,'component_source_not_ready')
                return FlowStepResult(FlowStepStatus.RETRY, validation.code)
            adapted, key = validation.value
            if os.environ.get("HS_MESSAGE_TRACE") == "1":
                print(f"recommendation:execute:{time.time():.3f}:"
                      f"{proposed.normalized_instruction}", flush=True)
            with self.action_context(current_frame.window_geometry):
                if self.readiness is not None:
                    ready,reason = self.readiness(fresh_state)
                    if not ready:
                        return FlowStepResult(FlowStepStatus.OBSERVE,reason)
                if proposed.action == ActionKind.END_TURN:
                    print('自动结束回合：开始发送按钮点击。',flush=True)
                if getattr(proposed,'sub_option_card_id',None):
                    from src.suboption_sequence import SuboptionSequence
                    sequence=SuboptionSequence(proposed,adapted,fresh_state,current_frame,fresh_revision,key,self.clock())
                    clicks=self.controller.executor.click
                    sequence.live_reader=(getattr(clicks,'ui_reader',None)
                        if getattr(clicks,'message_input',None) is not None else None)
                    self.pending_suboption=sequence
                    try:
                        sequence.begin(self.controller,fresh_state)
                    except Exception:
                        # No opening input was confirmed. Do not spend ten
                        # seconds waiting for an option UI that never opened.
                        self.pending_suboption=None
                        raise
                    return FlowStepResult(FlowStepStatus.OBSERVE,'waiting_result')
                clicks=getattr(getattr(self.controller,'executor',None),'click',None)
                live=getattr(clicks,'__dict__',{})
                if (proposed.action==ActionKind.ATTACK and live.get('ui_reader') is not None
                        and live.get('message_input') is not None):
                    from src.combat_sequence import CombatSequence
                    self.pending_attack=CombatSequence(proposed,adapted,current_frame,fresh_state,
                        fresh_revision,key,self.clock())
                    return self._advance_attack(fresh_state,fresh_revision)
                result = self.controller.execute(adapted.manual_action, fresh_state)
            if os.environ.get("HS_MESSAGE_TRACE") == "1":
                print(f"recommendation:result:{time.time():.3f}:"
                      f"{result.executed}:{result.recovery_needed}", flush=True)
            if not result.executed or result.recovery_needed:
                if getattr(result,'diagnostic','') == 'input_guard_waiting':
                    return FlowStepResult(FlowStepStatus.OBSERVE,'input_guard_waiting')
                return FlowStepResult(FlowStepStatus.RETRY,
                                      "execution_failed")
            if proposed.action == ActionKind.END_TURN:
                print('自动结束回合：点击调用完成，等待游戏确认。',flush=True)
            verified = self._verify_result(
                proposed, adapted, current_frame,
                fresh_state, fresh_revision)
            if verified == ResultStatus.COMPLETED:
                self.consumed.mark_consumed(key)
                return FlowStepResult(FlowStepStatus.EXECUTED)
            if verified == ResultStatus.WAITING_RECOMMENDATION:
                if proposed.action == ActionKind.END_TURN:
                    print('自动结束回合：已观察到游戏切换回合。',flush=True)
                # A discover click is not complete while Power.log still
                # exposes a choice UI.  Keep it retryable until that UI
                # closes; all other confirmed actions retain duplicate
                # execution protection.
                if proposed.action != ActionKind.CHOOSE_DISCOVER:
                    self.consumed.mark_consumed(key)
                self._set_waiting(proposed, current_frame)
                return FlowStepResult(
                    FlowStepStatus.OBSERVE,
                    "waiting_recommendation_update")
            self.pending_result = (proposed, adapted, current_frame,
                                   fresh_state, fresh_revision, key,
                                   self.clock())
            return FlowStepResult(FlowStepStatus.OBSERVE, "waiting_result")
        except Exception as exc:
            if (state is not None and getattr(exc,'input_sent',None) is False and '未命中目标实体' in str(exc)
                    and getattr(self.capture,'uses_planned_choices',False) is True):
                identity=(self._timeline_key, state.game_num_turns_in_play, str(exc))
                if getattr(self,'_miss_identity',None)!=identity:
                    self._miss_identity=identity
                    self._miss_since=self.clock()
                if self.clock()-self._miss_since<1.2:
                    self._retry_source_at=self.clock()+0.32
                    return FlowStepResult(FlowStepStatus.OBSERVE,'client_animation_pending')
            if type(exc).__name__=='BoxDataUnavailable' and str(exc) in ('component_transport_disconnected','component_transport_blocked'):
                return FlowStepResult(FlowStepStatus.OBSERVE,str(exc))
            if (type(exc).__name__ == 'BoxDataUnavailable'
                    and str(exc) in ('component_option_mismatch','waiting_component_packet',
                                     'component_mulligan_finished','component_match_mismatch',
                                     'component_choice_expired')):
                return FlowStepResult(FlowStepStatus.OBSERVE,'waiting_box_option')
            return FlowStepResult(
                FlowStepStatus.RETRY,
                f"{type(exc).__name__}:{exc}")

    def _advance_attack(self,state,revision):
        sequence=self.pending_attack
        if not sequence.same_turn(state):
            self.pending_attack=None
            return FlowStepResult(FlowStepStatus.OBSERVE,'opponent_turn')
        if (revision>sequence.revision and self._postcondition(sequence.adapted.postcondition,
                sequence.before,state,sequence.adapted.source_entity_id,sequence.adapted.target_entity_id)):
            self.consumed.mark_consumed(sequence.key)
            self._set_waiting(sequence.proposed,sequence.frame)
            self.pending_attack=None
            return FlowStepResult(FlowStepStatus.OBSERVE,'waiting_recommendation_update')
        if self.readiness is not None:
            ready,reason=self.readiness(state)
            if not ready:return FlowStepResult(FlowStepStatus.OBSERVE,reason)
        clicks=self.controller.executor.click
        window_reader=getattr(self.capture,'window_reader',None)
        geometry=(window_reader() if window_reader is not None
                  else clicks.read_window_geometry(clicks.get_HS_hwnd()))
        if geometry.handle!=sequence.frame.window_geometry.handle:
            self.pending_attack=None
            return FlowStepResult(FlowStepStatus.OBSERVE,'attack_client_changed')
        with self.action_context(geometry):
            if sequence.frame.pixels is None and sequence.phase!='target_pending':
                frame=self.capture.capture()
                if self._action_signature(frame)!=self._action_signature(sequence.frame):
                    if sequence.cancel_selection(clicks.ui_reader,clicks,geometry):self.pending_attack=None
                    return FlowStepResult(FlowStepStatus.OBSERVE,'waiting_box_option')
            elif (sequence.frame.pixels is None and sequence.phase=='target_pending'
                    and self.clock()-sequence.last_sent>=1.2):
                frame=self.capture.capture()
                previous=getattr(sequence.frame,'payload',{}).get('optionId')
                current=getattr(frame,'payload',{}).get('optionId')
                if (previous is not None and current is not None and previous!=current
                        and self._action_signature(frame)!=self._action_signature(sequence.frame)
                        and sequence.advanced_option_ready(clicks.ui_reader,geometry,current)):
                    # Client + fresh box agree that another option is actionable.
                    # Do not mark the uncertain old attack as successful/consumed.
                    self.pending_attack=None
                    return FlowStepResult(FlowStepStatus.OBSERVE,'waiting_box_option')
            reason=sequence.advance(clicks.ui_reader,clicks,geometry,self.clock())
        return FlowStepResult(FlowStepStatus.OBSERVE,reason)

    def _verify_result(self, proposed, adapted, before_frame, before_state,
                       before_revision):
        """Check the current Power.log once; later ticks finish pending input."""
        after_state, after_revision = self.state_supplier()
        if (after_revision > before_revision
                and self._postcondition(
                    adapted.postcondition, before_state, after_state,
                    adapted.source_entity_id, adapted.target_entity_id)):
            return ResultStatus.WAITING_RECOMMENDATION
        return ResultStatus.RETRY

    def _clear_waiting(self):
        self.waiting_instruction = None
        self.waiting_action_signature = None
        self.waiting_turn_number = None
        self.waiting_action_kind = None
        self.waiting_since = None

    def _set_waiting(self, proposed, frame):
        self._set_waiting_text(proposed.normalized_instruction, frame,
                               proposed.turn_number, proposed.action)

    def _set_waiting_text(self, text, frame, turn_number, action=None):
        self.waiting_instruction = text
        self.waiting_action_signature = self._action_signature(frame)
        self.waiting_turn_number = turn_number
        self.waiting_action_kind = action
        self.waiting_since = self.clock()

    @staticmethod
    def _action_signature(frame):
        pixels = frame.pixels
        if pixels is None:
            return frame.exact_hash
        height, width = pixels.shape[:2]
        top = min(height, round(width * .23))
        bottom = min(height, max(top + 1, round(width * .90)))
        # The game draws player names through the transparent left margin.
        # Exclude that margin and the footer from recommendation comparison.
        left = min(width - 1, round(width * .15))
        right = max(left + 1, round(width * .95))
        gray = cv2.cvtColor(pixels[top:bottom, left:right, :3], cv2.COLOR_BGR2GRAY)
        return hashlib.blake2b((gray >= 150).tobytes(),
                               digest_size=16).digest()

    @staticmethod
    def _postcondition(kind, before, after, source_entity_id=None,
                       target_entity_id=None):
        if kind == "turn_changed":
            return (after.game_num_turns_in_play != before.game_num_turns_in_play
                    or not after.is_my_turn)
        if kind == "hand_card_left":
            return source_entity_id not in {
                getattr(card, "entity_id", None)
                for card in after.my_hand_cards}
        if kind.startswith('deck_'):
            old=RecommendationFlow._entity_by_id(before.my_hand_cards,source_entity_id)
            new=RecommendationFlow._entity_by_id(after.my_hand_cards,source_entity_id)
            if old is None:return False
            if kind=='deck_trade':
                return new is None and before.my_last_mana!=after.my_last_mana
            if new is None:return False
            if kind=='deck_forge':return old.card_id!=new.card_id
            if kind=='deck_prepare':
                return (getattr(old,'current_cost',None)!=getattr(new,'current_cost',None)
                    and before.my_last_mana!=after.my_last_mana)
            return False
        if kind == "hero_power_changed":
            return (getattr(after.my_hero_power, "exhausted", 0)
                    != getattr(before.my_hero_power, "exhausted", 0)
                    or after.my_last_mana != before.my_last_mana)
        if kind == "choice_resolved":
            if (getattr(before, "discover_choice_count", None) in range(1,21)
                    and getattr(after, "discover_choice_count", None) is None):
                return True
            before_hand = tuple(
                getattr(card, "entity_id", None)
                for card in before.my_hand_cards)
            after_hand = tuple(
                getattr(card, "entity_id", None)
                for card in after.my_hand_cards)
            return before_hand != after_hand
        if kind == "location_changed":
            old = RecommendationFlow._entity_by_id(
                before.my_locations, source_entity_id)
            new = RecommendationFlow._entity_by_id(
                after.my_locations, source_entity_id)
            return new is None or (
                getattr(new, "action_cooldown", 0)
                != getattr(old, "action_cooldown", 0)
                or getattr(new, "damage", 0) != getattr(old, "damage", 0))
        if kind=='board_ability_changed':
            old=RecommendationFlow._entity_by_id(list(before.my_minions)+list(before.my_locations),source_entity_id)
            new=RecommendationFlow._entity_by_id(list(after.my_minions)+list(after.my_locations),source_entity_id)
            if old is None:return False
            if new is None:return True
            return (getattr(before,'ability_fingerprints',{}).get(source_entity_id)
                    !=getattr(after,'ability_fingerprints',{}).get(source_entity_id)
                    or before.my_last_mana!=after.my_last_mana
                    or getattr(before,'general_choice_id',None)!=getattr(after,'general_choice_id',None))
        if kind in ("combat_state_changed", "hero_combat_state_changed"):
            old_source = RecommendationFlow._combat_entity(before, source_entity_id, True)
            new_source = RecommendationFlow._combat_entity(after, source_entity_id, True)
            old_target = RecommendationFlow._combat_entity(before, target_entity_id, False)
            new_target = RecommendationFlow._combat_entity(after, target_entity_id, False)
            # A hero is absent from the minion list; that never means it died.
            if old_source is None or old_target is None:
                return False
            if new_source is None or new_target is None:
                return True
            return any(
                getattr(new, field, 0) != getattr(old, field, 0)
                for old, new, fields in (
                    (old_source, new_source, ("num_attacks_this_turn", "exhausted")),
                    (old_target, new_target, ("damage", "armor", "divine_shield")),
                ) for field in fields)
        return False

    @staticmethod
    def _combat_entity(state, entity_id, friendly):
        if entity_id is None:
            return None
        hero = getattr(state, "my_hero" if friendly else "oppo_hero", None)
        if getattr(hero, "entity_id", None) == entity_id:
            return hero
        return RecommendationFlow._entity_by_id(
            getattr(state, "my_minions" if friendly else "oppo_minions", ()), entity_id)

    @staticmethod
    def _entity_by_id(collection, entity_id):
        return next((entity for entity in collection
                     if getattr(entity, "entity_id", None) == entity_id), None)
