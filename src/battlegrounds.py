"""Single-player Battlegrounds protocol, identity checks and receipt tracking.

Only the first reference action is selected. Other entries are alternatives,
not a script to execute in sequence. No OCR or constructed-mode fallback.
"""
from dataclasses import dataclass
import base64
import json
import re
import ast
from copy import deepcopy

CALLBACKS = {'onUpdateBattleActionRecommend': 'battlegrounds_actions',
             'onUpdateBattleStations': 'battlegrounds_stations'}
SUPPORTED = frozenset(('buy', 'buy_special', 'sell', 'play', 'activate', 'special',
                       'hero_skill', 'choice', 'refresh', 'upgrade', 'freeze',
                       'unfreeze', 'end_turn', 'buddy_meter', 'dark_gift'))
ZONES = {'baconshop': 'shop', 'play': 'board', 'hand': 'hand'}


class BattlegroundsUnavailable(RuntimeError):
    pass


def decode_callback(text):
    """Decode a literal callback argument, without evaluating JavaScript."""
    if not isinstance(text, str) or len(text) > 262144:
        raise BattlegroundsUnavailable('invalid_callback_size')
    match = re.search(r'(?:window\.)?(onUpdateBattleActionRecommend|onUpdateBattleStations)\s*\(\s*', text)
    if not match:
        raise BattlegroundsUnavailable('unknown_callback')
    argument = text[match.end():]
    # Actual Box callbacks use TextDecoder around atob for UTF-8 card names.
    wrapped = re.match(r'''new\s+TextDecoder\(['"]utf-8['"]\)\.decode\(Uint8Array\.from\(atob\(['"]([A-Za-z0-9+/=]+)['"]\),\s*([A-Za-z_$][\w$]*)\s*=>\s*\2\.charCodeAt\(0\)\)\)''', argument)
    encoded = wrapped or re.match(r'atob\([\'"]([A-Za-z0-9+/=]+)[\'"]\)', argument)
    if encoded:
        value = json.loads(base64.b64decode(encoded[1], validate=True).decode('utf8'))
        tail = argument[encoded.end():]
    elif argument.startswith("'"):
        literal = re.match(r"'(?:\\.|[^'\\])*'", argument)
        if not literal:raise BattlegroundsUnavailable('invalid_callback_string')
        value = ast.literal_eval(literal[0])
        tail = argument[literal.end():]
    else:
        value, end = json.JSONDecoder().raw_decode(argument)
        tail = argument[end:]
    if not tail.lstrip().startswith(')'):
        raise BattlegroundsUnavailable('callback_expression_rejected')
    if isinstance(value, str):
        value = json.loads(value)
    if not isinstance(value, dict):
        raise BattlegroundsUnavailable('invalid_callback_payload')
    return CALLBACKS[match[1]], value


def recommended_action(payload):
    if payload.get('error'):
        raise BattlegroundsUnavailable('box_recommendation_unavailable:'+str(payload['error']))
    data = payload.get('data')
    if not isinstance(data, list) or not data or not isinstance(data[0], dict):
        raise BattlegroundsUnavailable('recommendation_missing')
    hero_selection=(payload.get('optionId') == -1 and payload.get('turnNum') == -1
                    and type(payload.get('choiceId')) is int and payload['choiceId'] > 0)
    if hero_selection:
        choices=[a for a in data if isinstance(a,dict) and a.get('actionName')=='choice']
        if len(choices)!=1:raise BattlegroundsUnavailable('hero_choice_recommendation_missing_no_reroll')
        action=choices[0]
    else:action = data[0]
    name = action.get('actionName')
    if name not in SUPPORTED:
        # pass is a Duo action; replace may spend hero reroll tokens.
        raise BattlegroundsUnavailable('unsupported_single_action:' + str(name))
    return action


def resolve_card(reference, cards):
    if not isinstance(reference, dict) or not reference.get('cardId'):
        raise BattlegroundsUnavailable('card_identity_missing')
    position = reference.get('position')
    if type(position) is not int or position < 1:
        raise BattlegroundsUnavailable('card_position_missing')
    matches = [c for c in cards if c.get('card_id') == reference['cardId']
               and c.get('position') == position and c.get('active') is True]
    if len(matches) != 1:
        raise BattlegroundsUnavailable('card_identity_or_position_changed')
    return matches[0]


def can_act(ui):
    bg = ui.get('battlegrounds') or {}
    return (bg.get('single') is True and bg.get('phase') in ('hero_select', 'recruit')
            and bg.get('response_ready') is True
            and ui.get('game_busy') is False and ui.get('input_enabled') is True)


def station_adjustments(payload, board):
    """Translate the separate final-board ordering into verified single moves."""
    desired = (payload.get('rearrange') or {}).get('data')
    if not desired:return []
    if not isinstance(desired,list) or len(desired)!=len(board):
        raise BattlegroundsUnavailable('station_board_count_mismatch')
    current=sorted(board,key=lambda c:c.get('position',0));remaining=list(current);order=[]
    for reference in desired:
        candidates=[c for c in remaining if c.get('card_id')==reference.get('cardId')]
        if 'atk' in reference:candidates=[c for c in candidates if c.get('attack')==reference['atk']]
        if 'health' in reference:candidates=[c for c in candidates if c.get('health',0)-(c.get('damage') or 0)==reference['health']]
        if len(candidates)!=1:raise BattlegroundsUnavailable('station_card_ambiguous')
        order.append(candidates[0]);remaining.remove(candidates[0])
    moves=[]
    for index,card in enumerate(order):
        old=current.index(card)
        if old==index:continue
        moves.append(dict(who=dict(cardId=card['card_id'],position=old+1),moveTo=index+1))
        current.pop(old);current.insert(index,card)
    return moves


