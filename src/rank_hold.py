"""Diamond-1 win/loss alternation with pre-queue promotion protection."""
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from threading import RLock
import hashlib,json,time
from concurrent.futures import ThreadPoolExecutor
from src.component_packet_store import read_packet,PacketPublisher

class RankHoldPending(RuntimeError):pass
class RankHoldBlocked(RuntimeError):pass

@dataclass(frozen=True)
class HoldDecision:
 action:str
 reason:str

def decide(rank,pending_loss=False):
 level=rank.get('star_level')
 if type(level) is not int or not 1<=level<=51:raise RankHoldBlocked('无法确认段位，段位保持已阻止匹配')
 if level==51:raise RankHoldBlocked('当前已是传说，本赛季无法通过输局降回钻石；段位保持已阻止匹配')
 stars,maximum,bonus=(rank.get(k) for k in ('stars','max_stars','stars_per_win'))
 if any(type(v) is not int for v in (stars,maximum,bonus)) or maximum<=0 or not 0<=stars<maximum or not 1<=bonus<=100:
  raise RankHoldBlocked('无法确认星数或每胜加星数，段位保持已阻止匹配')
 threshold,streak=rank.get('win_streak_threshold'),rank.get('win_streak')
 if type(threshold) is not int or type(streak) is not int:raise RankHoldBlocked('无法确认连胜加星规则，段位保持已阻止匹配')
 gain=bonus*(2 if threshold>0 and streak+1>=threshold else 1)
 distance=(50-level)*maximum+maximum-stars
 if gain>=distance:return HoldDecision('concede','下一胜可能晋级传说，优先投降保护段位')
 if level==50 and pending_loss:return HoldDecision('concede','钻石1上一局已胜，本局按段位保持配置投降')
 return HoldDecision('play','正常按盒子推荐对战')

