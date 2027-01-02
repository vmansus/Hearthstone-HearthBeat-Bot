"""Independent event journal for local-player results, format and hero class."""
from dataclasses import dataclass,field
from datetime import datetime,timedelta,timezone
from pathlib import Path
import re

from power_log import find_latest_power_log
from src.log_tail import LogTail
from src.card_catalog import hero_classes


@dataclass
class JournalMatch:
    key:str
    started_at:str
    started_epoch:float
    mode:str='unknown'
    game_type:str='unknown'
    names:dict=field(default_factory=dict)
    players:dict=field(default_factory=dict)
    entities:dict=field(default_factory=dict)
    heroes:dict=field(default_factory=dict)
    outcomes:dict=field(default_factory=dict)
    complete:bool=False
    reported:bool=False
    decision_id:str=""

    def local_player(self,preferred=''):
        if preferred:
            matches=[pid for pid,name in self.names.items() if name.casefold()==preferred.casefold()]
        else:
            matches=[pid for pid,name in self.names.items() if name and not name.casefold().startswith('unknown ')]
        return matches[0] if len(matches)==1 else None


class MatchJournal:
    def __init__(self,log_root,client_key,player_name='',cards=None):
        self.tail=LogTail(lambda:find_latest_power_log(log_root))
        self.client_key=client_key
        self.player_name=player_name
        self.preferred_name=player_name
        self.cards=cards if cards is not None else hero_classes()
        self.current=None
        self.entity_id=None
        self._generation=0

    def _observation(self):
        game=self.current
        if game is None:return None
        local=game.local_player(self.player_name)
        if local is None or local not in game.heroes:return None
        if not self.player_name:self.player_name=game.names[local]
        hero=game.heroes[local]
        result={'WON':'win','LOST':'loss','CONCEDED':'loss','TIED':'draw'}.get(game.outcomes.get(local))
        return dict(match_key=game.key,decision_id=game.decision_id,started_at=game.started_at,started_epoch=game.started_epoch,
            hero_class=self.cards.get(hero,'UNKNOWN'),hero_id=hero,
            opponent_class=next((self.cards.get(card,'UNKNOWN') for pid,card in game.heroes.items() if pid!=local),''),
            mode=game.mode,game_type=game.game_type,result=result if game.complete else None,complete=game.complete)

    def poll(self):
        lines=self.tail.poll()
        if self.tail.generation!=self._generation:
            self._generation=self.tail.generation;self.current=None;self.entity_id=None
            self.player_name=self.preferred_name
        if not lines:return []
        observations=[]
        for line in lines:
            if ' GameState.DebugPrintPower() - ' in line.text:
                payload=line.text.partition(' GameState.DebugPrintPower() - ')[2].strip()
                if payload=='CREATE_GAME':
                    if self.current is not None and not self.current.reported:
                        old=self._observation()
                        if old and old['result']:observations.append(old)
                    session=self.tail.path.parent.name
                    date=datetime.strptime(session.removeprefix('Hearthstone_'),'%Y_%m_%d_%H_%M_%S')
                    stamp=re.match(r'D (\d\d:\d\d:\d\d\.\d+)',line.text)
                    if stamp:
                        clock=datetime.strptime(stamp[1][:15],'%H:%M:%S.%f')
                        started=date.replace(hour=clock.hour,minute=clock.minute,second=clock.second,microsecond=clock.microsecond)
                        if started<date-timedelta(hours=12):started+=timedelta(days=1)
                    else:started=date
                    started=started.replace(tzinfo=datetime.now().astimezone().tzinfo)
                    self.current=JournalMatch(f'{self.client_key}|{session}|{line.start}',started.isoformat(),started.timestamp())
                    self.entity_id=None
                    continue
                if self.current is not None:self._power(payload)
            elif (self.current is not None and
                  line.text.partition(" PowerTaskList.DebugPrintPower() - ")[2].strip()=="CREATE_GAME"):
                self.current.decision_id=str(line.end)
            elif ' GameState.DebugPrintGame() - ' in line.text and self.current is not None:
                payload=line.text.partition(' GameState.DebugPrintGame() - ')[2].strip()
                if m:=re.fullmatch(r'PlayerID=(\d+), PlayerName=(.*)',payload):self.current.names[m[1]]=m[2].strip()
                elif payload.startswith('FormatType='):
                    self.current.mode={'FT_WILD':'wild','FT_STANDARD':'standard','FT_CLASSIC':'classic','FT_TWIST':'twist'}.get(payload.split('=',1)[1],'unknown')
                elif payload.startswith('GameType='):self.current.game_type=payload.split('=',1)[1]
        current=self._observation()
        if current and not self.current.reported:
            observations.append(current)
            if current['result']:self.current.reported=True
        return observations

    def _power(self,text):
        game=self.current
        if m:=re.match(r'Player EntityID=(\d+) PlayerID=(\d+)',text):
            game.players[m[1]]=m[2];self.entity_id=m[1]
        elif m:=re.match(r'GameEntity EntityID=(\d+)',text):self.entity_id=m[1]
        elif m:=re.match(r'FULL_ENTITY - Creating ID=(\d+) CardID=(\S*)',text):
            self.entity_id=m[1];game.entities.setdefault(m[1],{})['card']=m[2]
        elif m:=re.match(r'(?:SHOW_ENTITY - Updating Entity|CHANGE_ENTITY - Updating Entity)=(.+?) CardID=(\S*)',text):
            self.entity_id=self._id(m[1]);game.entities.setdefault(self.entity_id,{})['card']=m[2]
        elif m:=re.fullmatch(r'TAG_CHANGE Entity=(.*?) tag=(\S+) value=(.*)',text):
            entity,tag,value=m.groups();eid=self._id(entity);self._tag(eid,tag,value.strip())
            player=game.players.get(eid)
            if player is None:
                player=next((pid for pid,name in game.names.items() if name.casefold()==entity.casefold()),None)
            if tag=='PLAYSTATE' and player is not None:game.outcomes[player]=value.strip()
            if tag=='STATE' and value.strip()=='COMPLETE':game.complete=True
            if tag=='STEP' and value.strip()=='FINAL_GAMEOVER':game.complete=True
        elif m:=re.fullmatch(r'tag=(\S+) value=(.*)',text):
            if self.entity_id is not None:self._tag(self.entity_id,m[1],m[2].strip())

    def _tag(self,entity,tag,value):
        data=self.current.entities.setdefault(entity,{})
        data[tag]=value
        if data.get('CARDTYPE')=='HERO' and data.get('CONTROLLER') and data.get('card'):
            self.current.heroes.setdefault(data['CONTROLLER'],data['card'])

    @staticmethod
    def _id(text):
        match=re.search(r'\bid=(\d+)\b',text)
        return match[1] if match else text.strip()
