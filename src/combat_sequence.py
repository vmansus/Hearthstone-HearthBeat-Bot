"""Keep a selected attacker while its target and combat result settle."""
from dataclasses import dataclass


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
    blocked: bool = False
    last_error: str = ''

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
            return True
        except Exception as exc:
            self.last_error = str(exc)
            if getattr(exc, 'input_sent', None) is False:
                self.phase, self.source_attempts, self.target_attempts, self.last_sent = old
            # Unknown delivery is not permission to reselect/cancel the source.
            return False

    def _holding_source(self, ui):
        held=ui.get('held_card')
        return (isinstance(held,dict) and held.get('zone')=='PLAY'
                and identity(held.get('entity_id'))==identity(self.adapted.source_entity_id))

    def advance(self, reader, clicks, geometry, now):
        if self.blocked:return 'attack_input_unconfirmed'
        if now-self.began > 10:
            self.blocked = True
            print(f'[WARN] 攻击尚未获确认，停止重复点击：来源 {self.adapted.source_entity_id}，'
                  f'目标 {self.adapted.target_entity_id}，阶段 {self.phase}，'
                  f'来源点击 {self.source_attempts} 次，目标点击 {self.target_attempts} 次；{self.last_error}', flush=True)
            return 'attack_input_unconfirmed'
        if geometry.handle != self.frame.window_geometry.handle:return 'attack_client_changed'
        ui = reader.snapshot(0)
        if (ui.get('width'), ui.get('height')) != geometry.size:return 'client_animation_pending'
        if (ui.get('is_my_turn') is not True or ui.get('game_ready') is not True
                or ui.get('input_enabled') is not True or ui.get('game_busy')
                or (ui.get('held_card') and not self._holding_source(ui))
                or (ui.get('choice') or {}).get('shown')):
            return 'client_animation_pending'
        source_id = self.adapted.source_entity_id
        target_id = self.adapted.target_entity_id
        source = self._find(list(ui.get('board', []))+[ui.get('hero')], source_id)
        target = self._find(list(ui.get('enemy_board', []))+[ui.get('enemy_hero')], target_id)
        if source is None or target is None:return 'waiting_result'
        selected = identity(ui.get('selected_source'))
        if selected and selected != identity(source_id):return 'attack_selection_conflict'
        if self.phase == 'target_pending':
            # A cleared arrow or accepted selected_target means the attack may
            # already be on the server. Only Power.log confirms completion.
            if (not ui.get('target_mode') or selected != identity(source_id)
                    or identity(ui.get('selected_target')) == identity(target_id)):
                return 'waiting_result'
            if self.target_attempts >= 3 or now-self.last_sent < .75*2**(self.target_attempts-1):
                return 'waiting_result'
        elif not selected:
            if ui.get('target_mode') or self._holding_source(ui):return 'waiting_attack_selection'
            if self.source_attempts >= 3:return 'waiting_attack_selection'
            if self.source_attempts and now-self.last_sent < .75*2**(self.source_attempts-1):
                return 'waiting_attack_selection'
            if not self._press(clicks, source_id, 'source_pending', now):return 'input_guard_waiting'
            # Fast path: no added delay when the selection is already ready.
            ui = reader.snapshot(0)
            if ((ui.get('width'), ui.get('height')) != geometry.size
                    or ui.get('is_my_turn') is not True or ui.get('game_busy')
                    or ui.get('input_enabled') is not True
                    or (ui.get('held_card') and not self._holding_source(ui))
                    or (ui.get('choice') or {}).get('shown')):
                return 'client_animation_pending'
            selected = identity(ui.get('selected_source'))
            target = self._find(list(ui.get('enemy_board', []))+[ui.get('enemy_hero')], target_id)
        if (selected != identity(source_id) or not ui.get('target_mode')
                or target is None or target.get('target_legal') is not True):
            return 'waiting_attack_selection'
        if not self._press(clicks, target_id, 'target_pending', now):return 'input_guard_waiting'
        return 'waiting_result'

    def cancel_selection(self, reader, clicks, geometry):
        if self.phase == 'target_pending':return False
        ui = reader.snapshot(0)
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
                and not identity(ui.get('selected_source')) and not ui.get('held_card')
                and not (ui.get('choice') or {}).get('shown'))
