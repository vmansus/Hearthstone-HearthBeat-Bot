"""Keep a selected attacker while its target and combat result settle."""
from dataclasses import dataclass,field
import json
import time


def identity(value):
    return '' if value in (None, '', 0, '0') else str(value)


@dataclass
class CombatSequence:
    proposed: object
    adapted: object
    frame: object
    before: object
    revision: int
    key: object
    began: float
    phase: str = 'source'
    source_attempts: int = 0
    target_attempts: int = 0
    last_sent: float = 0.
    retry_limited: bool = False
    last_error: str = ''
    wait_warned: bool = False
    wait_reason: str = ''
    observation: dict = field(default_factory=dict)

    def same_turn(self, state):
        return (state.is_my_turn and not getattr(state, 'is_end', False)
                and state.game_num_turns_in_play == self.before.game_num_turns_in_play
                and getattr(state, 'game_generation', None) == getattr(self.before, 'game_generation', None)
                and getattr(state, 'timeline_generation', 0) == getattr(self.before, 'timeline_generation', 0))

    @staticmethod
    def _find(cards, wanted):
        matches = [c for c in cards if isinstance(c, dict) and identity(c.get('entity_id')) == identity(wanted)]
        return matches[0] if len(matches) == 1 else None

    def _press(self, clicks, entity_id, phase, now):
        old = (self.phase, self.source_attempts, self.target_attempts, self.last_sent)
        self.phase = phase
        self.last_sent = now
        if phase == 'source_pending':self.source_attempts += 1
        else:self.target_attempts += 1
        try:
            clicks.click_live_entity(entity_id)
            self.retry_limited=False;self.wait_warned=False;self.last_error=''
            return True
        except Exception as exc:
            self.last_error = str(exc)
            if getattr(exc, 'input_sent', None) is False:
                self.phase, self.source_attempts, self.target_attempts, self.last_sent = old
            else:
                self.wait_warned=False;self.retry_limited=False
            # Unknown delivery is not permission to reselect/cancel the source.
            return False

    def _observe(self,ui):
        keys=('width','height','game_ready','is_my_turn','input_enabled','game_busy',
              'target_mode','pending_choice_target','selected_source','selected_target','option_id','response_mode')
        self.observation={key:ui.get(key) for key in keys}
        held=ui.get('held_card') or {}
        self.observation.update(held_entity=held.get('entity_id'),held_zone=held.get('zone'),
                                choice_shown=(ui.get('choice') or {}).get('shown'))

    def _wait(self,reason,now):
        self.wait_reason=reason
        anchor=self.last_sent if self.source_attempts or self.target_attempts else self.began
        if now-anchor>10 and not self.wait_warned:
            self.wait_warned=True
            print(f'[WARN] {time.strftime("%H:%M:%S")} 攻击暂未推进，继续自动观察：'
                  f'来源 {self.adapted.source_entity_id}，目标 {self.adapted.target_entity_id}，'
                  f'阶段 {self.phase}，来源点击 {self.source_attempts} 次，目标点击 {self.target_attempts} 次，'
                  f'原因 {reason}；{self.last_error}；界面 '+json.dumps(self.observation,ensure_ascii=False),flush=True)
        return reason

    def _holding_source(self, ui):
        held=ui.get('held_card')
        return (isinstance(held,dict) and held.get('zone')=='PLAY'
                and identity(held.get('entity_id'))==identity(self.adapted.source_entity_id))

    def advance(self, reader, clicks, geometry, now):
        if geometry.handle != self.frame.window_geometry.handle:return 'attack_client_changed'
        ui = reader.snapshot(0)
        self._observe(ui)
        self.observation['client_size']=list(geometry.size)
        if (ui.get('width'), ui.get('height')) != geometry.size:return self._wait('client_animation_pending',now)
        if (ui.get('is_my_turn') is not True or ui.get('game_ready') is not True
                or ui.get('input_enabled') is not True or ui.get('game_busy')
                or (ui.get('held_card') and not self._holding_source(ui))
                or (ui.get('choice') or {}).get('shown')):
            return self._wait('client_animation_pending',now)
        source_id = self.adapted.source_entity_id
        target_id = self.adapted.target_entity_id
        source = self._find(list(ui.get('board', []))+[ui.get('hero')], source_id)
        target = self._find(list(ui.get('enemy_board', []))+[ui.get('enemy_hero')], target_id)
        self.observation.update(source_present=source is not None,target_present=target is not None,
            source_active=(source or {}).get('active'),target_active=(target or {}).get('active'),
            target_legal=(target or {}).get('target_legal'))
        if source is None or target is None:return self._wait('waiting_result',now)
        # A retained network-option ID alone is not an active selection.
        # Only a targeting/held-card interaction may prevent selecting a source.
        selected = (identity(ui.get('selected_source')) if
                    ui.get('target_mode') or ui.get('held_card') or ui.get('pending_choice_target') else '')
        if selected and selected != identity(source_id):return self._wait('attack_selection_conflict',now)
        if self.phase == 'target_pending':
            # A cleared arrow or accepted selected_target means the attack may
            # already be on the server. Only Power.log confirms completion.
            if (not ui.get('target_mode') or selected != identity(source_id)
                    or identity(ui.get('selected_target')) == identity(target_id)):
                return self._wait('waiting_result',now)
            if self.target_attempts >= 3:
                self.retry_limited=True
                return self._wait('attack_input_unconfirmed',now)
            if now-self.last_sent < .75*2**(self.target_attempts-1):return self._wait('waiting_result',now)
        elif not selected:
            if ui.get('target_mode') or self._holding_source(ui):return self._wait('waiting_attack_selection',now)
            if self.source_attempts >= 3:
                self.retry_limited=True
                return self._wait('attack_input_unconfirmed',now)
            if self.source_attempts and now-self.last_sent < .75*2**(self.source_attempts-1):
                return self._wait('waiting_attack_selection',now)
            if not self._press(clicks, source_id, 'source_pending', now):return self._wait('input_guard_waiting',now)
            # Fast path: no added delay when the selection is already ready.
            ui = reader.snapshot(0)
            self._observe(ui)
            if ((ui.get('width'), ui.get('height')) != geometry.size
                    or ui.get('is_my_turn') is not True or ui.get('game_busy')
                    or ui.get('input_enabled') is not True
                    or (ui.get('held_card') and not self._holding_source(ui))
                    or (ui.get('choice') or {}).get('shown')):
                return self._wait('client_animation_pending',now)
            selected = identity(ui.get('selected_source'))
            target = self._find(list(ui.get('enemy_board', []))+[ui.get('enemy_hero')], target_id)
        if (selected != identity(source_id) or not ui.get('target_mode')
                or target is None or target.get('target_legal') is not True):
            return self._wait('waiting_attack_selection',now)
        if not self._press(clicks, target_id, 'target_pending', now):return self._wait('input_guard_waiting',now)
        return 'waiting_result'

    def cancel_selection(self, reader, clicks, geometry):
        if self.phase == 'target_pending':return False
        ui = reader.snapshot(0)
        if (not ui.get('target_mode') and not self._holding_source(ui)) or (ui.get('choice') or {}).get('shown'):return True
        if identity(ui.get('selected_source')) != identity(self.adapted.source_entity_id):return True
        if (geometry.handle == self.frame.window_geometry.handle
                and (ui.get('width'), ui.get('height')) == geometry.size
                and ui.get('is_my_turn') is True and ui.get('game_ready') is True
                and not ui.get('game_busy') and ui.get('input_enabled') is True
                and identity(ui.get('selected_source')) == identity(self.adapted.source_entity_id)):
            clicks.cancel_click()
            return True
        return False

    def advanced_option_ready(self, reader, geometry, option_id):
        """A new server option may retire a rejected/cancelled attack, not prove it."""
        ui=reader.snapshot(0)
        return (ui.get('option_id')==option_id
                and geometry.handle==self.frame.window_geometry.handle
                and (ui.get('width'),ui.get('height'))==geometry.size
                and ui.get('is_my_turn') is True and ui.get('game_ready') is True
                and ui.get('input_enabled') is True and not ui.get('game_busy')
                and not ui.get('target_mode') and not ui.get('pending_choice_target')
                and not ui.get('held_card')
                and not (ui.get('choice') or {}).get('shown'))
