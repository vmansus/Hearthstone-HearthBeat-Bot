"""Two scoped setup operations on the bound client's main thread."""
import json
from pathlib import Path
import threading
from src.client_ui_reader import SOURCE,load_main_thread_script


class ClientSessionTools:
    def __init__(self,pid,executable,dll_path,operation='ensure_casual',argument=None):
        if operation not in ('startup_state','concede_menu_step','result_dialog_status','open_minion_abilities','enter_constructed','bacon_test_state','concede_bacon_test','ensure_bacon_solo','start_bacon_solo','startup_screen','refresh_test_deck_picker','ensure_casual','collection_counts','game_info','start_casual','continue_end_game','create_test_deck','replace_test_deck','deck_picker','ensure_wild_ranked','ensure_standard_ranked','start_wild_ranked','start_standard_ranked'):raise ValueError('Unknown session operation')
        self.pid=int(pid);self.executable=Path(executable).resolve();self.dll_path=Path(dll_path).resolve()
        self.operation=operation;self.argument=argument;self.session=None;self.script=None
        self.lock=threading.Lock()
        self.startup_update_hook='mono_runtime_invoke'
        self.last_result=None

    def execute(self):
        import psutil,frida
        with self.lock:
            if Path(psutil.Process(self.pid).exe()).resolve()!=self.executable:raise ValueError('Session client binding mismatch')
            if self.script is None:
                source=SOURCE.replace("utf('ReadOnlySnapshot')","utf('SessionTools')")
                name={'startup_state':'StartupState','concede_menu_step':'ConcedeMenuStep','result_dialog_status':'ResultDialogStatus','open_minion_abilities':'OpenMinionAbilities','enter_constructed':'EnterConstructed','bacon_test_state':'BaconTestState','concede_bacon_test':'ConcedeBaconTest','ensure_bacon_solo':'EnsureBaconSolo','start_bacon_solo':'StartBaconSolo','startup_screen':'StartupScreen','refresh_test_deck_picker':'RefreshTestDeckPicker','ensure_casual':'EnsureCasual','collection_counts':'CollectionCounts','game_info':'GameInfo','start_casual':'StartCasual','continue_end_game':'ContinueEndGame','create_test_deck':'CreateTestDeck','replace_test_deck':'ReplaceTestDeck','deck_picker':'DeckPicker','ensure_wild_ranked':'EnsureWildRanked','ensure_standard_ranked':'EnsureStandardRanked','start_wild_ranked':'StartWildRanked','start_standard_ranked':'StartStandardRanked'}[self.operation]
                source=source.replace("utf('Take'),0",f"utf('{name}'),{0 if self.argument is None else 1}")
                if self.argument is not None:
                    source=source.replace("const value=invoke(take,ptr(0),ptr(0),exception);",
                        "const arg=api('mono_string_new','pointer',['pointer','pointer'])(domain,utf("+json.dumps(self.argument)+"));const args=Memory.alloc(Process.pointerSize);args.writePointer(arg);const value=invoke(take,ptr(0),args,exception);")
                self.session=frida.attach(self.pid)
                try:self.script=load_main_thread_script(self.session,source.replace('DLL_PATH',json.dumps(str(self.dll_path))),self.pid)
                except Exception:
                    self.close();raise
            try:result=self.script.exports_sync.snapshot()
            except Exception as error:
                # A timed-out request has been removed from the JS queue.
                # Keep its healthy transport: login/loading may simply not
                # have reached a native invocation yet. Other RPC failures
                # discard the session and are retried only by the caller.
                if 'ui_main_thread_timeout' not in str(error):self.close()
                raise
            if result.get('game_pid')!=self.pid:raise RuntimeError('Session response client mismatch')
            if result.get('error'):raise RuntimeError(result['error'])
            if result.get('operation')!=self.operation:raise RuntimeError('Session response operation mismatch')
            self.last_result=result
            return result

    def close(self):
        session,self.session=self.session,None;self.script=None
        if session is not None:session.detach()


_bound_info_reader=None


