"""Cooperative, optional idle input. Never waits, clicks cards, or chooses plays."""
import random
import math
import time

FREQUENCIES={'low':(14.,26.),'medium':(8.,16.),'high':(5.,10.)}
PROACTIVE_CHANCE={'low':.25,'medium':.45,'high':.70}
EMOTE_TYPES={'hello':'GREETINGS','thanks':'THANKS','well_played':'WELL_PLAYED',
             'wow':'WOW','oops':'OOPS','threaten':'THREATEN'}


class NaturalBehavior:
    def __init__(self,reader,inputs,window_reader,clock=time.monotonic,rng=None):
        self.reader=reader;self.inputs=inputs;self.window_reader=window_reader
        self.clock=clock;self.rng=rng or random.Random()
        self.generation=None;self.turn=None;self.phase=None
        self.next_at=0.;self.deadline=0.;self.turn_seen_at=0.;self.sent_emote=False
        self.proactive_at=None
        self.last_proactive_turn=None
        self.last_sent_at=None
        self.emote_count=0;self.next_emote_at=0.;self.next_reply_poll=0.
        self.emote_reason=None;self.emote_name=None;self.pending_reply=None
        from src.opponent_emotes import OpponentEmoteTracker
        self.opponent_emotes=OpponentEmoteTracker()

    def _observe_opponent(self,ui,options,now):
        if not options.natural_reply_enabled or not isinstance(ui,dict):return
        previous_instance=self.opponent_emotes.instance
        event=self.opponent_emotes.observe(ui.get('opponent_emotes'))
        if previous_instance!=self.opponent_emotes.instance:self.pending_reply=None
        if event is not None:
            name=event['emote'] if options.natural_reply_emote=='same' else options.natural_reply_emote
            self.pending_reply=dict(due=None,expires=now+max(0.,30-event['age']),emote=name,kind=event['kind'])
        # This is time since opposing speech FINISHED. Zero can be a whole
        # queued/playing plateau, not a displayed message we may reply to yet.
        # Start a full local delay only after observing that plateau end.
        packet=ui.get('opponent_emotes') or {}
        if not isinstance(packet,dict) or not isinstance(packet.get('ages'),dict):return
        pending=self.pending_reply
        if (pending and pending['due'] is None
                and packet.get('instance')==self.opponent_emotes.instance
                and packet.get('clock')==self.opponent_emotes.last_clock):
            age=(packet.get('ages') or {}).get(pending['kind'])
            if type(age) in (float,int) and math.isfinite(age) and .1<age<=30:
                pending['due']=now+options.natural_reply_delay_seconds

    def _reply_due(self,now):
        return (self.pending_reply is not None and self.pending_reply['due'] is not None
                and now>=self.pending_reply['due'] and now<self.pending_reply['expires'])

    def _point(self,card,geometry):
        if not isinstance(card,dict) or card.get('active') is not True:return None
        p=card.get('point') or {};w,h=geometry.size
        x,y,z=p.get('x'),p.get('y'),p.get('z')
        if not all(type(v) in (float,int) and math.isfinite(v) for v in (x,y,z)):return None
        if z<=0 or not 0<=x<w or not 0<=y<h:return None
        x,y=round(x),round(y)
        return (x,y) if 0<=x<w and 0<=y<h else None

    def _close_menu(self,geometry,ui):
        # Only dismiss a menu opened by this scheduler; never touch user menus.
        if self.phase=='emote' and (ui.get('emotes') or {}).get('shown'):
            self.inputs.click(geometry.handle,(geometry.size[0]//2,geometry.size[1]//3),'right')
        self.phase=None

    def cancel(self):
        owned=self.phase=='emote';self.phase=None
        if not owned:return
        # One bounded cleanup attempt. A broken optional UI query must never
        # turn every player-action tick into another cleanup retry.
        geometry=self.window_reader();ui=self.reader.snapshot(0)
        if ((ui.get('width'),ui.get('height'))==geometry.size
                and (ui.get('emotes') or {}).get('shown')):
            self.inputs.click(geometry.handle,(geometry.size[0]//2,geometry.size[1]//3),'right')

    def tick(self,state,options,busy=False):
        # This return is before random sampling, UI queries and input.
        if not options.natural_enabled:
            if self.phase=='emote':self.cancel()
            else:self.phase=None
            return
        if getattr(self.inputs,'is_isolated',False) is not True:return
        now=self.clock();generation=getattr(state,'game_generation',None)
        turn=getattr(state,'game_num_turns_in_play',0)
        if generation!=self.generation:
            self.cancel();self.generation=generation;self.turn=None;self.sent_emote=False
            self.proactive_at=self.last_proactive_turn=self.last_sent_at=None
            self.emote_count=0;self.next_emote_at=0.;self.next_reply_poll=0.;self.pending_reply=None
            from src.opponent_emotes import OpponentEmoteTracker
            self.opponent_emotes=OpponentEmoteTracker()
        # Existing action snapshots can observe messages on our turn with no new
        # native query. Optional replies never interrupt the action coordinator.
        cached=getattr(self.reader,'cached',None)
        cached_at=getattr(self.reader,'cached_at',None)
        if type(cached_at) in (float,int) and 0<=now-cached_at<=2:
            self._observe_opponent(cached,options,now)
        if busy or state.is_my_turn or getattr(state,'is_end',False):
            if self.phase=='emote':self.cancel()
            else:self.phase=None
            return
        if not options.natural_reply_enabled:self.pending_reply=None
        if self.pending_reply and now>=self.pending_reply['expires']:self.pending_reply=None
        if self.last_sent_at is not None:
            self.next_emote_at=max(self.next_emote_at,self.last_sent_at+options.natural_emote_interval_seconds)
        if not options.natural_emote_enabled or self.pending_reply:
            self.proactive_at=None
        if turn!=self.turn:
            self.turn=turn;self.turn_seen_at=now
            self.next_at=now+self.rng.uniform(*FREQUENCIES[options.natural_frequency])
            # Roll once, never once per tick. Skip the next opponent turn
            # after a proactive send and discard missed opportunities.
            self.proactive_at=None
            if (turn>2 and options.natural_emote_enabled and self.pending_reply is None
                    and self.emote_count<options.natural_emote_max_per_game
                    and (self.last_proactive_turn is None or turn>self.last_proactive_turn+2)
                    and self.rng.random()<PROACTIVE_CHANCE[options.natural_frequency]):
                self.proactive_at=now+self.rng.uniform(5.,24.)
        poll_due=now>=self.next_reply_poll
        reply_poll=options.natural_reply_enabled and self.emote_count<options.natural_emote_max_per_game and poll_due
        reply_due=self._reply_due(now) and poll_due
        proactive_due=self.proactive_at is not None and now>=self.proactive_at and poll_due
        if proactive_due:
            self.proactive_at=None
        budget=self.emote_count<options.natural_emote_max_per_game and now>=self.next_emote_at
        if now<self.next_at and self.phase!='emote' and not reply_poll and not (budget and (reply_due or proactive_due)):return
        geometry=self.window_reader();ui=self.reader.snapshot(0)
        self.next_reply_poll=now+1.
        if (ui.get('width'),ui.get('height'))!=geometry.size:return
        self._observe_opponent(ui,options,now)
        if ui.get('is_my_turn') is not False or ui.get('game_ready') is not True:
            self._close_menu(geometry,ui);self.next_at=max(self.next_at,now+1);return
        if (ui.get('game_busy') or ui.get('target_mode') or ui.get('held_card')
                or ui.get('selected_source') or ui.get('selected_suboption')
                or (ui.get('choice') or {}).get('shown')
                or (ui.get('assemble') or {}).get('shown') or (ui.get('rewind') or {}).get('shown')):
            self._close_menu(geometry,ui);self.next_at=max(self.next_at,now+1);return
        if self.phase=='emote':
            menu=ui.get('emotes') or {}
            if self.pending_reply is not None:
                # A new opponent event takes priority over an unsent menu.
                # No emote was sent, so restore its unspent cooldown budget.
                self._close_menu(geometry,ui);self.next_emote_at=now;return
            enabled=options.natural_reply_enabled if self.emote_reason=='reply' else options.natural_emote_enabled
            if (not enabled or self.emote_count>=options.natural_emote_max_per_game
                    or now>=self.deadline or menu.get('blocked')
                    or (self.last_sent_at is not None
                        and now-self.last_sent_at<options.natural_emote_interval_seconds)):
                self._close_menu(geometry,ui);return
            if not menu.get('shown'):return
            choices=[b for b in menu.get('options',[]) if b.get('type')==EMOTE_TYPES[self.emote_name]]
            point=self._point(choices[0],geometry) if len(choices)==1 else None
            if point is None:self._close_menu(geometry,ui);return
            self.inputs.click(geometry.handle,point,'left');self.phase=None
            sent=self.clock()
            interval='首次' if self.last_sent_at is None else f'间隔 {sent-self.last_sent_at:.1f} 秒'
            self.last_sent_at=sent
            self.sent_emote=True;self.emote_count+=1
            if self.emote_reason=='proactive':self.last_proactive_turn=turn
            self.next_emote_at=sent+options.natural_emote_interval_seconds
            reason='回应对手' if self.emote_reason=='reply' else '主动互动'
            print(f'[{time.strftime("%H:%M:%S")} INFO] 自然表情已提交：{self.emote_name}（{reason}）'
                  f' · 回合 {turn} · {self.emote_count}/{options.natural_emote_max_per_game} · {interval}',flush=True)
            return
        # A pre-existing menu belongs to another operation/user.
        if (ui.get('emotes') or {}).get('shown'):
            self.next_at=max(self.next_at,now+1);return
        reply_due=self._reply_due(now)
        proactive_due=proactive_due and self.pending_reply is None
        if budget and not (ui.get('emotes') or {}).get('blocked') and (reply_due or proactive_due):
            point=self._point(ui.get('hero'),geometry)
            if point:
                self.inputs.click(geometry.handle,point,'right')
                self.proactive_at=None;self.phase='emote';self.deadline=now+1.5
                self.emote_reason='reply' if reply_due else 'proactive'
                self.emote_name=self.pending_reply['emote'] if reply_due else options.natural_emote
                if reply_due:self.pending_reply=None
                self.next_emote_at=now+options.natural_emote_interval_seconds
            return
        if now<self.next_at:return
        self.next_at=now+self.rng.uniform(*FREQUENCIES[options.natural_frequency])
        if self.phase=='hover':
            self.phase=None
            # Move only; no click at this neutral location.
            self.inputs.move(geometry.handle,(geometry.size[0]//2,geometry.size[1]//3));return
        cards=[]
        if options.natural_hand:cards.extend(ui.get('hand',[]))
        if options.natural_board:
            cards.extend(ui.get('board',[]));cards.extend(ui.get('enemy_board',[]))
            cards.extend(c for c in (ui.get('hero'),ui.get('enemy_hero'),ui.get('power')) if c)
        points=[p for c in cards if (p:=self._point(c,geometry)) is not None]
        if options.natural_idle and self.rng.random()<.25:
            self.inputs.move(geometry.handle,(round(geometry.size[0]*.35),round(geometry.size[1]*.46)));return
        if points:
            self.inputs.move(geometry.handle,self.rng.choice(points));self.phase='hover'
            self.next_at=now+self.rng.uniform(.3,.85)
        elif options.natural_idle:
            self.inputs.move(geometry.handle,(round(geometry.size[0]*.35),round(geometry.size[1]*.46)))

    def safe_tick(self,state,options,busy=False):
        try:self.tick(state,options,busy)
        except Exception:
            # Optional features must never propagate errors into the battle FSM.
            if self.phase=='emote':
                try:self.cancel()
                except Exception:pass
            self.phase=None;self.next_at=self.clock()+60
            self.next_emote_at=max(self.next_emote_at,self.next_at)
            self.next_reply_poll=self.next_at
