"""Independent single-player Battlegrounds loop using the bound virtual input."""
import json
import os
from pathlib import Path
import time

from src.battlegrounds import (BattlegroundsUnavailable, PendingAction, ZONES,
                               can_act, resolve_card, validate_packet, station_adjustments)


def visible_point(point, ui):
    if (not isinstance(point, dict) or point.get('z', 0) <= 0
            or not 0 <= point.get('x', -1) < ui['width']
            or not 0 <= point.get('y', -1) < ui['height']):
        raise BattlegroundsUnavailable('live_point_unavailable')
    return round(point['x']), round(point['y'])


def click_hero_entity(reader,entity,move,press):
    ui=reader.snapshot(0);bg=ui.get('battlegrounds') or {}
    heroes=[c for c in bg.get('heroes',[]) if c.get('entity_id')==entity]
    if len(heroes)!=1 or heroes[0].get('locked')!=0:raise BattlegroundsUnavailable('hero_identity_changed')
    hero=heroes[0];base=hero.get('point') or {}
    for dx,dy in ((0,0),(0,-.03),(0,.03),(-.02,0),(.02,0)):
        point=dict(base,x=base.get('x',-999)+dx*ui['height'],y=base.get('y',-999)+dy*ui['height'])
        point=visible_point(point,ui);move(point)
        now=reader.snapshot(0);hit=now.get('input_diagnostics') or {}
        current=next((c for c in (now.get('battlegrounds') or {}).get('heroes',[]) if c.get('entity_id')==entity),None)
        if current and current.get('actor_instance') and hit.get('raycast_actor_instance')==current['actor_instance']:
            press(*point);return
    raise BattlegroundsUnavailable('hero_raycast_not_on_recommended_actor')


