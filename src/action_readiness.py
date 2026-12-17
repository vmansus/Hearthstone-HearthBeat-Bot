"""Combine authoritative game stage with the currently interactive UI."""


def battle_readiness(state, ui_ready,client_ready=None):
    if state.is_end:
        return False,'match_finished'
    if not state.is_my_turn:
        return False,'opponent_turn'
    if state.game_num_turns_in_play <= 0:
        return False,'mulligan_not_finished'
    if state.game_state != 'RUNNING' or state.game_step != 'MAIN_ACTION':
        return False,'game_animation_or_transition'
    if state.discover_choice_count in range(1,21):
        # Power.log only exposes this after the active choice is assembled.
        return True,''
    if client_ready is not None and not client_ready():
        return False,'client_animation_pending'
    if not ui_ready():
        return False,'player_action_ui_not_ready'
    return True,''


class TurnReadinessGate:
    """Confirm the action UI once per turn; use live log state thereafter."""
    def __init__(self,ui_ready,client_ready=None):
        self.ui_ready=ui_ready
        self.client_ready=client_ready
        self.turn_key=None
        self.ui_seen=False
        self.ui_checks=0
        self.ui_cache_hits=0

    def __call__(self,state):
        if state.is_end or not state.is_my_turn:
            self.turn_key=None;self.ui_seen=False
        else:
            key=(getattr(state,'game_generation',None),state.game_num_turns_in_play)
            if key!=self.turn_key:
                self.turn_key=key;self.ui_seen=False
        def confirmed_ui():
            if self.ui_seen:
                self.ui_cache_hits+=1
                return True
            self.ui_checks+=1
            self.ui_seen=bool(self.ui_ready())
            return self.ui_seen
        result=battle_readiness(state,confirmed_ui,self.client_ready)
        if result[0]:self.ui_seen=True
        return result