def input_block_message(reason):
    if reason in ('stale_season_dialog','stale_game_dialog'):
        return '弹窗已消失，但炉石仍在阻挡输入。请在本局结束后重启炉石，再开始自动对战。'
    if reason=='season_dialog':
        return '请先在炉石中完成赛季结算，处理完毕后再匹配。'
    return '正在等待炉石弹窗关闭，暂不发送操作。'


def bound_game_info():
    """Read matching state from the bound client, independent of OCR source."""
    global _bound_info_reader
    from get_screen import get_bound_client
    from src.card_catalog import data_root
    client=get_bound_client()
    if client is None:return None
    if not client.is_alive():raise RuntimeError('Bound client changed')
    if _bound_info_reader is None or _bound_info_reader.pid!=client.pid:
        _bound_info_reader=ClientSessionTools(client.pid,client.executable,
            data_root()/'ui/EmberArk.SessionTools.v37.dll','game_info')
    result=_bound_info_reader.execute()
    if not isinstance(result.get('finding_game'),bool):raise RuntimeError('Matching state unavailable')
    return result


_bound_result_reader=None


def continue_bound_result():
    global _bound_result_reader
    from get_screen import get_bound_client
    from src.card_catalog import data_root
    client=get_bound_client()
    if client is None:return None
    if not client.is_alive():raise RuntimeError('Bound client changed')
    if _bound_result_reader is None or _bound_result_reader.pid!=client.pid:
        _bound_result_reader=ClientSessionTools(client.pid,client.executable,
            data_root()/'ui/EmberArk.SessionTools.v37.dll','continue_end_game')
    result=_bound_result_reader.execute()
    import time
    from src.result_progress import ResultProgress
    progress=getattr(_bound_result_reader,'_result_progress',None)
    if progress is None:progress=_bound_result_reader._result_progress=ResultProgress()
    now=time.monotonic();progress.wait_for_rewards(result,now);result.update(progress.observe(result,now))
    try:
        from src.component_packet_store import PacketPublisher
        if result.get('state_changed') or now-getattr(_bound_result_reader,'_last_result_audit_at',-10)>=2:
            PacketPublisher(data_root()/'runtime/end-result-latest.json').publish(dict(at=time.time(),**result))
            _bound_result_reader._last_result_audit_at=now
    except OSError:pass
    if result.get('card_back_close_submitted') is True:
        print('已请求关闭赛季卡背进度页，等待客户端切换页面。',flush=True)
    if result.get('reward_close_submitted') is True:
        print('已通过奖励弹窗正常关闭入口确认奖励，等待结算继续。',flush=True)
    if result.get('dialog_confirm_submitted') is True:
        if result.get('stage')=='passive_result_notice':
            print('已请求关闭结算提示，等待客户端切换页面。',flush=True)
        else:
            print('已确认“对手无法连接”错误弹窗，等待客户端返回结算。',flush=True)
    if result.get('continue_release_submitted') is True:
        if result.get('passive_reward'):
            print('已请求关闭奖励展示页，等待客户端切换页面。',flush=True)
        else:
            print('结算页仍显示“点击继续”，已通过当前页面的继续入口重试一次。',flush=True)
    if result.get('reward_wait_reason')=='reward_continue_unverified' and result.get('stalled') and not getattr(progress,'reward_block_reported',False):
        print('无法确认奖励是否只供展示，已暂停点击，请查看游戏窗口。',flush=True)
        progress.reward_block_reported=True
    elif result.get('state_changed'):
        progress.reward_block_reported=False
    if result.get('stage')=='blocking_dialog' and result.get('state_changed'):
        print('结算弹窗可能需要选择或确认，已暂停点击，请查看游戏窗口。',flush=True)
    manual_choice=result.get('reward_wait_reason')=='manual_reward_choice_required'
    if manual_choice and not getattr(progress,'manual_choice_reported',False):
        print('结算奖励需要手动选择，程序不会代选。',flush=True)
    progress.manual_choice_reported=manual_choice
    if result.get('click_required') is True:
        import click,time
        from get_screen import get_HS_hwnd
        from src.window_geometry import read_window_geometry,WindowUnavailable
        if (result.get('ready') is not True or result.get('game_over') is not True
                or result.get('scene')!='GAMEPLAY' or result.get('stage') not in ('rank_change','end_game')):
            return result
        if click.message_input is None:raise WindowUnavailable('结算继续需要隔离输入')
        geometry=read_window_geometry(get_HS_hwnd());point=result.get('continue_point') or {}
        if (result.get('width'),result.get('height'))!=geometry.size:
            raise WindowUnavailable('结算界面尺寸已变化')
        if point.get('z',0)<=0:raise WindowUnavailable('结算继续区域尚不可见')
        x,y=round(point['x']),round(point['y'])
        if not 0<=x<geometry.size[0] or not 0<=y<geometry.size[1]:
            raise WindowUnavailable('结算继续区域位于窗口外')
        if not progress.can_click(now):return result
        with click.hearthstone_action_session(geometry):
            click.message_input.click(geometry.handle,(x,y),'left')
        progress.submitted(now)
        result['input_submitted']=True
        print('已提交结算页面继续点击，等待当前页面处理。',flush=True)
    return result