class RankHoldRuntime:
 def __init__(self,path,reader=None,clock=time.monotonic):
  from src.client_rank_reader import read_ranks
  self.path=Path(path);self.path.parent.mkdir(parents=True,exist_ok=True);self.writer=PacketPublisher(path);self.reader=reader or read_ranks;self.clock=clock
  self.lock=RLock();self.future=None;self.future_key=None;self.executor=ThreadPoolExecutor(max_workers=1,thread_name_prefix='rank-hold-read')
  self.current=None
  try:self.state=read_packet(path)
  except FileNotFoundError:self.state={'contexts':{}}
  except (OSError,ValueError) as exc:raise RankHoldBlocked('无法读取段位保持状态，已阻止匹配：'+str(exc)) from exc
  if not isinstance(self.state.get('contexts'),dict):raise RankHoldBlocked('段位保持状态损坏，请先检查状态文件')
 def save(self):
  try:written=self.writer.publish(self.state)
  except OSError as exc:raise RankHoldBlocked('段位保持状态保存失败，已阻止匹配：'+str(exc)) from exc
  if not written:raise RankHoldPending('段位保持状态暂未写入，等待后重试匹配')
 def context(self,client,mode,rank):
  account=rank.get('account_key');season=rank.get('season_id');games=rank.get('season_games')
  if not isinstance(account,str) or not account or type(season) is not int or type(games) is not int:
   raise RankHoldBlocked('无法确认账号、赛季或场次，段位保持已阻止匹配')
  identity=json.dumps([str(Path(client.executable).resolve()).casefold(),account,mode,season])
  return hashlib.sha256(identity.encode()).hexdigest()
 def prepare(self,client,mode):
  key=(client.pid,str(client.executable),mode)
  with self.lock:
   if self.future is None:
    self.future_key=key;self.future=self.executor.submit(self.reader,client.pid,client.executable)
    raise RankHoldPending('正在核对段位、星数和加星倍率，尚未开始匹配')
   if not self.future.done():raise RankHoldPending('等待段位保护校验完成，尚未开始匹配')
   future,self.future=self.future,None
   if key!=self.future_key:raise RankHoldPending('客户端或模式已变化，重新核对段位')
   try:rank=future.result()[mode]
   except Exception as exc:raise RankHoldBlocked('段位保护读取失败：'+str(exc)) from exc
   context=self.context(client,mode,rank)
   entry=self.state['contexts'].setdefault(context,dict(pending_loss=False))
   self.reconcile(entry)
   if entry.get('match_key') and not entry.get('finished'):
    raise RankHoldPending('等待上一局真实胜负回执，暂不续局')
   if entry.get('finished') and rank['season_games']<=entry.get('before_games',-1):
    raise RankHoldPending('等待客户端更新上一局段位，暂不续局')
   if entry.get('queued') and rank['season_games']!=entry.get('before_games'):
    raise RankHoldBlocked('上次匹配的结算身份不完整，段位保持已停止续局，请检查记录')
   decision=decide(rank,entry.get('pending_loss',False))
   entry.update(mode=mode,client_key=str(Path(client.executable).resolve()).replace('\\','/').casefold(),before_level=rank['star_level'],before_games=rank['season_games'],action=decision.action,reason=decision.reason,match_key=None,finished=False,queued=True)
   self.current=context;self.save()
   return decision
 def reconcile(self,entry):
  if not entry.get('match_key') or entry.get('finished'):return
  import sqlite3
  from src.statistics_service import default_statistics_path
  db=default_statistics_path()
  if not db.is_file():return
  with sqlite3.connect('file:'+str(db)+'?mode=ro',uri=True) as c:
   row=c.execute('select result from games where match_key=?',(entry['match_key'],)).fetchone()
  if row and row[0]:self.finish(entry,row[0])
 def observe(self,event):
  if event.get('game_type')!='GT_RANKED' or event.get('mode') not in ('standard','wild'):return
  with self.lock:
   mode=event['mode'];key=event['match_key']
   # Rebind a persisted, queued plan after a Worker restart only through its
   # actual match record; never guess a result from an option or button click.
   candidates=[(k,v) for k,v in self.state['contexts'].items() if v.get('mode')==mode and (v.get('match_key')==key or (k==self.current and v.get('queued')))]
   if len(candidates)!=1:return
   context,entry=candidates[0]
   if entry.get('client_key') and not key.startswith(entry['client_key']+'|'):return
   if entry.get('queued'):
    entry.update(match_key=key,queued=False);self.current=context;self.save()
   if event.get('result') and not entry.get('finished'):
    self.finish(entry,event['result']);self.save()
 def finish(self,entry,result):
  if result=='win' and entry.get('before_level')==50:entry['pending_loss']=True
  elif result=='loss':entry['pending_loss']=False
  # Draws leave the owed loss intact.
  entry.update(finished=True,result=result,queued=False)
 def concession(self,match_key):
  with self.lock:
   entries=[v for v in self.state['contexts'].values() if v.get('match_key')==match_key and not v.get('finished') and v.get('action')=='concede']
   return entries[0]['reason'] if len(entries)==1 else None
 def close(self):self.executor.shutdown(wait=False,cancel_futures=True)

_runtime=None

def runtime():
 global _runtime
 if _runtime is None:
  from src.card_catalog import data_root
  _runtime=RankHoldRuntime(data_root()/'runtime/rank-hold.json')
 return _runtime

def prepare_queue(client,queue_mode):
 from src.match_options import load_match_options
 if not load_match_options().rank_hold_enabled or queue_mode not in ('standard_ranked','wild_ranked'):return None
 import sys
 service=getattr(sys.modules.get('FSM_action'),'statistics_service',None)
 if service is None or service.game_pid!=client.pid:
  raise RankHoldBlocked('当前客户端的对局统计未就绪，段位保持已阻止匹配')
 return runtime().prepare(client,'standard' if queue_mode=='standard_ranked' else 'wild')

def observe_statistics_event(event):
 if _runtime is not None:_runtime.observe(event)

def current_concession():
 if _runtime is None:return None
 import sys
 service=getattr(sys.modules.get('FSM_action'),'statistics_service',None)
 if service is None or service.journal.current is None:return None
 game=service.journal.current
 if game.game_type!='GT_RANKED' or game.complete:return None
 return _runtime.concession(game.key)
