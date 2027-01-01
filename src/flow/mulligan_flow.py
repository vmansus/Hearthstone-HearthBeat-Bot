"""Execute all validated mulligan slots and confirm immediately."""

from dataclasses import dataclass
from enum import Enum
import time


class MulliganStatus(str, Enum):
    CONFIRMED = "confirmed"
    CONCEDE = "concede"
    PENDING = "pending"


@dataclass(frozen=True)
class MulliganResult:
    status: MulliganStatus
    selected_zero_based_slots: tuple[int, ...] = ()
    diagnostics: str = ""


class MulliganFlow:
    def __init__(self, executor, action_supplier, state_supplier,
                 action_context=None, stopped=lambda: False,
                 sleep=time.sleep):
        self.executor = executor
        self.action_supplier = action_supplier
        self.state_supplier = state_supplier
        self.stopped = stopped
        self.sleep = sleep
        if action_context is None:
            from contextlib import nullcontext
            action_context = nullcontext
        self.action_context = action_context
        self.pending = None
        # One flow per CREATE_GAME. Returning to the FSM must not replenish
        # input budgets or toggle the same starting cards back off.
        self.selection_attempts = {}
        self.confirm_attempts = 0
        self.awaiting_receipt = False
        self.last_confirm_at = None

    def receipt_in_transit(self):
        return self.last_confirm_at is not None and time.monotonic()-self.last_confirm_at < 3.0

    def _marks(self, state, count):
        read = getattr(self.executor, 'mulligan_status', None)
        info = read() if read else None
        if info is None:
            return None, None
        if info.get('input_block'):
            return None, info['input_block']
        flags = info.get('mulligan_marks')
        ids = [str(getattr(card,'entity_id',None)) for card in state.my_hand_cards[:count]]
        if (info.get('scene')!='GAMEPLAY' or info.get('mulligan_active') is not True
                or not isinstance(flags,dict) or len(set(ids))!=count or set(ids)!=set(flags)
                or any(type(flag) is not bool for flag in flags.values())):
            return None, 'mulligan_marks_unavailable'
        return {i for i,identity in enumerate(ids) if flags[identity]}, None

    def verify_pending(self, state):
        if self.pending is None:
            return None
        selected, removed_ids = self.pending
        hand_ids = {getattr(card,'entity_id',None) for card in state.my_hand_cards}
        if (removed_ids and len(hand_ids)>=3 and None not in hand_ids and removed_ids.isdisjoint(hand_ids)
                and (state.game_num_turns_in_play>0 or state.mulligan_state in ('WAITING','DEALING','DONE'))):
            self.pending = None
            return MulliganResult(MulliganStatus.CONFIRMED,selected)
        if not selected and getattr(state,'mulligan_state',None) in ('WAITING','DEALING','DONE'):
            self.pending = None
            return MulliganResult(MulliganStatus.CONFIRMED,selected)
        if state.game_num_turns_in_play > 0:
            self.pending = None
            return MulliganResult(MulliganStatus.CONCEDE,selected,
                                  'selected_cards_still_in_hand' if selected else 'confirmation_not_observed')
        if self.awaiting_receipt and state.mulligan_state=='INPUT':
            return MulliganResult(MulliganStatus.PENDING,selected,'confirmation_not_observed')
        return MulliganResult(MulliganStatus.PENDING,selected,
                              'waiting_replacement_entities')

    def run(self):
        input_started = False
        try:
            initial = self.state_supplier()
            if self.pending is not None:
                return self.verify_pending(initial)
            if getattr(initial,'mulligan_state','INPUT') != 'INPUT':
                return MulliganResult(MulliganStatus.PENDING,
                                      diagnostics='mulligan_already_submitted')
            if self.confirm_attempts>=4:
                return MulliganResult(MulliganStatus.PENDING,diagnostics='confirmation_not_observed')
            if (hasattr(self.executor,'mulligan_ui_ready')
                    and not self.executor.mulligan_ui_ready()):
                return MulliganResult(MulliganStatus.PENDING,
                                      diagnostics='mulligan_ui_not_ready')
            action = self.action_supplier()
            current_action = self.action_supplier()
            fresh = self.state_supplier()
            if self.stopped():
                return MulliganResult(MulliganStatus.CONCEDE,
                                      diagnostics="stopped")
            if self._identity(initial) != self._identity(fresh):
                return MulliganResult(MulliganStatus.CONCEDE,
                                      diagnostics="hand_changed")
            if (getattr(initial, "log_revision", None)
                    != getattr(fresh, "log_revision", None)):
                return MulliganResult(MulliganStatus.CONCEDE,
                                      diagnostics="revision_changed")
            if (getattr(fresh, "is_end", False)
                    or getattr(fresh, "mulligan_state", "INPUT")!="INPUT"
                    or getattr(fresh, "game_num_turns_in_play", 0) != 0):
                return MulliganResult(MulliganStatus.CONCEDE,
                                      diagnostics="mulligan_stage_changed")
            if (current_action.normalized_instruction
                    != action.normalized_instruction
                    or current_action.mulligan_slots != action.mulligan_slots):
                return MulliganResult(MulliganStatus.CONCEDE,
                                      diagnostics="recommendation_changed")
            count = len(fresh.my_hand_cards)
            selected = tuple(sorted({slot - 1 for slot in action.mulligan_slots}))
            clickable_count = {3: 3, 5: 4}.get(count, 0)
            if count not in (3, 5) or any(
                    index < 0 or index >= clickable_count
                    for index in selected):
                return MulliganResult(MulliganStatus.CONCEDE,
                                      diagnostics="mulligan_slot_invalid")
            selected_entity_ids = {getattr(fresh.my_hand_cards[index],
                                           'entity_id',None) for index in selected}
            if None in selected_entity_ids:
                return MulliganResult(MulliganStatus.PENDING,diagnostics='mulligan_marks_unavailable')
            marked,reason = self._marks(fresh,clickable_count)
            if reason:
                return MulliganResult(MulliganStatus.PENDING,diagnostics=reason)
            wanted=set(selected)
            if marked is not None and marked-wanted:
                return MulliganResult(MulliganStatus.PENDING,diagnostics='mulligan_marks_unconfirmed')
            with self.action_context():
                for index in selected:
                    if marked is not None and index in marked:
                        continue
                    if self.stopped():
                        return MulliganResult(MulliganStatus.CONCEDE,diagnostics='stopped')
                    attempts=self.selection_attempts.get(index,0)
                    if attempts >= (1 if marked is None else 3):
                        return MulliganResult(MulliganStatus.PENDING,diagnostics='mulligan_marks_unconfirmed')
                    self.selection_attempts[index]=attempts+1
                    input_started = True
                    self.executor.replace_starting_card(index, count)
                    if marked is not None:
                        for _ in range(4):
                            self.sleep(.05)
                            marked,reason=self._marks(fresh,clickable_count)
                            if reason:
                                return MulliganResult(MulliganStatus.PENDING,diagnostics=reason)
                            if index in marked:
                                break
                        if index not in marked or marked-wanted:
                            return MulliganResult(MulliganStatus.PENDING,diagnostics='mulligan_marks_unconfirmed')
                while self.confirm_attempts<4:
                    if self.stopped():
                        return MulliganResult(MulliganStatus.CONCEDE,
                                              diagnostics="stopped")
                    if marked is not None:
                        current,reason=self._marks(fresh,clickable_count)
                        if reason or current!=wanted:
                            return MulliganResult(MulliganStatus.PENDING,diagnostics=reason or 'mulligan_marks_unconfirmed')
                    if self.confirm_attempts and hasattr(self.executor,'mulligan_ui_ready') and not self.executor.mulligan_ui_ready():
                        self.pending=selected,selected_entity_ids
                        self.awaiting_receipt=True
                        return MulliganResult(MulliganStatus.PENDING,diagnostics='mulligan_ui_not_ready')
                    self.confirm_attempts+=1
                    input_started=True
                    self.executor.commit_choose_card()
                    self.last_confirm_at=time.monotonic()
                    for _ in range(4):
                        self.sleep(0.15)
                        observed = self.state_supplier()
                        if (observed.game_num_turns_in_play > 0
                                or observed.mulligan_state in
                                ("WAITING", "DEALING", "DONE")):
                            self.pending = selected, selected_entity_ids
                            return self.verify_pending(observed)
                        if getattr(observed, "is_end", False):
                            return MulliganResult(MulliganStatus.CONCEDE,
                                                  diagnostics="match_ended")
            self.awaiting_receipt=True
            self.pending=selected,selected_entity_ids
            return MulliganResult(MulliganStatus.PENDING,selected,"confirmation_not_observed")
        except Exception as exc:
            if input_started:
                try:
                    self.executor.cancel_click()
                except Exception:
                    pass
            elif type(exc).__name__ in ('BoxDataUnavailable','CaptureEnvironmentError'):
                return MulliganResult(MulliganStatus.PENDING,
                                      diagnostics='waiting_mulligan_recommendation')
            return MulliganResult(
                MulliganStatus.CONCEDE,
                diagnostics=f"{type(exc).__name__}:{exc}")

    @staticmethod
    def _identity(state):
        return tuple((card.card_id, getattr(card, "entity_id", None))
                     for card in state.my_hand_cards)
