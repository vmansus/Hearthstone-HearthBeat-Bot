"""Read the same structured action payload consumed by the box's ladder UI."""
from dataclasses import dataclass
from copy import deepcopy
import base64
import hashlib
import json
from pathlib import Path
import re
import time

from src.recommendation_models import OcrEvidence, OcrLine


class BoxDataUnavailable(RuntimeError):
    pass


def decode_callback(script):
    if 'onUpdateLadderActionRecommend' not in script:
        raise ValueError('not_ladder_callback')
    match = re.search(r"atob\(['\"]([A-Za-z0-9+/=]+)['\"]\)", script)
    if match is None:
        raise ValueError('unsupported_callback_encoding')
    value = json.loads(base64.b64decode(match[1], validate=True).decode('utf8'))
    if not isinstance(value, dict) or not isinstance(value.get('data'), list):
        raise ValueError('invalid_ladder_payload')
    return value


def _slot(card):
    value = card.get('ZONE_POSITION', card.get('position'))
    if not isinstance(value, int) or not 1 <= value <= 20:
        raise BoxDataUnavailable('invalid_card_position')
    return value


def action_text(payload):
    if payload.get('status') != 2 or not payload.get('data'):
        raise BoxDataUnavailable('box_recommendation_unavailable')
    action = payload['data'][0]  # UI's reference A, in the same array order.
    kind, card = action.get('actionName'), action.get('card')
    if (any(isinstance(action.get(k),list) for k in ('target','targets','opp-target','oppTarget','subOption'))
            and kind not in ('assemble','choose','discard','replace','choice')):
        # This is a structured sequence, not a text-parser approximation.
        return '组件连续动作:'+str(kind)
    if kind == 'replace':
        if not card:
            return '保留全部卡牌'
        if not isinstance(card, list):
            raise BoxDataUnavailable('invalid_mulligan_cards')
        return '\n'.join(f'替换{_slot(item)}号位卡牌' for item in card)
    if kind == 'end_turn':
        return '结束回合'
    if kind in ('trade','forge','prepare'):
        # The box repeats the source card in target for these operations.
        # It is not a character target and must not become a normal cast.
        if action.get('subOption'):
            raise BoxDataUnavailable('unexpected_deck_action_suboption')
        return f"{dict(trade='交易',forge='锻造',prepare='预备')[kind]}{_slot(card)}号位卡牌"
    play_types = {'play_minion':'随从', 'play_special':'法术',
                  'play_weapon':'武器', 'play_location':'地标', 'play_hero':'英雄'}
    if kind in play_types:
        lines = [f'打出{_slot(card)}号位{play_types[kind]}']
    elif kind == 'minion_attack':
        lines = [f'操作{_slot(card)}号位随从攻击']
    elif kind == 'hero_attack':
        lines = ['操作我方英雄攻击']
    elif kind == 'hero_skill':
        lines = ['使用英雄技能']
    elif kind == 'location_power':
        lines = [f'操作{_slot(card)}号位地标']
    elif kind in ('titan_power','launch_starship','common_action'):
        verb={'titan_power':'操作','launch_starship':'发射','common_action':'操作'}[kind]
        noun={'titan_power':'泰坦','launch_starship':'星舰','common_action':'卡牌'}[kind]
        position=card.get('ZONE_POSITION',card.get('position')) if isinstance(card,dict) else None
        if isinstance(position,int) and 1<=position<=20:
            lines=[f'{verb}{position}号位{noun}']
        elif isinstance(card,dict) and re.fullmatch(r'[A-Za-z0-9_]+',card.get('cardId','')):
            # A launchpad or hero/power need not occupy a numbered board slot.
            # The structured engine resolves the exact entity against live UI.
            lines=[f'{verb}卡牌ID:'+card['cardId']]
        else:
            raise BoxDataUnavailable('ability_source_identity_missing')
    elif kind in ('choose','discard','assemble'):
        selected=action.get('target') if kind=='assemble' else card
        if isinstance(selected,list):
            if len(selected)!=1:
                return '组件多选:'+json.dumps(selected,ensure_ascii=False,sort_keys=True)
            selected=selected[0]
        card_id=selected.get('cardId') if isinstance(selected,dict) else None
        if not card_id or not re.fullmatch(r'[A-Za-z0-9_]+',card_id):
            raise BoxDataUnavailable('selection_identity_missing')
        return '选择卡牌ID:'+card_id
    elif kind == 'choice':
        target = action.get('target')
        target=target or action.get('opp-target') or action.get('oppTarget')
        if not target:raise BoxDataUnavailable('choice_target_missing')
        side='我方' if action.get('target') else '对方'
        return f'选择{side}{_slot(target)}号位卡牌'
    else:
        raise BoxDataUnavailable(f'unsupported_box_action:{kind}')
    enemy = action.get('opp-target') or action.get('oppTarget')
    enemy_hero = action.get('opp-target-hero') or action.get('oppTargetHero')
    friendly = action.get('target')
    if enemy_hero:
        lines.append('目标是对方英雄')
    elif enemy:
        lines.append(f'目标是对方{_slot(enemy)}号位')
    elif friendly:
        suffix='手牌' if friendly.get('zone')=='HAND' else ''
        lines.append(f'目标是我方{_slot(friendly)}号位{suffix}')
    friendly_hero=action.get('target-hero') or action.get('targetHero')
    target_kinds=('hero_skill','play_special','play_minion','location_power','titan_power','launch_starship','common_action')
    if friendly_hero and kind in target_kinds:lines.append('目标是我方英雄')
    if friendly_hero and kind not in target_kinds:
        raise BoxDataUnavailable('unsupported_target_or_suboption')
    sub=action.get('subOption')
    if sub:
        if not isinstance(sub,dict) or not re.fullmatch(r'[A-Za-z0-9_]+',sub.get('cardId','')):
            raise BoxDataUnavailable('suboption_identity_missing')
        lines.append('子选项卡牌ID:'+sub['cardId'])
    if kind in ('play_minion','play_location') and action.get('position'):
        side='对方' if action.get('using_disguised')==1 else '我方'
        lines.append(f"放置于{side}{action['position']}号位")
    return '\n'.join(lines)


