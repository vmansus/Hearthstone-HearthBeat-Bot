"""Identity-bound win probability from the box's onUpdateWinrateData callback."""
import math
import os
import time
from pathlib import Path
from src.component_packet_store import PacketPublisher,read_packet
from src.game_state.displayed_match import DisplayedMatchReader,MatchSnapshotUnavailable

def winrate_path(component_path):
    path=Path(component_path)
    return path.with_name(path.stem+'-winrate.json')

def session_key(session_id):
    return str(session_id).rsplit(':',1)[0]

def _name(value):
    return str(value or '').split('#',1)[0].strip().casefold()

def make_winrate_packet(payload,match,game_pid,box_pid,sequence,expected_name,expected_opponent=None,now=None):
    if match.turn<=0:raise ValueError('waiting_active_match')
    raw=payload.get('myWinRate')
    if isinstance(raw,bool) or not isinstance(raw,(int,float)) or not math.isfinite(raw) or not 0<=raw<=100:
        raise ValueError('invalid_myWinRate')
    expected=_name(expected_name)
    if not expected or expected.startswith('unknown '):raise ValueError('winrate_identity_unavailable')
    if _name((payload.get('myPlayer') or {}).get('name'))!=expected:raise ValueError('winrate_player_mismatch')
    opponent=_name(expected_opponent)
    if opponent and not opponent.startswith('unknown ') and _name((payload.get('oppPlayer') or {}).get('name'))!=opponent:
        raise ValueError('winrate_opponent_mismatch')
    return dict(channel='ladder_winrate',source='onUpdateWinrateData',game_pid=int(game_pid),box_pid=int(box_pid),
                match_id=match.match_id,log_session=session_key(match.session_id),sequence=sequence,
                received_at=time.time() if now is None else now,my_win_rate=float(raw),
                display_win_rate=math.floor(raw),identity_verified=True)

class ComponentWinrateMonitor:
    def __init__(self,component_path,game_pid,log_root,*,matches=None,clock=time.monotonic,wall_time=time.time,max_age=90):
        self.path=winrate_path(component_path);self.health_path=Path(component_path).with_suffix('.health.json')
        self.game_pid=int(game_pid);self.matches=matches or DisplayedMatchReader(log_root)
        self.clock=clock;self.wall_time=wall_time;self.max_age=max_age;self.reset()

    def reset(self):
        self.next_read_at=0.;self.last_value=None;self.last_raw_value=None;self.last_diagnostic='waiting_component_winrate'

    def _audit(self,value,reason):
        self.last_value=value;self.last_diagnostic=reason
        try:
            PacketPublisher(self.path.parent/'winrate-latest.json').publish(dict(at=self.wall_time(),worker_pid=os.getpid(),
                game_pid=self.game_pid,source='component',value=value,raw_value=self.last_raw_value,reason=reason,ocr_calls=0))
        except OSError:pass

    def sample(self):
        if self.clock()<self.next_read_at:return None
        self.next_read_at=self.clock()+.25
        try:
            match=self.matches.snapshot(identity_only=True)
            if getattr(self.matches,'finished',False) or match.turn<=0:raise ValueError('component_match_inactive')
            health=read_packet(self.health_path);packet=read_packet(self.path)
            now=self.wall_time()
            if health.get('game_pid')!=self.game_pid or health.get('connected') is not True or not 0<=now-health.get('updated_at',0)<4:
                raise ValueError('winrate_transport_unavailable')
            if packet.get('game_pid')!=self.game_pid or packet.get('box_pid')!=health.get('box_pid'):raise ValueError('winrate_client_mismatch')
            if packet.get('match_id')!=match.match_id or packet.get('log_session')!=session_key(match.session_id):raise ValueError('winrate_match_mismatch')
            if packet.get('channel')!='ladder_winrate' or packet.get('source')!='onUpdateWinrateData' or packet.get('identity_verified') is not True:raise ValueError('winrate_identity_unverified')
            if not 0<=now-packet.get('received_at',0)<=self.max_age:raise ValueError('winrate_packet_expired')
            raw=packet.get('my_win_rate')
            if isinstance(raw,bool) or not isinstance(raw,(int,float)) or not math.isfinite(raw) or not 0<=raw<=100:raise ValueError('invalid_myWinRate')
            self.last_raw_value=float(raw);value=math.floor(raw)
            self._audit(value,'component_myWinRate');return value
        except (OSError,ValueError,TypeError,MatchSnapshotUnavailable) as error:
            self.last_raw_value=None;self._audit(None,str(error));return None
