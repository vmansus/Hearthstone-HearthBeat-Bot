"""Track actual result-page changes without creating idle keepalive input."""
import json
class ResultProgress:
 def __init__(self):
  self.signature=None;self.changed_at=0.;self.clicks=0;self.last_click_at=-10.
 def observe(self,packet,now):
  signature=json.dumps([packet.get('screen_instance'),packet.get('scene'),packet.get('stage'),packet.get('game_over'),packet.get('ready'),packet.get('panels'),packet.get('dialog_id'),packet.get('dialog_text')],sort_keys=True,ensure_ascii=False)
  changed=signature!=self.signature
  if changed:
   self.signature=signature;self.changed_at=now;self.clicks=0;self.last_click_at=-10.
  age=max(0.,now-self.changed_at)
  ended=packet.get('game_over') is True or (packet.get('panels') or {}).get('m_shown') is True
  return dict(state_changed=changed,unchanged_seconds=round(age,2),click_attempts=self.clicks,stalled=ended and age>=15,result_timed_out=ended and age>=90)
 def can_click(self,now):return self.clicks<3 and now-self.last_click_at>=.8
 def submitted(self,now):self.clicks+=1;self.last_click_at=now