@dataclass(frozen=True)
class ComponentFrame:
    frame_id: str
    captured_at: float
    window_geometry: object
    exact_hash: str
    perceptual_hash: str
    instruction: str
    payload: dict
    pixels: object = None


class BoxComponentCapture:
    def __init__(self, packet_path, game_pid, log_root, window_reader, max_age=12):
        from src.game_state.displayed_match import DisplayedMatchReader
        self.path = Path(packet_path)
        self.game_pid = game_pid
        self.matches = DisplayedMatchReader(Path(log_root))
        self.window_reader = window_reader
        self.max_age = max_age
        self.observed_active_match = None
        self.gameplay_recommendation_match = None
        self._missing_key = None
        self._missing_since = 0
        self._recovery_write_at = 0
        self._recovery_requested = False

    def missing_gameplay_recommendations_at_end(self):
        match = self.matches.snapshot()
        key = (getattr(match, 'session_id', None), match.match_id)
        return (match.phase == 'finished' and match.match_id is not None
                and self.observed_active_match == key
                and self.gameplay_recommendation_match != key)

    def missing_gameplay_concession_due(self):
        """Only abandon a current, playable turn with no battle recommendation yet."""
        match = self.matches.snapshot()
        key = (getattr(match, 'session_id', None), match.match_id)
        return (match.phase == 'player_turn' and match.match_id is not None
                and self.observed_active_match == key
                and self.gameplay_recommendation_match != key
                and self._missing_key == (*key, getattr(match, 'turn', None))
                and time.monotonic() - self._missing_since >= 15)

    def capture(self):
        try:
            frame = self._capture()
        except BoxDataUnavailable as exc:
            missing = str(exc) in ('waiting_component_packet', 'component_client_mismatch',
                'component_match_mismatch', 'component_option_mismatch', 'component_choice_expired',
                'component_mulligan_finished', 'component_transport_disconnected', 'box_recommendation_unavailable')
            if missing:self._request_feed_recovery(str(exc))
            else:self._clear_feed_recovery()
            raise
        self._clear_feed_recovery()
        return frame

    def _clear_feed_recovery(self):
        self._missing_key = None
        if self._recovery_requested:
            from src.component_packet_store import PacketPublisher
            PacketPublisher(self.path.with_suffix('.recovery.json')).publish(dict(
                state='cancelled', game_pid=self.game_pid, updated_at=time.time()))
            self._recovery_requested = False

    def _request_feed_recovery(self, reason):
        from src.component_packet_store import PacketPublisher
        match = self.matches.snapshot()
        if match.phase not in ('mulligan', 'player_turn'):
            self._clear_feed_recovery()
            return
        key = (getattr(match, 'session_id', None), match.match_id, getattr(match, 'turn', None))
        now = time.monotonic()
        if key != self._missing_key:
            self._clear_feed_recovery()
            self._missing_key, self._missing_since = key, now
        if now-self._missing_since < 15 or now-self._recovery_write_at < 1:return
        self._recovery_write_at = now
        from src.component_packet_store import read_packet
        try:
            recovery=read_packet(self.path.with_suffix('.health.json')).get('recovery',{})
            state=recovery.get('state')
            if state and state!=getattr(self,'_last_recovery_notice',None):
                notices={'restarting':'推荐持续缺失，正在后台重启对应的炉石盒子。',
                    'waiting_for_recommendation':'炉石盒子已重新连接，等待本局有效推荐。',
                    'failed':'炉石盒子自动恢复失败：'+str(recovery.get('error')),
                    'exhausted':'炉石盒子自动恢复已达到频率限制；本局持续无推荐时将投降并续局。'}
                if state in notices:print(notices[state],flush=True)
                self._last_recovery_notice=state
        except (OSError,ValueError):pass
        PacketPublisher(self.path.with_suffix('.recovery.json')).publish(dict(
            state='requested', game_pid=self.game_pid, session_id=key[0], match_id=key[1],
            turn=key[2], option_id=getattr(match,'option_id',None), reason=reason, updated_at=time.time()))
        self._recovery_requested = True

    def _capture(self):
        from src.component_packet_store import read_packet
        match = self.matches.snapshot()
        if match.phase in ('mulligan', 'player_turn', 'opponent_turn') and match.match_id is not None:
            self.observed_active_match = (getattr(match, 'session_id', None), match.match_id)
        try:
            health=read_packet(self.path.with_suffix('.health.json'))
        except (OSError,ValueError):
            health=None
        if (health and health.get('game_pid')==self.game_pid
                and time.time()-health.get('updated_at',0)<4
                and not health.get('connected')):
            from src.collector_connection import connection_notice
            status=health.get('connection',{})
            signature=(status.get('state'),status.get('code'),status.get('attempts'))
            if status.get('message') and signature!=getattr(self,'_connection_notice',None):
                print(connection_notice(status),flush=True)
                self._connection_notice=signature
            if status.get('state')=='blocked':
                raise BoxDataUnavailable('component_transport_blocked')
            raise BoxDataUnavailable('component_transport_disconnected')
        try:
            packet = read_packet(self.path)
        except (OSError, ValueError) as exc:
            raise BoxDataUnavailable('waiting_component_packet') from exc
        if packet.get('game_pid') != self.game_pid:
            raise BoxDataUnavailable('component_client_mismatch')
        match = self.matches.snapshot()
        if match.phase == 'finished':
            raise BoxDataUnavailable('component_match_finished')
        if packet.get('match_id') != match.match_id:
            raise BoxDataUnavailable('component_match_mismatch')
        instruction = action_text(packet['payload'])
        payload = packet['payload']
        if payload['data'][0].get('actionName') != 'replace':
            # turnNum is the box's own counter, not Power.log's TURN.
            # The exact option set is the authority for actionable freshness.
            if payload.get('choiceId', -1) < 0:
                if (getattr(match,'option_id',None) is None or
                        payload.get('optionId') != match.option_id):
                    raise BoxDataUnavailable('component_option_mismatch')
            elif time.time() - packet['received_at'] > self.max_age:
                raise BoxDataUnavailable('component_choice_expired')
        elif match.phase != 'mulligan':
            raise BoxDataUnavailable('component_mulligan_finished')
        digest = hashlib.sha256(json.dumps(payload,sort_keys=True,
                                           ensure_ascii=False).encode()).hexdigest()
        if payload['data'][0].get('actionName') != 'replace':
            self.gameplay_recommendation_match = (getattr(match, 'session_id', None), match.match_id)
        return ComponentFrame(str(packet['sequence']), time.time(),
                              self.window_reader(), digest, digest,
                              instruction, payload)

    @staticmethod
    def crop_recommendation(frame):
        return frame


class BoxComponentReader:
    def __init__(self, backend=None):
        self.backend = backend  # Existing OCR is used only by menu/winrate features.

    def read(self, frame_supplier, roi_supplier):
        return self.read_frame(frame_supplier(), roi_supplier)

    def read_frame(self, frame, roi_supplier):
        return OcrEvidence(frame.frame_id,frame.captured_at,
                           tuple(OcrLine(line,1.0) for line in frame.instruction.splitlines()),
                           frame.instruction,1.0,'box_component_json','direct_json',
                           deepcopy(frame.payload['data'][0]))

    def invalidate_cache(self):
        pass