class RecruitController:
    """One in-flight input sequence; no repeated purchases on receipt timeout."""
    def __init__(self, click_card, click_point, drag, notify=print):
        self.click_card, self.click_point, self.drag = click_card, click_point, drag
        self.notify = notify
        self.pending = None
        self.action = None
        self.stage = None
        self.started = 0
        self.completed = set()

    def _point(self, control, ui):
        if not control or control.get('active') is not True:
            raise BattlegroundsUnavailable('control_not_active')
        if control.get('input_enabled') is False:raise BattlegroundsUnavailable('control_input_not_enabled')
        if control.get('entity_input_enabled') is False:raise BattlegroundsUnavailable('control_entity_input_not_enabled')
        if control.get('card_id') and control.get('entity_id'):
            self.click_card(control['entity_id']);return
        self.click_point(*visible_point(control.get('point'), ui))

    def _legal(self, card, ui):
        if card.get('input_enabled') is False or card.get('entity_input_enabled') is False:
            raise BattlegroundsUnavailable('source_input_not_ready')
        if not any(o.get('entity_id') == card['entity_id'] and o.get('error') == 'NONE'
                   for o in ui.get('options', [])):
            raise BattlegroundsUnavailable('source_not_in_legal_options')

    def _end_recruit(self,ui):
        # In ordinary Battlegrounds, recruit ends on the server timer. The
        # constructed EndTurnButton can say "waiting" throughout recruit.
        legal=any(o.get('type')=='END_TURN' and o.get('error')=='NONE' for o in ui.get('options',[]))
        if legal and ui.get('end_turn_ready') is True:
            self._point(ui.get('end_turn'),ui)
        return 'await_combat'

    def _zone(self, reference, ui):
        zone = ZONES.get(reference.get('zoneName'))
        if zone is None:raise BattlegroundsUnavailable('target_zone_missing')
        cards = (ui['battlegrounds'].get('shop', []) if zone == 'shop' else ui.get(zone, []))
        return resolve_card(reference, cards)

    def tick(self, ui, action=None, sequence=None, now=None):
        now = time.monotonic() if now is None else now
        bg = ui.get('battlegrounds') or {}
        if self.pending:
            if bg.get('single') is not True:raise BattlegroundsUnavailable('not_single_battlegrounds')
            receipt = self.pending.receipt(ui)
            if receipt:
                self.notify('战棋操作已确认：' + self.pending.name + ' / ' + receipt)
                self.completed.add(self.pending.sequence)
                self.pending = None
                return receipt
            limit=300 if self.stage=='await_combat' else (120 if self.stage=='verify' else 30) if self.pending.name=='hero_select' else 8
            if now - self.started > limit:
                raise BattlegroundsUnavailable('action_receipt_timeout:' + self.pending.name)
            if not can_act(ui):return None
            self._continue(ui)
            return None
        if action is None or sequence in self.completed or not can_act(ui):return None
        name = action['actionName']
        if (ui.get('choice') or {}).get('shown') and name != 'choice':
            raise BattlegroundsUnavailable('pending_choice_requires_recommendation')
        adjustments = action.get('preAdjustPosition') or []
        if adjustments:
            move = adjustments[0]
            board = sorted(ui.get('board', []), key=lambda c:c.get('position', 0))
            source = resolve_card(move.get('who'), board)
            destination = move.get('moveTo')
            if type(destination) is not int or not 1 <= destination <= len(board):
                raise BattlegroundsUnavailable('invalid_board_move_position')
            order = [c['entity_id'] for c in board]
            old = order.index(source['entity_id'])
            order.pop(old);order.insert(destination-1,source['entity_id'])
            if order == [c['entity_id'] for c in board]:
                return self.tick(ui,dict(action,preAdjustPosition=adjustments[1:]),sequence,now)
            # Use the current projected gap, never a fixed screen resolution.
            target = board[destination-1]
            a,b = visible_point(source.get('point'),ui),visible_point(target.get('point'),ui)
            gaps = [abs(board[i]['point']['x']-board[i-1]['point']['x']) for i in range(1,len(board))]
            gap=min(gaps) if gaps else 0
            if gap <= 0:raise BattlegroundsUnavailable('board_spacing_unavailable')
            end=dict(target['point'],x=target['point']['x']+(.3 if destination-1>old else -.3)*gap)
            self.drag(a,visible_point(end,ui))
            self.pending=PendingAction(sequence,'reorder',ui,source['entity_id'])
            self.action=dict(action,preAdjustPosition=adjustments[1:])
            self.stage='reorder';self.desired_order=order;self.started=now
            return
        source = None
        stage = 'verify'
        if bg['phase'] == 'hero_select':
            if name != 'choice' or bg.get('hero_intro') is not False:return None
            source = resolve_card(action.get('card'), bg.get('heroes', []))
            point=visible_point(source.get('point'),ui)
            overlapping=[c for c in bg.get('heroes',[]) if c.get('active') is True and c.get('entity_id')!=source['entity_id']
                         and c.get('point') and abs(c['point'].get('x',-999)-point[0])<2 and abs(c['point'].get('y',-999)-point[1])<2]
            if overlapping:raise BattlegroundsUnavailable('hero_display_positions_not_ready')
            if source.get('locked') != 0:raise BattlegroundsUnavailable('hero_locked_or_unknown')
            self.click_card(source['entity_id'])
            name, stage = 'hero_select', 'hero_confirm'
        elif name in ('buy', 'buy_special', 'sell'):
            source = resolve_card(action.get('card'), bg.get('shop', []) if name.startswith('buy') else ui.get('board', []))
            self._legal(source, ui)
            visible_point(source.get('point'),ui)
            self.click_card(source['entity_id']);stage='move_target'
        elif name in ('refresh', 'upgrade'):
            source = bg.get(name)
            if not source:raise BattlegroundsUnavailable('tavern_control_missing:' + name)
            self._legal(source, ui);self._point(source, ui)
        elif name in ('buddy_meter', 'dark_gift'):
            candidates=[c for c in bg.get('controls',[]) if (c.get('slot')==5 if name=='dark_gift'
                else (c.get('buy_buddy') or c.get('buy_buddy_2') or 0)>0)]
            if len(candidates)!=1:raise BattlegroundsUnavailable('tavern_control_identity_unavailable:'+name)
            source=candidates[0];self._legal(source,ui);self._point(source,ui)
        elif name in ('freeze', 'unfreeze', 'end_turn'):
            desired = name == 'freeze'
            if name != 'end_turn' and (not bg.get('shop') or bg.get('frozen') != desired):
                source = bg.get('freeze')
                if not source:raise BattlegroundsUnavailable('freeze_control_missing')
                self._legal(source, ui);self._point(source, ui);stage = 'freeze_then_end'
            else:
                stage=self._end_recruit(ui)
        elif name == 'choice':
            choice = ui.get('choice') or {}
            if choice.get('shown') is not True:return None
            cards = [dict(c, position=c.get('choice_index')) for c in choice.get('cards', [])]
            reference=action.get('card') or {}
            if not reference.get('cardId'):raise BattlegroundsUnavailable('card_identity_missing')
            if reference.get('position') is None:
                matches=[c for c in cards if c.get('card_id')==reference.get('cardId') and c.get('active') is True]
                if len(matches)!=1:raise BattlegroundsUnavailable('choice_identity_ambiguous_or_missing')
                source=matches[0]
            else:source = resolve_card(reference, cards)
            if source.get('choice_ready') is not True:return None
            visible_point(source.get('point'),ui)
            self.click_card(source['entity_id']);stage = 'choice_confirm'
        elif name in ('play', 'special', 'activate', 'hero_skill'):
            source = ui.get('power') if name == 'hero_skill' else resolve_card(action.get('card'), ui.get('hand', []) if name in ('play', 'special') else ui.get('board', []))
            if not source:raise BattlegroundsUnavailable('power_missing')
            if name == 'hero_skill' and (action.get('card') or {}).get('cardId') != source.get('card_id'):
                raise BattlegroundsUnavailable('power_identity_changed')
            self._legal(source, ui)
            if source.get('zone') == 'HAND':
                self.click_card(source['entity_id'])
                stage='interaction' if source.get('card_type') in ('SPELL','BATTLEGROUND_SPELL') and action.get('target') else 'play_drop'
            else:self.click_card(source['entity_id'])
            if stage != 'play_drop':stage = 'interaction'
        else:
            raise BattlegroundsUnavailable('native_control_unverified:' + name)
        self.pending = PendingAction(sequence, name, ui, source.get('entity_id') if source else None)
        self.action, self.stage, self.started = action, stage, now
        self.notify('战棋操作已发送，等待客户端确认：' + name)

    def _continue(self, ui):
        bg = ui['battlegrounds']
        if self.stage == 'move_target':
            if (ui.get('held_card') or {}).get('entity_id')!=self.pending.source:return
            role='TB_BaconShop_DragBuy' if self.pending.name.startswith('buy') else 'TB_BaconShop_DragSell'
            legal={o.get('entity_id') for o in ui.get('options',[]) if o.get('error')=='NONE' and self.pending.source in o.get('targets',[])}
            targets=[c for c in bg.get('move_targets',[]) if str(c.get('card_id','')).startswith(role)
                     and c.get('entity_id') in legal and c.get('active') is True and c.get('collider_enabled') is not False]
            if len(targets)!=1:return
            self.click_point(*visible_point(targets[0].get('point'),ui));self.stage='verify'
        elif self.stage == 'play_drop':
            if (ui.get('held_card') or {}).get('entity_id')!=self.pending.source:return
            self.click_point(*visible_point(bg.get('board_drop'),ui));self.stage='interaction'
        elif self.stage == 'reorder':
            actual=[c['entity_id'] for c in sorted(ui.get('board',[]),key=lambda c:c.get('position',0))]
            if actual!=self.desired_order:return
            sequence,action=self.pending.sequence,self.action
            self.pending=None
            self.tick(ui,action,sequence)
        elif self.stage == 'hero_confirm':
            if bg.get('tentative_hero_id') != self.pending.source:return
            if bg.get('confirmed_hero_id') == self.pending.source:self.stage='verify';return
            if (bg.get('hero_confirm') or {}).get('active') is not True:return
            self._point(bg.get('hero_confirm'), ui);self.stage = 'verify'
        elif self.stage == 'freeze_then_end':
            if bg.get('frozen') != (self.pending.name == 'freeze'):return
            self.stage=self._end_recruit(ui)
        elif self.stage == 'choice_confirm':
            choice = ui.get('choice') or {}
            if (choice.get('confirm') or {}).get('active') is True and self.pending.source in choice.get('local_selected_ids', []):
                self._point(choice['confirm'], ui)
                self.stage = 'verify'
        elif self.stage == 'interaction':
            choice = ui.get('choice') or {}
            sub = self.action.get('subOption')
            if choice.get('shown') and sub:
                matches = [c for c in choice.get('cards', []) if c.get('card_id') == sub.get('cardId') and c.get('choice_ready') is True]
                if len(matches) != 1:raise BattlegroundsUnavailable('suboption_identity_unavailable')
                self.click_card(matches[0]['entity_id']);self.action = dict(self.action, subOption=None)
                return
            if ui.get('target_mode') is True or ui.get('pending_choice_target') is True:
                if not self.action.get('target'):raise BattlegroundsUnavailable('recommended_target_missing')
                target = self._zone(self.action['target'], ui)
                if target.get('target_legal') is not True:return
                self.click_card(target['entity_id']);self.stage = 'interaction_ack'
                return
            if self.action.get('target'):return
            self.stage = 'interaction_ack'
        elif self.stage == 'interaction_ack':
            if ui.get('target_mode') or (ui.get('choice') or {}).get('shown'):return
            if ui.get('option_id') == self.pending.before.get('option_id'):return
            if self.pending.name in ('play', 'special') and any(c['entity_id'] == self.pending.source for c in ui.get('hand', [])):return
            self.completed.add(self.pending.sequence)
            self.notify('战棋输入序列已获客户端选项更新确认：' + self.pending.name)
            self.pending = None


