"""User-authorized deck changes, applied only at the normal deck chooser."""
import json
import os
from pathlib import Path
import time

from src.component_packet_store import PacketPublisher,read_packet
_session_tools=None


def ensure_validation_queue(plan_path):
    """Enforce saved mode; only an active owned test may override it."""
    global _session_tools
    from src.queue_mode import effective_queue_mode,QUEUE_SPECS
    path=Path(plan_path)
    plan=read_packet(path) if path.is_file() else {}
    game_pid=int(os.environ.get('HS_BOX_GAME_PID','0'))
    owned=plan.get('game_pid')==game_pid and plan.get('worker_pid') in (None,os.getpid())
    if owned and plan.get('state')=='active' and plan.get('pause_for_deck_setup'):return False
    try:mode=effective_queue_mode(path)
    except ValueError:return False
    if mode not in QUEUE_SPECS:return False
    expected_ranked,visuals,operation,_=QUEUE_SPECS[mode]
    from src.card_catalog import data_root
    from src.client_session_tools import ClientSessionTools
    import psutil
    if (_session_tools is None or getattr(_session_tools,'operation',operation)!=operation or getattr(_session_tools,'pid',game_pid)!=game_pid):
        if _session_tools is not None:_session_tools.close()
        _session_tools=ClientSessionTools(game_pid,psutil.Process(game_pid).exe(),
            data_root()/'ui/EmberArk.SessionTools.v32.dll',operation=operation)
    try:
        result=_session_tools.execute()
    except Exception:
        # A failed native query cannot authorize Ranked or terminate the bot.
        stale,_session_tools=_session_tools,None
        try:stale.close()
        except Exception:pass
        return False
    return result.get('confirmed') is True and result.get('ranked') is expected_ranked and result.get('visuals')==visuals


def select_validation_deck(plan_path,current_deck,worker_pid=None,game_pid=None):
    plan_path=Path(plan_path)
    if not plan_path.is_file():return current_deck
    plan=read_packet(plan_path)
    if plan.get('state')!='active':return current_deck
    worker_pid=os.getpid() if worker_pid is None else worker_pid
    game_pid=int(os.environ.get('HS_BOX_GAME_PID','0')) if game_pid is None else game_pid
    if plan.get('game_pid')!=game_pid:return current_deck
    owner=plan.get('worker_pid')
    if owner is not None and owner!=worker_pid:
        # A fresh GUI start must not silently resume another Worker's test.
        return current_deck
    plan['worker_pid']=worker_pid
    confirmed=set(plan.get('confirmed',[]))
    events=plan_path.parent/'special-action-events.jsonl'
    if events.exists():
        with events.open(encoding='utf8') as stream:
            for line in stream:
                try:
                    event=json.loads(line)
                    if event.get('at',0)>=plan['started_at'] and event.get('event')=='confirmed':
                        confirmed.add(event['action'])
                except (ValueError,KeyError):continue
    plan['confirmed']=sorted(confirmed)
    stages=plan['stages'];index=plan.get('stage',0)
    while index<len(stages) and set(stages[index]['required']).issubset(confirmed):index+=1
    plan['stage']=index;plan['updated_at']=time.time()
    if index==len(stages):
        plan['state']='completed';deck=plan['restore_deck']
    else:deck=stages[index]['deck']
    plan['selected_deck']=deck
    PacketPublisher(plan_path).publish(plan)
    return deck