_bound_lobby_reader=None

def enter_constructed_lobby():
    global _bound_lobby_reader
    from get_screen import get_bound_client
    from src.card_catalog import data_root
    client=get_bound_client()
    if client is None:raise RuntimeError('未绑定炉石客户端')
    if _bound_lobby_reader is None or _bound_lobby_reader.pid!=client.pid:
        _bound_lobby_reader=ClientSessionTools(client.pid,client.executable,data_root()/'ui/EmberArk.SessionTools.v37.dll','enter_constructed')
    return _bound_lobby_reader.execute()


_bound_skill_reader=None

def open_bound_minion_abilities(source,option_id,skill_card_id):
    global _bound_skill_reader
    from get_screen import get_bound_client
    from src.card_catalog import data_root
    client=get_bound_client()
    if client is None or not client.is_alive():raise RuntimeError('技能页面客户端绑定已失效')
    argument='|'.join((str(source['entity_id']),source['card_id'],str(option_id),skill_card_id))
    if (_bound_skill_reader is None or _bound_skill_reader.pid!=client.pid
            or _bound_skill_reader.argument!=argument):
        if _bound_skill_reader is not None:_bound_skill_reader.close()
        _bound_skill_reader=ClientSessionTools(client.pid,client.executable,
            data_root()/'ui/EmberArk.SessionTools.v37.dll','open_minion_abilities',argument)
    return _bound_skill_reader.execute()


_bound_concede_reader=None

def bound_concede_step(command):
    global _bound_concede_reader
    from get_screen import get_bound_client
    from src.card_catalog import data_root
    from src.component_packet_store import PacketPublisher
    import time
    client=get_bound_client()
    if client is None or not client.is_alive():raise RuntimeError('投降客户端绑定已失效')
    if command not in ('status','prepare','submit','existing_only','dismiss'):raise ValueError('Invalid concede command')
    if (_bound_concede_reader is None or _bound_concede_reader.pid!=client.pid or _bound_concede_reader.argument!=command or _bound_concede_reader.dll_path.name!='EmberArk.SessionTools.v37.dll'):
        if _bound_concede_reader is not None:_bound_concede_reader.close()
        _bound_concede_reader=ClientSessionTools(client.pid,client.executable,data_root()/'ui/EmberArk.SessionTools.v37.dll','concede_menu_step',command)
    result=_bound_concede_reader.execute()
    try:
        packet=dict(at=time.time(),command=command,**result)
        PacketPublisher(data_root()/'runtime/concede-native-latest.json').publish(packet)
        if command!='status':
            with (data_root()/'runtime/concede-native-history.jsonl').open('a',encoding='utf8') as stream:stream.write(json.dumps(packet,ensure_ascii=False)+'\n')
    except OSError:pass
    return result