def run():
    import click
    import FSM_action as fsm
    from get_screen import get_bound_client, get_HS_hwnd
    from src.card_catalog import data_root
    from src.client_session_tools import ClientSessionTools, continue_bound_result
    from src.component_packet_store import read_packet
    from src.game_state.displayed_match import DisplayedMatchReader
    from src.window_geometry import read_window_geometry
    if not getattr(click.message_input, 'is_isolated', False):
        raise RuntimeError('酒馆战棋需要 isolated_client 后台输入，不支持物理鼠标')
    client = get_bound_client()
    reader = click.configure_client_ui()
    if reader is None:raise RuntimeError('酒馆战棋界面读取组件缺失')
    dll = data_root()/'ui/EmberArk.SessionTools.v30.dll'
    tools = {op:ClientSessionTools(client.pid,client.executable,dll,op) for op in ('game_info','ensure_bacon_solo','start_bacon_solo')}
    packets = Path(os.environ['HS_BOX_COMPONENT_PACKET'])
    stations = packets.with_name(packets.stem+'-battlegrounds_stations.json')
    packets = packets.with_name(packets.stem+'-battlegrounds_actions.json')
    matches = DisplayedMatchReader(Path(client.executable).parent/'Logs')
    def click_card(entity):
        ui = reader.snapshot(0)
        bg = ui.get('battlegrounds') or {}
        heroes = [c for c in bg.get('heroes', []) if c['entity_id'] == entity]
        if heroes:
            click_hero_entity(reader,entity,lambda p:click.message_input.move(get_HS_hwnd(),p),click.click_client_point)
        else:click.click_live_entity(entity)
    controller = RecruitController(click_card, click.click_client_point,
        lambda a,b:click.message_input.drag(get_HS_hwnd(),a,b))
    instance = None;entered_at = time.time()-120;phase_entered_at=time.time();last_phase=None
    played = False;last_status = '';last_status_at = 0;next_queue = 0
    last_menu = None;read_failure_since=None;last_ui_signature=None
    from src.component_packet_store import PacketPublisher
    ui_audit=PacketPublisher(packets.with_name(packets.stem+'-ui.json'))
    print('酒馆战棋单人测试模式：按盒子通讯推荐操作，战斗阶段等待；不会使用构筑卡组。',flush=True)
    try:
        while not fsm.shutdown_event.is_set() and not fsm.quitting_flag:
            try:
                info = tools['game_info'].execute()
                if info.get('scene') != 'GAMEPLAY':
                    read_failure_since=None
                    if fsm.stop_after_current_game:return
                    if info.get('finding_game') is True:
                        fsm.shutdown_event.wait(.3);continue
                    if time.monotonic() >= next_queue:
                        next_queue=time.monotonic()+2
                        menu=tools['ensure_bacon_solo'].execute()
                        diagnostic=json.dumps(menu,sort_keys=True)
                        if diagnostic!=last_menu:
                            print('酒馆大厅状态：'+diagnostic,flush=True);last_menu=diagnostic
                        if menu.get('confirmed') is True:
                            submitted=tools['start_bacon_solo'].execute()
                            print('酒馆匹配请求：'+json.dumps(submitted,sort_keys=True),flush=True)
                    fsm.shutdown_event.wait(.25);continue
                ui = reader.snapshot(.05);bg = ui.get('battlegrounds') or {};read_failure_since=None
                signature=(bg.get('instance'),bg.get('phase'),ui.get('option_id'),
                    (bg.get('selected_hero') or {}).get('entity_id'),bg.get('tentative_hero_id'),bg.get('confirmed_hero_id'),(ui.get('held_card') or {}).get('entity_id'),
                    bg.get('response_ready'),len(bg.get('heroes',[])),(bg.get('hero_confirm') or {}).get('active'),
                    (ui.get('choice') or {}).get('id'),(ui.get('choice') or {}).get('shown'),
                    tuple((c.get('entity_id'),c.get('choice_ready'),round((c.get('point') or {}).get('x',0)),round((c.get('point') or {}).get('y',0))) for c in (ui.get('choice') or {}).get('cards',[])),
                    tuple((c.get('entity_id'),round((c.get('point') or {}).get('x',0)),round((c.get('point') or {}).get('y',0)),c.get('alternate_actor_found')) for c in bg.get('heroes',[])))
                if signature!=last_ui_signature:
                    ui_audit.publish(dict(at=time.time(),game_pid=client.pid,ui=ui));last_ui_signature=signature
                if bg.get('single') is not True:raise BattlegroundsUnavailable('not_single_battlegrounds')
                if instance != bg.get('instance'):
                    instance=bg.get('instance');played=True
                    controller=RecruitController(click_card,click.click_client_point,lambda a,b:click.message_input.drag(get_HS_hwnd(),a,b))
                    if ui.get('held_card') and ui.get('target_mode') is not True and not (ui.get('choice') or {}).get('shown'):
                        point=visible_point(bg.get('board_drop'),ui)
                        click.message_input.click(get_HS_hwnd(),point,'right')
                        print('已取消上次未提交的拿牌状态，重新读取当前推荐。',flush=True)
                        fsm.shutdown_event.wait(.15);continue
                if bg.get('phase')!=last_phase:
                    last_phase=bg.get('phase');phase_entered_at=time.time()
                if bg.get('game_over') is True:
                    continue_bound_result();fsm.shutdown_event.wait(.3);continue
                with click.hearthstone_action_session(read_window_geometry(get_HS_hwnd())):
                    if controller.pending:
                        controller.tick(ui)
                    elif can_act(ui):
                        match=matches.snapshot(identity_only=True)
                        packet=read_packet(packets)
                        action=validate_packet(packet,game_pid=client.pid,match_id=match.match_id,
                            session_id=match.session_id,now=time.time(),entered_at=entered_at,
                            option_id=ui.get('option_id'),choice_id=(ui.get('choice') or {}).get('id') or None)
                        if action['actionName'] in ('end_turn','freeze','unfreeze') and stations.is_file():
                            station=read_packet(stations);stamp=station.get('received_at',0)
                            if (station.get('channel')=='battlegrounds_stations' and station.get('game_pid')==client.pid
                                    and station.get('match_id')==match.match_id and str(station.get('session_id','')).partition(':')[0]==match.session_id.partition(':')[0]
                                    and phase_entered_at<=stamp<=time.time()):
                                action=dict(action,preAdjustPosition=station_adjustments(station.get('payload') or {},ui.get('board',[])))
                        controller.tick(ui,action,packet['sequence'])
                    elif bg.get('phase') in ('hero_select','recruit') and time.monotonic()-last_status_at>5:
                        print('等待客户端允许战棋输入：'+str(bg.get('response_mode'))+' / blocked='+str(bg.get('response_blocked')),flush=True)
                        last_status_at=time.monotonic()
                fsm.shutdown_event.wait(.12)
            except BattlegroundsUnavailable as exc:
                status=str(exc)
                if status.startswith('action_receipt_timeout:'):
                    # An uncertain buy/refresh must never be replayed automatically.
                    print('酒馆战棋暂停：'+status+'；请检查客户端，未重复提交。',flush=True)
                    if controller.pending:
                        PacketPublisher(packets.with_name(packets.stem+'-unconfirmed.json')).publish(dict(at=time.time(),action=controller.action,stage=controller.stage,before=controller.pending.before,latest=ui))
                    return 3
                if status!=last_status or time.monotonic()-last_status_at>5:
                    print('酒馆战棋等待：'+status,flush=True);last_status=status;last_status_at=time.monotonic()
                fsm.shutdown_event.wait(.25)
            except (OSError, json.JSONDecodeError) as exc:
                if time.monotonic()-last_status_at>5:
                    print('酒馆战棋等待推荐数据：'+type(exc).__name__,flush=True);last_status_at=time.monotonic()
                fsm.shutdown_event.wait(.25)
            except Exception as exc:
                from src.client_ui_reader import ClientUiUnavailable
                transient=any(token in str(exc) for token in ('ui_main_thread_timeout','access violation accessing 0x0','ui_read_invoke_failed','hub_scene_unavailable','NullReferenceException','MissingReferenceException'))
                if not transient or (controller.pending is not None and not isinstance(exc,ClientUiUnavailable)):raise
                if read_failure_since is None:read_failure_since=time.monotonic()
                if time.monotonic()-read_failure_since>20:raise
                # A managed initialization error leaves the read-only script healthy.
                # Keep it attached; reconnect only after an actual transport failure.
                if 'ui_transport:' in str(exc) or 'ui_main_thread_timeout' in str(exc):reader.close()
                if time.monotonic()-read_failure_since<.1 and '\n' in str(exc):
                    print('战棋首次读取异常详情：'+str(exc),flush=True)
                print('酒馆界面尚在初始化，重新建立只读查询：'+str(exc).splitlines()[0],flush=True)
                fsm.shutdown_event.wait(.3)
    finally:
        for tool in tools.values():tool.close()
