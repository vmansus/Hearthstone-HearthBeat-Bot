"""Persistent matchmaking mode; active scoped tests alone force Casual."""
import json,os
from pathlib import Path
QUEUE_MODE_LABELS={'wild_ranked':'狂野排位','standard_ranked':'标准排位','casual':'休闲'}
QUEUE_SPECS={'wild_ranked':(True,'VFT_WILD','ensure_wild_ranked','start_wild_ranked'),'standard_ranked':(True,'VFT_STANDARD','ensure_standard_ranked','start_standard_ranked'),'casual':(False,'VFT_CASUAL','ensure_casual','start_casual')}
def configured_queue_mode(config_path=None):
 from src.card_catalog import data_root
 from src.app_paths import config_path as application_config
 path=Path(config_path) if config_path is not None else application_config(data_root())
 try:config=json.loads(path.read_text(encoding='utf8'))
 except FileNotFoundError:config={}
 mode=config.get('queue_mode','casual')
 if mode not in QUEUE_MODE_LABELS:raise ValueError('无效的对战模式：'+str(mode))
 return mode
def effective_queue_mode(plan_path=None,config_path=None):
 if configured_queue_mode(config_path)=='battlegrounds_solo':return 'battlegrounds_solo'
 from src.card_catalog import data_root
 from src.component_packet_store import read_packet
 path=Path(plan_path) if plan_path is not None else data_root()/'runtime/special-validation-plan.json'
 if path.is_file():
  plan=read_packet(path)
  if (plan.get('state')=='active' and plan.get('game_pid')==int(os.environ.get('HS_BOX_GAME_PID','0')) and plan.get('worker_pid') in (None,os.getpid()) and plan.get('casual_required')):return 'casual'
 return configured_queue_mode(config_path)


def validate_active_game_mode(info,mode):
 """Inspect the live scene; historical game type alone cannot block a lobby."""
 if info.get('scene')!='GAMEPLAY':return
 actual=str(info.get('game_type') or '')
 if not actual:return
 actual_bg=actual.startswith('GT_BATTLEGROUNDS')
 if actual_bg!=(mode=='battlegrounds_solo'):
  raise ValueError('当前仍在酒馆战棋对局，请先返回主界面再启动构筑排位。' if actual_bg
                   else '当前仍在构筑对局，请先返回主界面再启动酒馆战棋。')
