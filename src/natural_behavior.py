"""Cooperative, optional idle input. Never waits, clicks cards, or chooses plays."""
import random
import math
import time

FREQUENCIES={'low':(14.,26.),'medium':(8.,16.),'high':(5.,10.)}
EMOTE_TYPES={'hello':'GREETINGS','thanks':'THANKS','well_played':'WELL_PLAYED',
             'wow':'WOW','oops':'OOPS','threaten':'THREATEN'}


class NaturalBehavior:
    def __init__(self,reader,inputs,window_reader,clock=time.monotonic,rng=None):
        self.reader=reader;self.inputs=inputs;self.window_reader=window_reader
        self.clock=clock;self.rng=rng or random.Random()
        self.generation=None;self.turn=None;self.phase=None
        self.next_at=0.;self.deadline=0.;self.turn_seen_at=0.;self.sent_emote=False
        self.emote_attempted=False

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
        if not options.natural_enabled or busy or state.is_my_turn or getattr(state,'is_end',False):
            if self.phase=='emote':self.cancel()
            else:self.phase=None
            return
        if getattr(self.inputs,'is_isolated',False) is not True:return
        now=self.clock();generation=getattr(state,'game_generation',None)
        turn=getattr(state,'game_num_turns_in_play',0)
        if generation!=self.generation:
            self.cancel();self.generation=generation;self.turn=None;self.sent_emote=False;self.emote_attempted=False
        if turn!=self.turn:
            self.turn=turn;self.turn_seen_at=now
            self.next_at=now+self.rng.uniform(*FREQUENCIES[options.natural_frequency])
        if now<self.next_at and self.phase!='emote':return
        geometry=self.window_reader();ui=self.reader.snapshot(0)
        if (ui.get('width'),ui.get('height'))!=geometry.size:return
        if ui.get('is_my_turn') is not False or ui.get('game_ready') is not True:
            self._close_menu(geometry,ui);return
        if (ui.get('game_busy') or ui.get('target_mode') or ui.get('held_card')
                or ui.get('selected_source') or ui.get('selected_suboption')
                or (ui.get('choice') or {}).get('shown')
                or (ui.get('assemble') or {}).get('shown') or (ui.get('rewind') or {}).get('shown')):
            self._close_menu(geometry,ui);return
        if self.phase=='emote':
            menu=ui.get('emotes') or {}
            if not options.natural_emote_enabled or now>=self.deadline or menu.get('blocked'):
                self._close_menu(geometry,ui);return
            if not menu.get('shown'):return
            choices=[b for b in menu.get('options',[]) if b.get('type')==EMOTE_TYPES[options.natural_emote]]
            point=self._point(choices[0],geometry) if len(choices)==1 else None
            if point is None:self._close_menu(geometry,ui);return
            self.inputs.click(geometry.handle,point,'left');self.phase=None
            self.sent_emote=True;return
        self.next_at=now+self.rng.uniform(*FREQUENCIES[options.natural_frequency])
        # A pre-existing menu belongs to another operation/user.
        if (ui.get('emotes') or {}).get('shown'):return
        if (options.natural_emote_enabled and not self.emote_attempted and turn>2
                and now-self.turn_seen_at>=8 and self.rng.random()<.15):
            point=self._point(ui.get('hero'),geometry)
            if point:
                self.inputs.click(geometry.handle,point,'right')
                self.emote_attempted=True;self.phase='emote';self.deadline=now+1.5
            return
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
            self.phase=None;self.next_at=self.clock()+60
