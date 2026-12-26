"""Observe the box's existing UI callback and publish only ladder action data."""
import json
import os
from pathlib import Path
import sys
import time
from threading import Event

SOURCE = r'''
const cef=Process.getModuleByName('libcef.dll');
let last='', lastAt=0, calls=0,recommendCalls=0,encodedCalls=0,unencodedCalls=0,lastRecommendAt=0,battleCalls=0,winrateCalls=0,lastWinrate='',lastWinrateAt=0;
const bgLast={};
function inspect(text) {
  if(text && text.includes('onUpdateWinrateData')) {
    const m=text.match(/atob\(['"]([A-Za-z0-9+/=]+)['"]\)/);if(!m)return;
    const now=Date.now();if(m[1]===lastWinrate&&now-lastWinrateAt<100)return;
    lastWinrate=m[1];lastWinrateAt=now;winrateCalls++;send({event:'winrate_packet',encoded:m[1]});return;
  }
  if(text && /(?:window\.)?onUpdateBattle(?:ActionRecommend|Stations)\s*\(/.test(text)) {
    battleCalls++;
    const key=text.includes('onUpdateBattleActionRecommend')?'actions':'stations';
    const now=Date.now(),previous=bgLast[key];
    if(previous && previous.text===text && now-previous.at<100)return;
    bgLast[key]={text,at:now};
    send({event:'battlegrounds_packet',callback:text});return;
  }
  if(!text || !text.includes('onUpdateLadderActionRecommend'))return;
  recommendCalls++;lastRecommendAt=Date.now();
  const m=text.match(/atob\(['"]([A-Za-z0-9+/=]+)['"]\)/);
  if(!m){unencodedCalls++;return;}encodedCalls++;
  const now=Date.now();
  if(m[1]===last && now-lastAt<100)return;
  last=m[1];lastAt=now;
  send({event:'packet',encoded:m[1]});
}
let hooks=0;
for(const name of ['cef_string_utf8_to_utf16','cef_string_utf16_to_utf8','cef_string_utf16_set','cef_string_utf8_set','cef_string_wide_set']) {
  try {
    Interceptor.attach(cef.getExportByName(name),{onEnter(a){
      calls++;
      try{const length=a[1].toUInt32(); if(length<20||length>262144)return;
        inspect((name==='cef_string_utf8_to_utf16'||name==='cef_string_utf8_set')?a[0].readUtf8String(length):a[0].readUtf16String(length));
      }catch(_){}
    }});hooks++;
  }catch(_){}
}
send({event:'ready',hooks});
setInterval(()=>send({event:'heartbeat',calls,recommendCalls,encodedCalls,unencodedCalls,lastRecommendAt,battleCalls,winrateCalls}),1000);
'''


def resolve_box_process(preferred_pid, expected_executable=None):
    """Reconnect to a restarted unique box; never follow a reused PID."""
    import psutil
    candidates=[]
    for process in psutil.process_iter(['name']):
        if (process.info.get('name') or '').casefold()!='hsang.exe':continue
        try:
            executable=Path(process.exe()).resolve()
            if expected_executable is not None and executable!=Path(expected_executable).resolve():continue
            candidates.append((process.pid,executable))
        except (OSError,psutil.Error):continue
    # Multiple boxes cannot safely be assigned to this client's callback stream.
    if len(candidates)!=1:raise RuntimeError('unique_box_process_unavailable')
    return candidates[0]


