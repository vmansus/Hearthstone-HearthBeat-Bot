"""Deduplicate observed opponent timers; never infer messages from friendly speech."""
import math

MANUAL_EMOTES={'GREETINGS':'hello','THANKS':'thanks','WELL_PLAYED':'well_played',
               'WOW':'wow','OOPS':'oops','THREATEN':'threaten'}


class OpponentEmoteTracker:
    def __init__(self):
        self.instance=None
        self.seen={}
        self.initialized=False
        self.last_clock=None
        self.ages={};self.present=set()

    def observe(self, packet):
        if not isinstance(packet,dict):return None
        instance=packet.get('instance');clock=packet.get('clock');ages=packet.get('ages')
        if not isinstance(instance,str) or type(clock) not in (int,float) or not math.isfinite(clock) or not isinstance(ages,dict):return None
        if instance!=self.instance:
            self.instance=instance;self.seen={};self.initialized=False;self.last_clock=None;self.ages={};self.present=set()
        if self.last_clock is not None and clock<self.last_clock:return None
        self.last_clock=clock
        latest=None;present=set()
        for kind,age in ages.items():
            if kind not in MANUAL_EMOTES or type(age) not in (int,float) or not math.isfinite(age) or not 0<=age<=30:continue
            when=clock-age
            previous=self.seen.get(kind)
            previous_age=self.ages.get(kind)
            present.add(kind)
            # Timer fields are floats; sub-frame rounding is not another message.
            # A voice line can keep its timer at zero while playing. That whole
            # plateau is one episode, not a new emote on every snapshot.
            new=(previous is None or kind not in self.present or
                 (previous_age is not None and previous_age>.75 and when>previous+.75))
            self.seen[kind]=when;self.ages[kind]=age
            if new and self.initialized and (latest is None or age<latest['age']):
                latest=dict(kind=kind,emote=MANUAL_EMOTES[kind],age=age)
        self.present=present
        self.initialized=True
        return latest