def validate_packet(packet, *, game_pid, match_id, now, entered_at, session_id=None, option_id=None, choice_id=None):
    if packet.get('channel') != 'battlegrounds_actions' or packet.get('game_pid') != game_pid:
        raise BattlegroundsUnavailable('packet_client_or_channel_mismatch')
    if not match_id or packet.get('match_id') != match_id:
        raise BattlegroundsUnavailable('packet_match_mismatch')
    # DisplayedMatchReader adds a reader-local UUID after the log directory.
    # Collector and Worker are different readers; compare the actual log session.
    observed_session=packet.get('session_id')
    if session_id is not None and (not isinstance(observed_session,str)
            or observed_session.partition(':')[0] != session_id.partition(':')[0]):
        raise BattlegroundsUnavailable('packet_session_mismatch')
    stamp = packet.get('received_at')
    payload=packet.get('payload') or {}
    if option_id is not None and type(payload.get('optionId')) is int and payload['optionId']>=0 and payload['optionId']!=option_id:
        raise BattlegroundsUnavailable('box_option_packet_not_current')
    if choice_id is not None and type(payload.get('choiceId')) is int and payload['choiceId']>0 and payload['choiceId']!=choice_id:
        raise BattlegroundsUnavailable('box_choice_not_current')
    hero_selection=payload.get('optionId') == -1 and payload.get('turnNum') == -1 and type(payload.get('choiceId')) is int and payload['choiceId'] > 0
    matched_option=type(option_id) is int and type(payload.get('optionId')) is int and payload['optionId']>=0 and payload['optionId']==option_id
    matched_choice=type(choice_id) is int and choice_id>0 and payload.get('choiceId')==choice_id
    if not isinstance(stamp, (int, float)) or not 0<stamp<=now:
        raise BattlegroundsUnavailable('packet_stale')
    if not (matched_option or matched_choice) and (stamp<entered_at or now-stamp>(120 if hero_selection else 15)):
        raise BattlegroundsUnavailable('packet_stale')
    return recommended_action(packet.get('payload') or {})


@dataclass
class PendingAction:
    sequence: int
    name: str
    before: dict
    source: str | None = None

    def __post_init__(self):
        self.before = deepcopy(self.before)

    def receipt(self, ui):
        bg, old = ui.get('battlegrounds') or {}, self.before.get('battlegrounds') or {}
        if bg.get('instance') != old.get('instance'):
            return None  # A new game is not evidence that this action succeeded.
        if self.name in ('end_turn', 'freeze', 'unfreeze'):
            return 'recruit_completed' if bg.get('phase') == 'combat' else None
        if self.name == 'upgrade':
            return 'tavern_upgraded' if isinstance(bg.get('tier'), int) and isinstance(old.get('tier'), int) and bg['tier'] > old['tier'] and ui.get('option_id') != self.before.get('option_id') else None
        if self.name == 'refresh':
            before = {c['entity_id'] for c in old.get('shop', [])}
            after = {c['entity_id'] for c in bg.get('shop', [])}
            return 'shop_replaced' if before and after and before != after and ui.get('option_id') != self.before.get('option_id') else None
        if self.name in ('buy', 'buy_special'):
            return 'shop_card_entered_hand' if self.source and any(c['entity_id'] == self.source for c in ui.get('hand', [])) and ui.get('option_id') != self.before.get('option_id') else None
        if self.name == 'sell':
            gone = self.source and not any(c['entity_id'] == self.source for c in ui.get('board', []))
            return 'minion_sold' if gone and ui.get('option_id') != self.before.get('option_id') else None
        if self.name == 'hero_select':
            if self.source and bg.get('confirmed_hero_id') == self.source:return 'hero_confirmation_acknowledged'
            chosen=next((c for c in old.get('heroes',[]) if c.get('entity_id')==self.source),None)
            return 'hero_selection_completed' if chosen and bg.get('phase') == 'recruit' and (ui.get('hero') or {}).get('card_id')==chosen.get('card_id') else None
        if self.name == 'choice':
            old_choice, choice = self.before.get('choice') or {}, ui.get('choice') or {}
            return 'choice_acknowledged' if old_choice.get('id') in ui.get('answered_choice_ids', []) and old_choice.get('id') != choice.get('id') else None
        if self.name in ('play', 'special', 'activate', 'hero_skill'):
            choice, before_choice = ui.get('choice') or {}, self.before.get('choice') or {}
            if (self.source and choice.get('shown') is True and choice.get('suboption') is not True
                    and choice.get('id') and choice.get('id') != before_choice.get('id')
                    and str(choice.get('source')) == self.source):
                return 'source_choice_opened'
        if self.name in ('buddy_meter', 'dark_gift'):
            choice, before_choice = ui.get('choice') or {}, self.before.get('choice') or {}
            if choice.get('shown') is True and choice.get('id') != before_choice.get('id'):
                return 'new_choice_opened'
            old_hand = {c['entity_id'] for c in self.before.get('hand', [])}
            if (self.name == 'buddy_meter' and ui.get('option_id') != self.before.get('option_id')
                    and any(c['entity_id'] not in old_hand for c in ui.get('hand', []))):
                return 'buddy_added_to_hand'
        # Complex targeted play requires a separate interaction state machine;
        # option advancement alone does not establish that the intended target was hit.
        return None