def main(box_pid, game_pid, log_root, output, history=None, duration=None):
    import base64
    try:
        import frida
    except ImportError:
        sys.path.insert(0,str(Path(os.environ['LOCALAPPDATA'])/'Temp'/'hsl-frida-probe'))
        import frida
    from src.game_state.displayed_match import DisplayedMatchReader
    from src.box_component_data import action_text
    from src.component_packet_store import PacketPublisher,read_packet
    from src.box_recovery import BoxRecoveryController,BoundBoxRestarter

    output=Path(output)
    output.parent.mkdir(parents=True,exist_ok=True)
    publisher=PacketPublisher(output)
    bg_publishers={name:PacketPublisher(output.with_name(output.stem+'-'+name+'.json'))
                   for name in ('battlegrounds_actions','battlegrounds_stations')}
    def local_player_identity():
        health=read_packet(output.parent/f'client-health-{game_pid}.json')
        if health.get('game_pid')!=int(game_pid) or not 0<=time.time()-health.get('at',0)<8:return {}
        return health
    matches=DisplayedMatchReader(Path(log_root),local_player_provider=local_player_identity)
    sequence=0
    reconnect=Event()
    stopped=Event()
    from threading import Thread
    def control():
        for line in sys.stdin:
            if line.strip()=='stop':stopped.set();return
    Thread(target=control,name='collector-control',daemon=True).start()
    recovery=BoxRecoveryController(game_pid,output.with_suffix('.recovery-state.json'))
    restarter=None
    health={'connected':False,'callbacks':0,'last_packet_at':None}
    heartbeat=[time.monotonic()]
    health_writer=PacketPublisher(output.with_suffix('.health.json'))
    from src.component_winrate import make_winrate_packet,winrate_path
    winrate_publisher=PacketPublisher(winrate_path(output))
    winrate_reader=None
    winrate_sequence=0

    def receive(message,data):
        nonlocal sequence,winrate_reader,winrate_sequence
        if message.get('type') != 'send':
            health['connected']=False
            reconnect.set()
            print('box_component_error:'+str(message.get('description')),flush=True)
            return
        item=message['payload']
        heartbeat[0]=time.monotonic()
        if item.get('event')=='heartbeat':
            health['callbacks']=item.get('calls',0)
            health['recommendation_callbacks']=item.get('recommendCalls',0)
            health['battlegrounds_callbacks']=item.get('battleCalls',0)
            health['encoded_recommendation_callbacks']=item.get('encodedCalls',0)
            health['unrecognized_recommendation_encoding']=item.get('unencodedCalls',0)
            health['last_recommendation_callback_at']=item.get('lastRecommendAt',0)/1000
            health['winrate_callbacks']=item.get('winrateCalls',0)
            return
        if item.get('event')=='winrate_packet':
            try:
                import copy
                if winrate_reader is None:winrate_reader=copy.deepcopy(matches)
                payload=json.loads(base64.b64decode(item['encoded'],validate=True).decode('utf8'))
                match=winrate_reader.snapshot(identity_only=True)
                if winrate_reader.finished:return
                local=str(local_player_identity().get('local_player_id') or '')
                own=winrate_reader.names.get(local)
                other=next((n for p,n in winrate_reader.names.items() if p!=local),None)
                winrate_sequence+=1
                packet=make_winrate_packet(payload,match,game_pid,box_pid,winrate_sequence,own,other)
                winrate_publisher.publish(packet);health['last_winrate_at']=packet['received_at'];health.pop('winrate_error',None)
            except Exception as exc:health['winrate_error']=str(exc)
            return
        if item.get('event')=='ready':
            health['connected']=bool(item.get('hooks'))
            if not health['connected']:reconnect.set()
            print('box_component_ready:'+str(item.get('hooks')),flush=True)
            return
        if item.get('event')=='battlegrounds_packet':
            try:
                from src.battlegrounds import decode_callback
                channel,payload=decode_callback(item['callback'])
                match=matches.snapshot(identity_only=True)
                sequence+=1
                packet=dict(channel=channel,payload=payload,sequence=sequence,
                            game_pid=int(game_pid),box_pid=int(box_pid),match_id=match.match_id,
                            session_id=match.session_id,received_at=time.time())
                bg_publishers[channel].publish(packet)
                health['last_battlegrounds_packet_at']=time.time()
                if history:
                    with Path(history).open('a',encoding='utf8') as handle:
                        handle.write(json.dumps(packet,ensure_ascii=False)+'\n')
                print(f'box_battlegrounds_packet:{sequence}:{channel}',flush=True)
            except Exception as exc:
                print('box_battlegrounds_read_error:'+type(exc).__name__+':'+str(exc),flush=True)
            return
        if item.get('event')!='packet':return
        try:
            payload=json.loads(base64.b64decode(item['encoded'],validate=True).decode('utf8'))
            if not isinstance(payload,dict) or not isinstance(payload.get('data'),list):return
            snapshot=matches.snapshot(identity_only=True)
            health['last_packet_at']=time.time()
            sequence+=1
            packet={'game_pid':int(game_pid),'box_pid':int(box_pid),
                    'match_id':snapshot.match_id,'received_at':time.time(),
                    'sequence':sequence,'payload':payload}
            publisher.publish(packet)
            if history:
                try:
                    with Path(history).open('a',encoding='utf8') as handle:
                        handle.write(json.dumps(packet,ensure_ascii=False)+'\n')
                except OSError as exc:
                    print('box_component_history_error:'+str(exc),flush=True)
            try:text=action_text(payload)
            except Exception as exc:text=str(exc)
            print(f'box_component_packet:{sequence}:turn={payload.get("turnNum")}:'+text.replace('\n',' / '),flush=True)
        except Exception as exc:
            print('box_component_read_error:'+type(exc).__name__+':'+str(exc),flush=True)

    connection_generation=0
    from src.collector_connection import ConnectionRecovery,connection_notice
    connection=ConnectionRecovery()

    def detached(generation,*details):
        if generation!=connection_generation:return
        health['connected']=False
        reconnect.set()
        print('box_component_disconnected:'+str(details),flush=True)

    session=None
    box_executable=None
    started=time.monotonic()
    next_health=0
    next_recovery=0
    try:
        while not stopped.is_set() and (duration is None or time.monotonic()-started<duration):
            needs_connection = session is None or reconnect.is_set() or time.monotonic()-heartbeat[0]>4
            if needs_connection and connection.ready(time.monotonic()):
                connection_generation+=1
                health.update(connected=False,callbacks=0)
                if session is not None:
                    try:session.detach()
                    except Exception:pass
                session=None
                reconnect.clear()
                try:
                    box_pid,box_executable=resolve_box_process(box_pid,box_executable)
                    if restarter is None:restarter=BoundBoxRestarter(box_pid,box_executable,game_pid,stopped.is_set)
                    health['box_pid']=int(box_pid)
                    session=frida.attach(int(box_pid))
                    generation=connection_generation
                    session.on('detached',lambda *details,g=generation:detached(g,*details))
                    script=session.create_script(SOURCE)
                    script.on('message',lambda message,data,g=generation:receive(message,data) if g==connection_generation else None)
                    script.on('destroyed',lambda g=generation:detached(g,'script_destroyed'))
                    heartbeat[0]=time.monotonic()
                    script.load()
                    if reconnect.is_set():
                        raise RuntimeError('box_callback_hooks_unavailable_or_detached')
                except Exception as exc:
                    connection_generation+=1
                    if session is not None:
                        try:session.detach()
                        except Exception:pass
                    session=None
                    health['connected']=False
                    status=connection.failure(exc,time.monotonic())
                    print('box_component_connect_error:'+connection_notice(status),flush=True)
                    reconnect.set()
            elif not needs_connection and health.get('connected') and health.get('callbacks',0)>0:
                connection.connected()
            if restarter is not None:restarter.maintain()
            if time.monotonic()>=next_recovery:
                next_recovery=time.monotonic()+1
                try:
                    request=read_packet(output.with_suffix('.recovery.json'))
                    client_health=read_packet(output.parent/f'client-health-{game_pid}.json')
                    match=matches.snapshot()
                    if (request.get('state')=='cancelled' and request.get('game_pid')==int(game_pid)
                            and 0<=time.time()-request.get('updated_at',0)<4):recovery.recovered()
                    if (not connection.blocked and health.get('connected')
                            and restarter is not None and recovery.reserve(request,match,client_health)):
                        print('推荐持续缺失，正在后台重启绑定的炉石盒子并恢复采集。',flush=True)
                        health_writer.publish(dict(health,updated_at=time.time(),game_pid=int(game_pid),
                            recovery=dict(state=recovery.status,error=None,last_at=recovery.last_at)))
                        connection_generation+=1
                        if session is not None:
                            session.detach();session=None
                        try:
                            box_pid,restarted=restarter.restart()
                            recovery.finished()
                            print('盒子已重启，等待本局推荐恢复。' if restarted else '检测到盒子已被重新打开，改为重新连接。',flush=True)
                        except Exception as exc:
                            recovery.finished(exc)
                            print('盒子自动恢复失败：'+str(exc)+'；不会继续反复重启。',flush=True)
                        reconnect.set()
                except (OSError,ValueError):pass
                except Exception as exc:
                    print('盒子恢复状态暂不可读：'+str(exc),flush=True)
            publisher.flush()
            winrate_publisher.flush()
            for bg_publisher in bg_publishers.values():bg_publisher.flush()
            if time.monotonic()>=next_health:
                health_writer.publish(dict(health,updated_at=time.time(),game_pid=int(game_pid),
                    connection=dict(connection.status),
                    recovery=dict(state=recovery.status,error=recovery.error,last_at=recovery.last_at)))
                next_health=time.monotonic()+1
            time.sleep(.05)
    finally:
        stopped.set()
        if restarter is not None:restarter.close()
        if session is not None:
            session.detach()


if __name__=='__main__':
    main(*sys.argv[1:])
