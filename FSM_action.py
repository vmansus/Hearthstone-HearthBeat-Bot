import _thread
import os
import random
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace

import keyboard


import click
import get_screen
from manual_controller import (
    ClickExecutor, GlobalHotkeyInput, ManualController,
)
from strategy import StrategyState
from log_state import *
from src.capture.desktop_capture import DesktopCapture
from src.capture.box_window_capture import BoxWindowCapture
from src.window_geometry import WindowUnavailable
from src.flow.mulligan_flow import MulliganFlow, MulliganStatus
from src.flow.recommendation_flow import (
    FlowStepStatus, RecommendationFlow,
)
from src.game_state.recommendation_adapter import adapt_action
from src.ocr.paddle_adapter import PaddleOcrAdapter
from src.ocr.stable_reader import StableRecommendationReader
from src.parser.recommendation_parser import RecommendationParser
from src.recommendation_config import RecommendationConfig
from src.recommendation_models import ActionKind
from src.box_winrate import BoxWinrateMonitor
from src.auto_concede import AutoConcede
from src.match_options import load_match_options
from src.action_readiness import battle_readiness,TurnReadinessGate
from src.safety.recommendation_validator import RecommendationValidator

from datetime import datetime

FSM_state = ""
time_begin = 0.0
game_count = 0
statistics_service = None
win_count = 0
_live_battle_generation = None
quitting_flag = False
# 定时计划 / Web 控制台：置 True 表示“本局对战结束后停止自动化”。
# 对局进行中（换牌/对战/结算）不会立即退出，只有回到非对局状态才停止。
stop_after_current_game = False
shutdown_event = threading.Event()
log_state = LogState()
def _active_log_root():
    from src.box_recommendations import _default_log_root
    return str(_default_log_root())


log_iter = log_iter_func(_active_log_root())
choose_hero_count = 0
manual_controller = ManualController(
    input_func=GlobalHotkeyInput(
        keyboard, shutdown_event=shutdown_event),
    executor=ClickExecutor(click),
)
auto_mulligan_flow = None
recommendation_flow = None
recommendation_config = None
recommendation_capture = None
recommendation_parser = None
recommendation_reader = None
recommendation_validator = None
winrate_capture = None
winrate_monitor = None
winrate_executor = None
winrate_future = None
winrate_future_generation = None
concede_attempted_at = None
start_emote_sent = False
start_emote_ready_at = None
end_emote_sent = False
_match_options = None
_match_options_loaded_at = 0.0
_natural_behavior = None
active_game_generation = -1
mulligan_delay_generation = None
player_turn_delay_key = None
last_automation_diagnostic = None
mulligan_submitted = False
desired_deck_name = ""
pending_deck = None
telegram_enabled = False
_telegram_last = None
_telegram_rate = None


def _panel_signal(packet):
    if telegram_enabled:
        import sys
        send = getattr(sys.stdout, "panel_signal", None)
        if send:
            try:
                send(packet)
            except (OSError, ValueError):
                pass


def _telegram_state(snapshot, state=""):
    global _telegram_last
    if not telegram_enabled:
        return
    generation = log_state.game_generation
    side = "end" if snapshot.is_end else ("me" if snapshot.is_my_turn else "other")
    rate = _telegram_rate[1] if _telegram_rate and _telegram_rate[0] == generation else ""
    packet = f"@hb:{generation}:{snapshot.game_num_turns_in_play}:{side}:{rate}:{state}"
    if packet != _telegram_last:
        _panel_signal(packet)
        _telegram_last = packet


_snapshot_cache_key = None
_snapshot_cache = None
# 调试快照写盘节流：日志每次变化都全量序列化整个 log_state 会拖慢主循环，
# 只在间隔 SNAPSHOT_WRITE_INTERVAL 秒后重新写盘。
SNAPSHOT_WRITE_INTERVAL = 5.0
_last_snapshot_write = 0.0


def _automation_state():
    snapshot = refresh_snapshot()
    if snapshot is None:
        raise RuntimeError("power_log_snapshot_unavailable")
    snapshot.log_revision = log_state.revision
    return snapshot


def _automation_state_with_revision():
    snapshot = _automation_state()
    return snapshot, log_state.revision


def initialize_recommendation_automation():
    """Rebuild per-game flows while reusing expensive OCR components."""
    global auto_mulligan_flow, recommendation_flow
    global recommendation_config, recommendation_capture
    global recommendation_parser, recommendation_reader, mulligan_reader
    global recommendation_validator
    global winrate_capture, winrate_monitor, winrate_executor

    local_model = os.environ.get("HS_RECOMMENDATION_SOURCE") == "hearthmagician"
    if local_model and click.message_input is None:
        raise RuntimeError("local policy requires isolated input")
    if recommendation_config is None:
        recommendation_config = RecommendationConfig()
        from src.decision_sources import create_source
        from src.window_geometry import read_window_geometry
        from src.card_catalog import data_root
        recommendation_parser = RecommendationParser()
        backend = PaddleOcrAdapter()
        provider = create_source(os.environ.get("HS_RECOMMENDATION_SOURCE","ocr"),
            backend=backend,config=recommendation_config,parser=recommendation_parser,
            isolated=click.message_input is not None,read_ui=click.configure_client_ui,
            read_window=lambda:read_window_geometry(get_screen.get_HS_hwnd()),
            state=_automation_state,logs=_active_log_root(),root=data_root())
        recommendation_capture, recommendation_reader = provider.capture, provider.reader
        mulligan_reader = provider.mulligan
        if local_model:
            recommendation_capture.lookup=lambda eid:getattr(log_state.entity_dict.get(eid),"card_id",None)
            recommendation_capture.policy.rate_enabled = lambda: _current_match_options().auto_concede_enabled
            recommendation_capture.rate_consumer = _on_local_rate
            info_print("决策来源：本地 AI · ema1301，低胜率投降使用本地模型估值。")
        elif os.environ.get("HS_RECOMMENDATION_SOURCE")=="component":
            info_print("推荐数据源：盒子组件 JSON 直读（推荐动作不使用 OCR）。")
        recommendation_validator = RecommendationValidator(
            recommendation_config)
        if click.message_input is not None and not local_model:
            if os.environ.get('HS_RECOMMENDATION_SOURCE')=='component':
                from src.component_winrate import ComponentWinrateMonitor
                winrate_capture=None
                winrate_monitor=ComponentWinrateMonitor(os.environ['HS_BOX_COMPONENT_PACKET'],int(os.environ['HS_BOX_GAME_PID']),_active_log_root())
            else:
                backend.load()
                winrate_capture = BoxWindowCapture()
                winrate_monitor = BoxWinrateMonitor(winrate_capture, backend)
            winrate_executor = ThreadPoolExecutor(max_workers=1,
                                                   thread_name_prefix="box-winrate")



    def read_mulligan_action():
        evidence = mulligan_reader.read(
            recommendation_capture.capture,
            recommendation_capture.crop_recommendation)
        action = recommendation_parser.parse(
            evidence, log_state.game_num_turns_in_play, log_state.revision)
        if action.action != ActionKind.MULLIGAN:
            raise RuntimeError("recommendation_is_not_mulligan")
        return action

    auto_mulligan_flow = MulliganFlow(
        click, read_mulligan_action, _automation_state,
        action_context=click.hearthstone_action_session,
        stopped=shutdown_event.is_set)
    recommendation_flow = RecommendationFlow(
        capture=recommendation_capture,
        reader=recommendation_reader,
        parser=recommendation_parser,
        state_supplier=_automation_state_with_revision,
        adapter=adapt_action,
        validator=recommendation_validator,
        controller=manual_controller,
        result_timeout=recommendation_config.result_timeout_seconds,
        action_context=click.hearthstone_action_session,
        stopped=shutdown_event.is_set,
        readiness=TurnReadinessGate(get_screen.player_action_ui_ready,
                                    get_screen.client_animation_ready)
            if click.message_input is not None else None,
    )
    if click.message_input is not None and (local_model or os.environ.get('HS_RECOMMENDATION_SOURCE')=='component'):
        reader=click.configure_client_ui()
        if reader is not None:
            from src.special_action_flow import SpecialActionFlow
            recommendation_flow.special_actions=SpecialActionFlow(reader,click,
                recommendation_capture.window_reader,
                recommendation_capture.path.parent/'special-action-events.jsonl')
            recommendation_flow.readiness=TurnReadinessGate(click.client_action_ui_ready,
                                                           get_screen.client_animation_ready)


def reset_game_session():
    """Clear every match-scoped automation state for a newly created game."""
    global active_game_generation, choose_hero_count
    global mulligan_delay_generation, player_turn_delay_key
    global last_automation_diagnostic, mulligan_submitted
    global _snapshot_cache_key, _snapshot_cache
    global winrate_future, winrate_future_generation
    global concede_attempted_at, start_emote_sent, end_emote_sent
    global start_emote_ready_at
    global winrate_monitor
    initialize_recommendation_automation()
    active_game_generation = log_state.game_generation
    choose_hero_count = 0
    mulligan_delay_generation = None
    player_turn_delay_key = None
    last_automation_diagnostic = None
    mulligan_submitted = False
    _snapshot_cache_key = None
    _snapshot_cache = None
    if winrate_future is not None:
        winrate_future.cancel()
    winrate_future = None
    winrate_future_generation = None
    concede_attempted_at = None
    start_emote_sent = False
    start_emote_ready_at = None
    end_emote_sent = False
    if winrate_capture is not None and recommendation_reader is not None:
        winrate_monitor = BoxWinrateMonitor(
            winrate_capture, recommendation_reader.backend)
    elif winrate_monitor is not None:
        winrate_monitor.reset()
    click.center_mouse()


def init():
    global _live_battle_generation
    _live_battle_generation = None
    global log_state, log_iter, choose_hero_count, active_game_generation
    global mulligan_delay_generation, player_turn_delay_key
    global last_automation_diagnostic, mulligan_submitted
    global _snapshot_cache_key, _snapshot_cache
    global winrate_future, winrate_future_generation
    global concede_attempted_at, start_emote_sent, end_emote_sent
    global start_emote_ready_at

    log_state = LogState()
    log_iter = log_iter_func(_active_log_root())
    choose_hero_count = 0
    active_game_generation = -1
    mulligan_delay_generation = None
    player_turn_delay_key = None
    last_automation_diagnostic = None
    mulligan_submitted = False
    _snapshot_cache_key = None
    _snapshot_cache = None
    winrate_future = None
    winrate_future_generation = None
    concede_attempted_at = None
    start_emote_sent = False
    start_emote_ready_at = None
    end_emote_sent = False
    shutdown_event.clear()
    initialize_recommendation_automation()
    click.center_mouse()


def dismiss_launch_prompt_if_visible():
    """Submit the post-launch 'click to start' prompt using MESSAGE only."""
    if click.message_input is None:
        return False
    # A known live scene must never load OCR just to look for a login prompt.
    from src.client_session_tools import bound_game_info
    try:
        scene = (bound_game_info() or {}).get('scene')
    except Exception as exc:
        _report_automation_diagnostic('startup_scene_unavailable', str(exc))
        return False
    if scene != 'LOGIN':
        return False
    from src.capture.box_window_capture import WindowFrames, read_client_pixels
    from src.capture.desktop_capture import CaptureEnvironmentError

    hwnd = get_screen.get_HS_hwnd()
    if not hwnd:
        return False
    frames = WindowFrames()
    try:
        geometry, pixels = read_client_pixels(frames, hwnd)
        height, width = pixels.shape[:2]
        crop = pixels[round(height * .72):round(height * .91),
                      round(width * .35):round(width * .65), :3]
        evidence = recommendation_reader.backend.recognize(
            crop, "launch_screen", "tap_to_start")
        if not any("点击开始" in "".join(item.text.split())
                   and item.confidence >= .85 for item in evidence.lines):
            return False
        with click.hearthstone_action_session(geometry):
            click.click_client_point(width // 2, round(height * .81))
        info_print("已在绑定的炉石客户端提交启动画面。")
        return True
    except (OSError, WindowUnavailable, CaptureEnvironmentError) as exc:
        warn_print(f"检查启动画面失败：{exc}")
        return False
    finally:
        frames.close()


def mode_menu_visible():
    """Identify the mode picker while Power.log has not begun a match."""
    if click.message_input is None:
        return False
    from src.capture.box_window_capture import WindowFrames, read_client_pixels
    from src.capture.desktop_capture import CaptureEnvironmentError
    from src.ocr.paddle_adapter import OcrUnavailableError

    hwnd = get_screen.get_HS_hwnd()
    if not hwnd:
        return False
    frames = WindowFrames()
    try:
        _, pixels = read_client_pixels(frames, hwnd)
        height, width = pixels.shape[:2]
        crop = pixels[round(height * .15):round(height * .65),
                      round(width * .30):round(width * .70), :3]
        evidence = recommendation_reader.backend.recognize(
            crop, "mode_menu", "game_modes")
        labels = {"".join(item.text.split()) for item in evidence.lines
                  if item.confidence >= .85}
        return len(labels & {"传统对战", "酒馆战棋", "竞技模式", "其他模式"}) >= 2
    except (OSError, WindowUnavailable, CaptureEnvironmentError,
            OcrUnavailableError):
        return False
    finally:
        frames.close()


def update_log_state():
    global active_game_generation
    global _last_snapshot_write
    log_container = next(log_iter)
    if log_container.log_type == LOG_CONTAINER_ERROR:
        return False

    previous_revision = log_state.revision
    for log_line_container in log_container.message_list:
        ok = update_state(log_state, log_line_container)
        # if not ok:
        #     return False

    if log_state.game_generation != active_game_generation:
        reset_game_session()

    if (DEBUG_FILE_WRITE and log_state.revision != previous_revision
            and time.time() - _last_snapshot_write
            >= SNAPSHOT_WRITE_INTERVAL):
        _last_snapshot_write = time.time()
        with open("./log/game_state_snapshot.txt", "w", encoding="utf8") as f:
            f.write(str(log_state))

    # 注意如果Power.log没有更新, 这个函数依然会返回. 应该考虑到game_state只是被初始化
    # 过而没有进一步更新的可能
    if not log_state.snapshot_ready:
        return False

    return True


def refresh_snapshot():
    """Read pending Power.log events and build a fresh manual snapshot."""
    global _snapshot_cache_key, _snapshot_cache
    if not update_log_state() or not log_state.snapshot_ready:
        return None
    cache_key = (log_state.game_generation, log_state.revision)
    if cache_key != _snapshot_cache_key:
        _snapshot_cache = StrategyState(log_state)
        _snapshot_cache_key = cache_key
    return _snapshot_cache


def wait_for_log_update(start_revision=None, timeout=2.0):
    """Wait briefly for evidence that an input changed game state."""
    if start_revision is None:
        start_revision = log_state.revision
    deadline = time.time() + timeout
    while time.time() < deadline:
        if update_log_state() and log_state.revision > start_revision:
            return True
    manual_controller.output("尚未检测到状态变化，请查看游戏后刷新或重试。")
    return False


def wait_until_battle_starts():
    loop_count = 0
    while True:
        if not update_log_state():
            return FSM_ERROR
        if log_state.is_end:
            return FSM_QUITTING_BATTLE
        if log_state.game_num_turns_in_play > 0:
            return FSM_BATTLING
        loop_count += 1
        if loop_count >= 60:
            warn_print("Time out in Choosing Card")
            return FSM_ERROR
        time.sleep(STATE_CHECK_INTERVAL)


def system_exit():
    global quitting_flag

    sys_print(f"一共完成了{game_count}场对战, 赢了{win_count}场")
    print_info_close()

    quitting_flag = True
    shutdown_event.set()
    if threading.current_thread() is threading.main_thread():
        raise SystemExit(0)
    _thread.interrupt_main()


def request_stop_after_game():
    """请求“本局对战结束后停止”。

    对局进行中时不会中断当前操作；当状态机回到非对局状态
    （主菜单/选职业/匹配/炉石未运行等）后自动化线程自动退出。
    """
    global stop_after_current_game
    stop_after_current_game = True
    info_print("已请求：本局对战结束后停止自动化。")
    return True


def request_immediate_stop():
    """Web 模式下的立即停止：只终止自动化线程，不影响服务器主线程。"""
    global quitting_flag
    info_print("收到立即停止指令，正在终止自动化……")
    quitting_flag = True
    shutdown_event.set()
    return True


def print_out():
    global FSM_state
    global time_begin
    global game_count

    # sys_print("Enter State " + str(FSM_state))

    if FSM_state == FSM_LEAVE_HS:
        warn_print("HearthStone not found! Try to go back to HS")

    if FSM_state == FSM_CHOOSING_CARD:
        game_count += 1
        # sys_print("The " + str(game_count) + " game begins")
        time_begin = time.time()

    if FSM_state == FSM_QUITTING_BATTLE:
        # sys_print("The " + str(game_count) + " game ends")
        time_now = time.time()
        if time_begin > 0:
            info_print("The last game last for : {} mins {} secs"
                       .format(int((time_now - time_begin) // 60),
                               int(time_now - time_begin) % 60))

    return


def ChoosingHeroAction():
    global choose_hero_count,desired_deck_name,pending_deck

    if quitting_flag or stop_after_current_game:
        sys.exit(0)

    # A lobby state can survive a fast scene change or an earlier pixel
    # classification. Reconcile before trying to validate a lobby-only mode.
    if click.message_input is not None and get_screen.has_bound_client():
        from src.client_session_tools import bound_game_info
        try:native=bound_game_info() or {}
        except Exception as error:
            _report_automation_diagnostic('chooser_scene_unavailable','选牌阶段读取客户端场景失败：'+str(error))
            time.sleep(.2)
            return FSM_CHOOSING_HERO
        if native.get('scene')=='GAMEPLAY':
            info_print('客户端已进入对局，恢复换牌、对战或结算处理；未重复匹配。')
            return FSM_CHOOSING_CARD
        if native.get('finding_game') is True:return FSM_MATCHING
        if native.get('input_block'):
            from src.client_session_tools import input_block_message
            _report_automation_diagnostic(native['input_block'],'未开始匹配。'+input_block_message(native['input_block']))
            time.sleep(1)
            return FSM_CHOOSING_HERO
        if native.get('scene')=='HUB':return FSM_MAIN_MENU
        if native.get('scene')!='TOURNAMENT':
            _report_automation_diagnostic('chooser_scene_not_ready','当前不是套牌页面，正在重新识别客户端场景。')
            return FSM_ERROR

    from src.card_catalog import data_root
    from src.special_validation_plan import select_validation_deck,ensure_validation_queue
    if not ensure_validation_queue(data_root()/'runtime/special-validation-plan.json'):
        _report_automation_diagnostic('casual_required','尚未确认配置的对战模式，未发起匹配。')
        time.sleep(.2)
        return FSM_CHOOSING_HERO

    print_out()

    # 有时脚本会卡在某个地方, 从而在FSM_Matching
    # 和FSM_CHOOSING_HERO之间反复横跳. 这时候要
    # 重启炉石
    # choose_hero_count会在每一次开始留牌时重置
    choose_hero_count += 1
    if choose_hero_count >= 20:
        choose_hero_count = 0
        _report_automation_diagnostic('chooser_retry_reset', '重新核对休闲模式及卡组后恢复匹配。')

    time.sleep(2)
    if pending_deck is not None:
        desired_deck_name, pending_deck = pending_deck, None
    desired_deck_name=select_validation_deck(data_root()/'runtime/special-validation-plan.json',desired_deck_name)
    if desired_deck_name:
        if click.message_input is None or not get_screen.has_bound_client():
            raise RuntimeError("按名称选牌需要已绑定客户端的 MESSAGE 模式")
        from src.deck_selection import select_bound_deck, DeckSelectionPending

        backend = (recommendation_reader.backend
                   if recommendation_reader is not None else PaddleOcrAdapter())
        try:
            selection = select_bound_deck(desired_deck_name, _active_log_root(), backend)
        except (DeckSelectionPending, RuntimeError) as error:
            choose_hero_count = 0
            _report_automation_diagnostic('deck_selection_pending', f'未发起匹配，等待卡组确认：{error}')
            time.sleep(.3)
            return FSM_CHOOSING_HERO
        _panel_signal("@event:deck")
        info_print(f"已选择卡组：{selection.name} (ID {selection.deck_id})")
        if statistics_service is not None:
            statistics_service.select_deck(selection)
    if not ensure_validation_queue(data_root()/'runtime/special-validation-plan.json'):
        return FSM_CHOOSING_HERO
    if pending_deck is not None:
        return FSM_CHOOSING_HERO
    if os.environ.get("HS_RECOMMENDATION_SOURCE") == "hearthmagician":
        from src.queue_mode import configured_queue_mode
        from src.deck_selection import match_bound_queue, DeckSelectionPending
        mode = configured_queue_mode()
        if mode not in ("standard_ranked", "casual"):
            raise RuntimeError("本地 AI 仅支持标准模式，未发起匹配。")
        if (os.environ.get("HS_LOCAL_SINGLE")=="1" and mode != "casual") or not desired_deck_name:
            raise RuntimeError("local experiment is casual only")
        try:
            recommendation_capture.policy.bind_deck(selection.name, selection.deck_id)
        except ValueError as exc:
            raise RuntimeError("原生引擎无法读取当前套牌，未发起匹配。"+str(exc)) from exc
        if os.environ.get("HS_LOCAL_SINGLE")=="1" and getattr(recommendation_capture, "queued", False):
            raise SystemExit(0)
        try:
            if not match_bound_queue():
                raise RuntimeError("unconfirmed casual queue")
        except DeckSelectionPending as exc:
            print("等待匹配模式确认",exc,flush=True)
            time.sleep(.5)
            return FSM_CHOOSING_HERO
        recommendation_capture.queued=True
        print("已确认匹配模式",configured_queue_mode(),flush=True)
    else:
        click.run_hearthstone_action(click.match_opponent)
    time.sleep(1)
    return FSM_MATCHING


def MatchingAction():
    print_out()
    loop_count = 0

    while True:
        if quitting_flag or stop_after_current_game:
            sys.exit(0)

        time.sleep(STATE_CHECK_INTERVAL+random.random()+random.random()+random.random())

        ok = update_log_state()
        if ok:
            if not log_state.is_end:
                return FSM_CHOOSING_CARD

        # A faded deck chooser remains visible behind the matching popup.
        # Client queue state takes precedence over screenshot classification.
        from src.client_session_tools import bound_game_info
        try:
            queue_info = bound_game_info()
        except Exception as error:
            _report_automation_diagnostic('matching_state_unavailable', '等待读取匹配状态：'+str(error))
            continue
        if (queue_info is not None and queue_info.get('scene')=='GAMEPLAY'
                and log_state.is_end):
            return FSM_QUITTING_BATTLE
        if queue_info is not None and (queue_info.get('finding_game') is True
                                       or queue_info.get('scene') == 'GAMEPLAY'):
            continue

        curr_state = get_screen.get_state()
        if curr_state == FSM_CHOOSING_HERO:
            return FSM_CHOOSING_HERO

        loop_count += 1
        # print("寻找对手计时器")
        # print(loop_count)
        if loop_count >= 60:
            warn_print("Time out in Matching Opponent")
            return FSM_ERROR


def ChoosingCardAction():
    global choose_hero_count, mulligan_delay_generation, mulligan_submitted
    choose_hero_count = 0

    print_out()
    snapshot = refresh_snapshot()

    if snapshot is None:
        _report_automation_diagnostic('mulligan_identity_pending','等待本局玩家身份日志就绪，尚未提交换牌。')
        time.sleep(.1)
        return FSM_CHOOSING_CARD
    if snapshot.is_end:
        return FSM_QUITTING_BATTLE
    if _current_match_options().rank_hold_enabled:
        _tick_match_features(snapshot)
        if concede_attempted_at is not None:
            time.sleep(.2)
            return FSM_CHOOSING_CARD
    if snapshot.game_num_turns_in_play > 0:
        if auto_mulligan_flow is not None and auto_mulligan_flow.pending is not None:
            verified = auto_mulligan_flow.verify_pending(snapshot)
            if verified.status == MulliganStatus.CONFIRMED:
                mulligan_submitted = True
                info_print(f'已确认替换的起手牌离开手牌：{verified.selected_zero_based_slots}' if verified.selected_zero_based_slots else '已确认保留全部起手牌。')
            elif verified.diagnostics=='confirmation_not_observed':
                warn_print('未收到保留全部起手牌的确认，已进入正常回合。')
            else:
                warn_print('换牌未生效：请求替换的卡牌仍在手牌中。')
        return FSM_BATTLING

    # CREATE_GAME increments game_generation.  Bind the ready delay to that
    # generation so every match waits once, including matches after the first.
    while mulligan_delay_generation != log_state.game_generation:
        waiting_generation = log_state.game_generation
        delay = (recommendation_config.mulligan_ready_delay_seconds
                 if auto_mulligan_flow is not None else 2)
        time.sleep(delay)
        mulligan_delay_generation = waiting_generation
        snapshot = refresh_snapshot()
        if snapshot is None:
            time.sleep(.1)
            return FSM_CHOOSING_CARD
        if snapshot.is_end:
            return FSM_QUITTING_BATTLE
        if snapshot.game_num_turns_in_play > 0:
            return FSM_BATTLING

    if auto_mulligan_flow is not None:
        result = auto_mulligan_flow.run()
        if result.status == MulliganStatus.CONFIRMED:
            mulligan_submitted = True
            _panel_signal("@event:mulligan_done")
            origin = "本地模型" if os.environ.get("HS_RECOMMENDATION_SOURCE")=="hearthmagician" else "盒子"
            info_print(f"{origin}换牌动作已提交：{result.selected_zero_based_slots}")
            return wait_until_battle_starts()
        if result.status == MulliganStatus.PENDING:
            from src.client_session_tools import input_block_message
            if (result.diagnostics=='confirmation_not_observed'
                    and auto_mulligan_flow.receipt_in_transit()):
                # Late replacement entities are normal. Keep checking the receipt
                # without sending a failure notification or another confirmation.
                time.sleep(.1)
                return FSM_CHOOSING_CARD
            message = {
                'mulligan_ui_not_ready':'等待起手牌动画结束和确认按钮出现。',
                'waiting_mulligan_recommendation':("等待本地模型换牌决策。" if os.environ.get("HS_RECOMMENDATION_SOURCE")=="hearthmagician" else "等待盒子更新当前换牌推荐。"),
                'waiting_replacement_entities':'等待游戏实际换牌，尚未确认成功。',
                'mulligan_already_submitted':'等待换牌阶段结束。',
                'confirmation_not_observed':'换牌确认未获回执，已停止重复点击，请检查游戏窗口。',
                'mulligan_marks_unavailable':'等待客户端同步起手牌和换牌标记。',
                'mulligan_marks_unconfirmed':'换牌标记与推荐不符，未点击确认，请检查起手牌。',
            }.get(result.diagnostics,input_block_message(result.diagnostics))
            _report_automation_diagnostic(result.diagnostics, message)
            time.sleep(.1)
            return FSM_CHOOSING_CARD
        if local_message := _local_retry_message(result.diagnostics):
            _report_automation_diagnostic("mulligan_"+result.diagnostics, local_message)
        elif result.diagnostics == "CaptureEnvironmentError:recommendation_panel_not_visible":
            manual_controller.output("盒子推荐面板尚未显示，等待刷新后重试换牌。")
        else:
            _report_automation_diagnostic('mulligan_'+result.diagnostics,
                f"换牌推荐暂不可执行，继续重试：{result.diagnostics}")
        time.sleep(.2)
        return FSM_CHOOSING_CARD

    selected = manual_controller.choose_mulligan(snapshot)
    fresh_snapshot = refresh_snapshot()
    if fresh_snapshot is None:
        return FSM_ERROR
    if not manual_controller.mulligan_is_current(snapshot, fresh_snapshot):
        manual_controller.output("留牌状态已经变化，本次选择未点击，请重新确认。")
        if fresh_snapshot.is_end:
            return FSM_QUITTING_BATTLE
        if fresh_snapshot.game_num_turns_in_play > 0:
            return FSM_BATTLING
        return FSM_CHOOSING_CARD
    try:
        with click.hearthstone_action_session():
            try:
                for hand_index in selected:
                    click.replace_starting_card(
                        hand_index, fresh_snapshot.my_hand_card_num)
                click.commit_choose_card()
            except Exception:
                try:
                    click.cancel_click()
                except Exception:
                    pass
                raise
    except Exception as exc:
        manual_controller.output(f"留牌鼠标操作失败：{exc}")
        return FSM_ERROR
    return wait_until_battle_starts()


def run_manual_battle_step():
    snapshot = refresh_snapshot()
    if snapshot is None:
        return FSM_ERROR
    if snapshot.is_end:
        return FSM_QUITTING_BATTLE
    if not snapshot.is_my_turn:
        return None

    manual_controller.output(snapshot.format_for_manual_control())
    action = manual_controller.prompt_turn_action(snapshot)
    action = manual_controller.bind_to_turn(action, snapshot)
    fresh_snapshot = refresh_snapshot()
    if fresh_snapshot is None:
        return FSM_ERROR
    revision_before = log_state.revision
    result = manual_controller.execute(action, fresh_snapshot)
    manual_controller.output(result.message)
    if result.recovery_needed:
        return FSM_ERROR
    if result.executed:
        wait_for_log_update(revision_before)
    return None


def _report_automation_diagnostic(code, message):
    """Report a stable automation state once instead of every loop."""
    global last_automation_diagnostic
    if last_automation_diagnostic == code:
        return
    if code == "end_result_stalled":
        _panel_signal("@event:settlement")
    elif "confirmation_not_observed" in str(code):
        _panel_signal("@event:mulligan")
    manual_controller.output(message)
    last_automation_diagnostic = code


def _current_match_options():
    global _match_options, _match_options_loaded_at
    now = time.monotonic()
    if _match_options is None or now - _match_options_loaded_at >= 1.0:
        _match_options = load_match_options()
        _match_options_loaded_at = now
    return _match_options


def _cancel_natural_menu():
    behavior=_natural_behavior
    if behavior is not None and behavior.phase=='emote':
        try:behavior.cancel()
        except Exception:pass


def _send_configured_emote(name, label):
    if click.message_input is None:
        return
    try:
        _cancel_natural_menu()
        click.run_hearthstone_action(lambda: click.send_emote(name))
        info_print(f"{label}表情动作已提交：{name}")
    except Exception as exc:
        warn_print(f"{label}表情发送失败：{type(exc).__name__}:{exc}")


_auto_concede = AutoConcede()
_concede_receipts = None


_local_rate_sample = None


def _accept_winrate(generation, value, options, source):
    global end_emote_sent, _telegram_rate
    import math
    if generation != log_state.game_generation or not options.auto_concede_enabled:
        return False
    if type(value) not in (float, int) or not 0 <= value <= 100 or not math.isfinite(value):
        value = None
    if telegram_enabled and value is not None:
        _telegram_rate = (generation, round(value))
    if not _auto_concede.observe(value, options.auto_concede_threshold):
        return False
    info_print(f'{source} 胜率连续两次 ≤ {options.auto_concede_threshold}%，开始确认投降菜单（当前 {value:.2f}%）')
    if options.end_emote_enabled and not end_emote_sent:
        end_emote_sent = True
        _send_configured_emote(options.end_emote, '结束')
    return True


def _on_local_rate(state, estimate):
    global _local_rate_sample
    options = _current_match_options()
    generation = state.game_generation
    if state.is_end or generation != log_state.game_generation or not options.auto_concede_enabled:
        return False
    _auto_concede.bind(generation)
    if _auto_concede.requested:
        return _auto_concede.active or _auto_concede.confirmed
    scope = (generation, getattr(state, 'timeline_generation', 0), options.auto_concede_threshold)
    key, value = estimate or (None, None)
    if not _local_rate_sample or _local_rate_sample[0] != scope:
        _auto_concede.observe(None, options.auto_concede_threshold)
    elif key is not None and _local_rate_sample[1] == key:
        return False
    _local_rate_sample = (scope, key)
    return _accept_winrate(generation, value, options, '本地 AI')


def _tick_match_features(snapshot):
    """Observe winrate on every battle tick, on either player's turn."""
    global start_emote_sent, end_emote_sent, start_emote_ready_at
    global winrate_future, winrate_future_generation, concede_attempted_at
    global _concede_receipts

    options = _current_match_options()
    if _auto_concede.generation != log_state.game_generation:
        ui = getattr(click.concede_battle,'_ui',None)
        if ui is not None: ui.opened = False
    _auto_concede.bind(log_state.game_generation)
    if snapshot.is_end:
        concede_attempted_at = None
        if not end_emote_sent:
            end_emote_sent = True
            if options.end_emote_enabled:
                _send_configured_emote(options.end_emote, "结束")
        return
    rank_hold_reason=None
    if options.rank_hold_enabled:
        from src.rank_hold import current_concession
        rank_hold_reason=current_concession()
        if not rank_hold_reason and _auto_concede.reason=='rank_hold' and _auto_concede.requested:
            rank_hold_reason='等待段位保持投降的结算回执'
    elif _auto_concede.reason=='rank_hold':
        _auto_concede.reset();concede_attempted_at=None
    if click.message_input is None or (snapshot.game_num_turns_in_play <= 0 and not rank_hold_reason):
        return
    if rank_hold_reason and not _auto_concede.requested:
        _auto_concede.requested=True;_auto_concede.reason='rank_hold'
        info_print('段位保持：'+rank_hold_reason)
    if not _auto_concede.requested and not _auto_concede.failed and snapshot.is_my_turn:
        from src.box_component_data import BoxComponentCapture
        if isinstance(recommendation_capture, BoxComponentCapture):
            try:
                if (recommendation_capture.missing_gameplay_concession_due()
                        and click.client_action_ui_ready()):
                    _auto_concede.requested = True
                    _auto_concede.reason = 'recommendation_missing'
                    recommendation_capture._clear_feed_recovery()
                    info_print('本局尚无可执行的盒子对战推荐，我方回合持续等待 15 秒；投降后自动续局。')
            except Exception as exc:
                _report_automation_diagnostic('recommendation_coverage_unavailable', str(exc))
    missing_recommendation_reason = _auto_concede.reason == 'recommendation_missing'
    if snapshot.game_num_turns_in_play > 2:
        start_emote_sent = True
    if start_emote_ready_at is None:
        start_emote_ready_at = time.monotonic() + 3.0
    if not start_emote_sent and not rank_hold_reason and time.monotonic() >= start_emote_ready_at:
        start_emote_sent = True
        if options.start_emote_enabled:
            _send_configured_emote(options.start_emote, "开局")
    if not options.auto_concede_enabled and not rank_hold_reason and not missing_recommendation_reason:
        _auto_concede.reset()
        concede_attempted_at = None
        if winrate_future is not None:
            winrate_future.cancel()
            winrate_future = None
            winrate_future_generation = None
        return
    if winrate_monitor is None and not _auto_concede.requested:
        return
    if winrate_future is not None and winrate_future.done():
        completed, generation = winrate_future, winrate_future_generation
        winrate_future = None
        winrate_future_generation = None
        try:
            value = completed.result()
        except Exception as exc:
            _report_automation_diagnostic('winrate_read_failed', f'AI胜率暂不可读：{type(exc).__name__}:{exc}')
            value = None
        _accept_winrate(generation, value, options, '盒子 AI')

    if _auto_concede.requested:
        try:
            if _concede_receipts is None:
                from src.concede_receipt import ConcedeReceipt
                _concede_receipts = ConcedeReceipt(_active_log_root())
            receipt = _concede_receipts.poll()
            if _auto_concede.receipt_match_key is None:
                _auto_concede.receipt_match_key = receipt.match_key
            if (receipt.complete or (_auto_concede.receipt_match_key is not None
                                     and receipt.match_key != _auto_concede.receipt_match_key)):
                if not _auto_concede.confirmed:
                    info_print('已收到对局结束日志，停止投降输入，等待结算动画完成。')
                _auto_concede.confirmed = True
        except OSError as exc:
            _report_automation_diagnostic('concede_receipt_unavailable','暂未读到投降结束回执：'+str(exc))
    if _auto_concede.active:
        _cancel_natural_menu()
        def submit():
            try:
                return click.run_hearthstone_action(lambda: click.concede_battle(
                    recommendation_reader.backend,allow_open=not _auto_concede.submitted))
            except Exception as exc:
                warn_print(f'投降菜单未确认，尚未提交：{type(exc).__name__}:{exc}')
                return False
        result = _auto_concede.step(submit)
        if result == 'submitted':
            info_print(f'已点击识别到的认输按钮（第 {_auto_concede.attempts} 次），等待对局结束日志确认')
        elif result == 'deferred':
            _report_automation_diagnostic('concede_menu_temporarily_unavailable',
                '投降菜单暂不可用，将在客户端恢复后重试；不等待我方回合。')
        elif result == 'menu_unconfirmed':
            warn_print('未找到可确认的认输按钮，尚未提交投降')
        elif result == 'failed':
            if rank_hold_reason:
                warn_print('段位保持投降失败，停止自动任务，请手动接管当前对局。')
                request_immediate_stop()
                return
            warn_print('投降未获游戏确认，已停止重复提交，恢复正常对战；本局不再自动重试投降')
            ui = getattr(click.concede_battle,'_ui',None)
            if ui is not None:
                try:
                    click.run_hearthstone_action(lambda: ui.dismiss(get_screen.get_HS_hwnd(),click.click_client_point))
                except Exception as exc:
                    warn_print('关闭投降菜单失败：'+str(exc))
    concede_attempted_at = 0.0 if (_auto_concede.active or _auto_concede.confirmed) else None
    if (winrate_monitor is not None and options.auto_concede_enabled and not _auto_concede.requested and winrate_future is None
            and time.monotonic() >= winrate_monitor.next_read_at):
        winrate_future = winrate_executor.submit(winrate_monitor.sample)
        winrate_future_generation = log_state.game_generation


def _tick_natural_behavior(snapshot):
    global _natural_behavior
    options=_current_match_options()
    inputs=click.message_input
    if inputs is not None and getattr(inputs,'is_isolated',False) is True:
        inputs.natural_timing=options.natural_enabled and options.natural_timing
    if not options.natural_enabled and _natural_behavior is None:return
    try:
        if _natural_behavior is None:
            if click.ui_reader is None or getattr(inputs,'is_isolated',False) is not True:return
            from src.natural_behavior import NaturalBehavior
            _natural_behavior=NaturalBehavior(click.ui_reader,inputs,
                lambda:click.read_window_geometry(get_screen.get_HS_hwnd()))
        flow=recommendation_flow
        busy=(concede_attempted_at is not None or shutdown_event.is_set()
              or (flow is not None and (getattr(flow,'pending_result',None) is not None
                  or getattr(flow,'pending_suboption',None) is not None
                  or getattr(flow,'pending_attack',None) is not None
                  or (getattr(flow,'special_actions',None) is not None and flow.special_actions.pending is not None))))
        _natural_behavior.safe_tick(snapshot,options,busy=busy)
    except Exception:
        # An optional feature must never turn a usable game into an FSM error.
        if inputs is not None:inputs.natural_timing=False


def _local_retry_message(diagnostic):
    if os.environ.get("HS_RECOMMENDATION_SOURCE") != "hearthmagician":
        return None
    return {
        "local_hand_sync": "等待手牌位置和客户端同步，尚未提交动作。",
        "local_model_error": "本地 AI 决策失败，正在重试，请查看模型错误详情。",
    }.get(diagnostic.removeprefix("BoxDataUnavailable:"))


def run_automatic_battle_step():
    """Observe opponent turns; execute one newly validated player action."""
    global player_turn_delay_key, last_automation_diagnostic, _live_battle_generation

    bound_client=get_screen.get_bound_client()
    if bound_client is not None and not bound_client.is_alive():
        _report_automation_diagnostic('bound_client_exited','绑定的炉石客户端已退出，等待恢复绑定；未向其他客户端发送输入。')
        time.sleep(.5)
        return None
    if click.message_input is not None:
        from src.client_session_tools import bound_game_info
        try:native=bound_game_info()
        except Exception as error:
            _report_automation_diagnostic('native_scene_pending','等待客户端场景状态：'+str(error))
            return None
        if native is not None and native.get('scene')!='GAMEPLAY':
            _report_automation_diagnostic('not_in_match','客户端尚未进入对局，返回菜单流程。')
            return FSM_ERROR
    snapshot = refresh_snapshot()
    if snapshot is None:
        _report_automation_diagnostic(
            "power_log_unavailable", "Power.log 暂不可用，继续重试。")
        return None
    if not snapshot.is_end:
        _live_battle_generation = getattr(snapshot,'game_generation',None)
        if click.message_input is not None and native and native.get('input_block') in ('stale_season_dialog','stale_game_dialog'):
            from src.client_session_tools import input_block_message
            _report_automation_diagnostic(native['input_block'],input_block_message(native['input_block']))
            time.sleep(.5)
            return None
    if (snapshot.is_end or not snapshot.is_my_turn) and os.environ.get("HS_RECOMMENDATION_SOURCE") == "hearthmagician":
        if recommendation_capture is not None:
            recommendation_capture.observe_frame(snapshot)
    _tick_match_features(snapshot)
    _tick_natural_behavior(snapshot)
    if telegram_enabled and (snapshot.is_end or not snapshot.is_my_turn):
        _telegram_state(snapshot)
    if snapshot.is_end:
        return FSM_QUITTING_BATTLE
    if concede_attempted_at is not None:
        return None
    if not snapshot.is_my_turn:
        if recommendation_flow is not None:recommendation_flow.observe_opponent_turn(snapshot)
        _report_automation_diagnostic("opponent_turn", "等待对手操作。")
        return None
    if recommendation_flow is None:
        return run_manual_battle_step()

    result = recommendation_flow.run_player_turn_step()
    if telegram_enabled:
        blocked = result.diagnostics in ("component_transport_disconnected", "component_transport_blocked", "waiting_recommendation_update", "waiting_box_option")
        _telegram_state(snapshot, "flow" if blocked else ("retry" if result.status == FlowStepStatus.RETRY else ""))
    if result.status == FlowStepStatus.RETRY:
        if local_message := _local_retry_message(result.diagnostics):
            message = local_message
        elif result.diagnostics == "discover_choice_still_open":
            message = "发现选择仍在，准备重新点击。"
        else:
            message = (
                "当前推荐暂不可执行，继续重试："
                f"{result.diagnostics}")
        _report_automation_diagnostic(
            f"retry:{result.diagnostics}", message)
    elif result.status == FlowStepStatus.OBSERVE:
        observe_messages = {
            "opponent_turn": "等待对手操作。",
            "input_guard_waiting": "等待操作目标同步，尚未发送点击。",
            "waiting_recommendation_update": "等待盒子更新推荐。",
            "stale_mulligan_recommendation": "等待盒子刷新对局推荐。",
            "mulligan_not_finished": "等待换牌阶段完成。",
            "game_animation_or_transition": "等待游戏进入我方行动阶段。",
            "player_action_ui_not_ready": "等待我方回合按钮可用。",
            "waiting_result": "等待游戏确认上一动作。",
            "waiting_attack_selection": "等待攻击者选中及合法目标就绪，尚未重复点击。",
            "attack_input_unconfirmed": "攻击点击次数已达本阶段上限，继续观察客户端确认，不重复点选攻击者。",
            "attack_selection_conflict": "当前选中对象与推荐攻击者不同，等待状态同步。",
            "attack_client_changed": "攻击期间客户端窗口已变化，未继续发送旧操作。",
            "waiting_box_option": "等待盒子更新当前可操作选项。",
            "component_transport_disconnected": "盒子采集连接已断开，正在重新连接；尚未提交出牌。",
            "component_transport_blocked": "盒子采集自动重连已暂停，请查看上方错误原因；尚未提交出牌。",
            "component_source_not_ready": "推荐卡牌身份或位置尚未与游戏同步，等待客户端完成更新。",
            "client_animation_pending": "等待游戏完成当前动画任务，尚未提交下一动作。",
        }
        if os.environ.get("HS_RECOMMENDATION_SOURCE") == "hearthmagician":
            observe_messages.update(waiting_box_option="等待客户端同步可操作选项。",
                                    waiting_recommendation_update="等待客户端确认局面变化。",
                                    stale_mulligan_recommendation="等待换牌阶段结束。")
        message = observe_messages.get(
            result.diagnostics,
            f"自动流程观察中：{result.diagnostics}")
        _report_automation_diagnostic(
            f"observe:{result.diagnostics}", message)
    else:
        last_automation_diagnostic = None
    return None


def Battling():
    global win_count

    print_out()
    while True:
        if quitting_flag:
            sys.exit(0)
        next_state = run_automatic_battle_step()
        if next_state == FSM_QUITTING_BATTLE:
            if _live_battle_generation != log_state.game_generation:
                info_print('检测到上一局已结束，继续处理结算界面。')
                return next_state
            if log_state.my_entity.query_tag("PLAYSTATE") == "WON":
                win_count += 1
                info_print("你赢得了这场对战")
            else:
                info_print("你输了")
            return next_state
        if next_state == FSM_ERROR:
            return next_state
        time.sleep(0.2)


def QuittingBattle():
    print_out()

    snapshot = refresh_snapshot()
    if snapshot is not None:
        _tick_match_features(snapshot)
        if not snapshot.is_end:
            return FSM_CHOOSING_CARD if snapshot.game_num_turns_in_play<=0 else FSM_BATTLING

    time.sleep(5)

    loop_count = 0
    unavailable_since = None
    while True:
        if quitting_flag or stop_after_current_game:
            sys.exit(0)

        current=refresh_snapshot()
        if current is not None and not current.is_end:
            return FSM_CHOOSING_CARD if current.game_num_turns_in_play<=0 else FSM_BATTLING
        from src.client_session_tools import continue_bound_result
        try:
            end_result=continue_bound_result()
        except Exception as error:
            if unavailable_since is None:unavailable_since=time.monotonic()
            if time.monotonic()-unavailable_since>=90:
                _report_automation_diagnostic('end_screen_unavailable_timeout','结算状态连续90秒无法读取，停止当前自动任务。')
                sys.exit(1)
                return FSM_ERROR
            _report_automation_diagnostic('end_screen_unavailable','等待结算界面状态：'+str(error))
            time.sleep(.5)
            continue
        unavailable_since = None
        if end_result is not None:
            if end_result.get('stage')=='stale_game_dialog':
                _report_automation_diagnostic('stale_game_dialog','对局已结束，炉石残留弹窗仍在阻挡输入。已停止自动续局，请重启炉石后再开始。')
                sys.exit(0)
                return FSM_ERROR
            if end_result.get('scene')=='FATAL_ERROR' or end_result.get('result_timed_out'):
                reason=('客户端明确处于断线页面' if end_result.get('scene')=='FATAL_ERROR' else
                    '结算页面90秒未推进（阶段：%s；奖励状态：%s）'%(end_result.get('stage') or '未知',end_result.get('reward_wait_reason') or str(end_result.get('panels') or {})))
                _report_automation_diagnostic('end_result_unrecoverable',reason+'，停止当前自动任务；诊断：runtime/end-result-latest.json。')
                sys.exit(1)
                return FSM_ERROR
            if end_result.get('stalled'):
                _report_automation_diagnostic('end_result_stalled','结算页面尚未推进，已记录当前页面状态，不再重复提交同一点击。')
            if end_result.get('reward_pending'):
                time.sleep(.5)
                continue
            if end_result.get('scene') in ('TOURNAMENT','HUB'):
                if statistics_service is not None:statistics_service.refresh_account_after_rewards()
                return FSM_CHOOSING_HERO if end_result.get('scene')=='TOURNAMENT' else FSM_MAIN_MENU
            time.sleep(1)
            continue

        state = get_screen.get_state()
        if state in [FSM_CHOOSING_HERO, FSM_LEAVE_HS]:
            return state
        click.run_hearthstone_action(lambda: (
            click.cancel_click(),
            click.test_click(),
            click.commit_error_report(),
        ))

        loop_count += 1
        if loop_count >= 15:
            return FSM_ERROR

        time.sleep(STATE_CHECK_INTERVAL+random.random()+random.random()+random.random())


def GoBackHSAction():
    global FSM_state

    print_out()
    if get_screen.has_bound_client():
        info_print("绑定的炉石客户端已关闭，停止本次自动对战。")
        sys.exit(1)
    time.sleep(3)

    while not get_screen.test_hs_available():
        if quitting_flag or stop_after_current_game:
            sys.exit(0)
        click.enter_HS()
        time.sleep(10)

    # 有时候炉石进程会直接重写Power.log, 这时应该重新创建文件操作句柄
    init()

    return FSM_WAIT_MAIN_MENU


def MainMenuAction():
    print_out()

    time.sleep(3)

    while True:
        if quitting_flag or stop_after_current_game:
            sys.exit(0)

        entry=click.run_hearthstone_action(click.enter_battle_mode)
        if isinstance(entry,dict) and entry.get('input_block'):
            from src.client_session_tools import input_block_message
            _report_automation_diagnostic(entry['input_block'],input_block_message(entry['input_block']))
            time.sleep(1)
            continue
        time.sleep(5)

        state = get_screen.get_state()

        # 重新连接对战之类的
        if state == FSM_BATTLING:
            ok = update_log_state()
            if ok and log_state.available:
                return FSM_BATTLING
        if state == FSM_CHOOSING_HERO:
            return FSM_CHOOSING_HERO


def WaitMainMenu():
    print_out()
    wait_main_menu_count = 0
    while get_screen.get_state() != FSM_MAIN_MENU:
        click.run_hearthstone_action(click.enter_battle_mode)
        time.sleep(5)
        wait_main_menu_count += 1
        if wait_main_menu_count >= 5:
            break
    return FSM_MAIN_MENU


def HandleErrorAction():
    print_out()

    if not get_screen.test_hs_available():
        return FSM_LEAVE_HS
    if click.message_input is not None:
        from src.client_session_tools import bound_game_info
        try:
            native = bound_game_info()
        except Exception as exc:
            _report_automation_diagnostic('error_native_state_unavailable',str(exc))
            time.sleep(STATE_CHECK_INTERVAL)
            return FSM_ERROR
        if native is not None:
            if native.get('scene') == 'TOURNAMENT':
                return FSM_MATCHING if native.get('finding_game') else FSM_CHOOSING_HERO
            if native.get('scene') == 'HUB':return FSM_MAIN_MENU
            if native.get('scene') != 'GAMEPLAY':
                time.sleep(STATE_CHECK_INTERVAL)
                return FSM_ERROR
    manual_controller.output("状态暂不可确认，等待后重新检测。")
    time.sleep(STATE_CHECK_INTERVAL)
    state = get_screen.get_state()
    known_states = {
        FSM_LEAVE_HS, FSM_MAIN_MENU, FSM_CHOOSING_HERO, FSM_MATCHING,
        FSM_CHOOSING_CARD, FSM_BATTLING, FSM_QUITTING_BATTLE,
        FSM_WAIT_MAIN_MENU,
    }
    return state if state in known_states else FSM_ERROR


def FSM_dispatch(next_state):
    from frida import RPCException
    dispatch_dict = {
        FSM_LEAVE_HS: GoBackHSAction,
        FSM_MAIN_MENU: MainMenuAction,
        FSM_CHOOSING_HERO: ChoosingHeroAction,
        FSM_MATCHING: MatchingAction,
        FSM_CHOOSING_CARD: ChoosingCardAction,
        FSM_BATTLING: Battling,
        FSM_ERROR: HandleErrorAction,
        FSM_QUITTING_BATTLE: QuittingBattle,
        FSM_WAIT_MAIN_MENU: WaitMainMenu,
    }

    debug_print(f"当前状态为：+{next_state}")
    if next_state not in dispatch_dict:
        error_print("Unknown state!")
        return FSM_ERROR
    try:
        return dispatch_dict[next_state]()
    except WindowUnavailable as exc:
        _report_automation_diagnostic("window_unavailable", str(exc))
        return FSM_ERROR
    except RPCException as exc:
        if 'ui_main_thread_timeout' not in str(exc):
            raise
        # A timed-out request may already have reached the client. Re-enter
        # state detection before any further action instead of replaying it.
        _report_automation_diagnostic('client_main_thread_timeout',
            '客户端响应超时，正在重新核对当前界面及匹配状态；尚未重复提交操作。')
        time.sleep(.3)
        return FSM_ERROR


def AutoHS_automata(stop_after_requeue=False, stop_after_mulligan=False,
                   fresh_game_test=False):
    global FSM_state, quitting_flag
    finished_for_test = False
    next_mulligan_for_test = False
    target_match_started = not fresh_game_test
    timer = None
    if stop_after_mulligan or stop_after_requeue:
        timer = threading.Timer(240 if stop_after_mulligan else 5400,
                                request_immediate_stop)
        timer.daemon = True
        timer.start()

    if get_screen.test_hs_available() and click.message_input is None:
        hs_hwnd = get_screen.get_HS_hwnd()
        get_screen.move_window_foreground(hs_hwnd)
        time.sleep(0.5+random.random())

    # 出现这些状态时对局一定不在进行中，满足“打完本局再停止”的条件
    between_game_states = (
        FSM_MAIN_MENU, FSM_CHOOSING_HERO, FSM_MATCHING,
        FSM_WAIT_MAIN_MENU, FSM_LEAVE_HS, "",
    )

    try:
      while 1:
        if quitting_flag:
            sys.exit(0)
        if stop_after_current_game and FSM_state in between_game_states:
            info_print("已到计划停止时间，本局对战已经结束，自动化停止。")
            quitting_flag = True
            shutdown_event.set()
            sys.exit(0)
        if FSM_state == "":
            if dismiss_launch_prompt_if_visible():
                time.sleep(2)
                continue
            candidate_state = get_screen.get_state()
            if candidate_state == FSM_BATTLING and click.message_input is not None:
                from power_log import find_latest_power_log
                if find_latest_power_log(_active_log_root()) is None:
                    if mode_menu_visible():
                        candidate_state = FSM_MAIN_MENU
                    else:
                        time.sleep(1)
                        continue
            FSM_state = candidate_state
            if FSM_state == FSM_BATTLING:
                try:
                    from src.game_state.displayed_match import DisplayedMatchReader
                    from pathlib import Path
                    current_match = DisplayedMatchReader(Path(_active_log_root()), None).snapshot()
                    if current_match.phase == "mulligan":
                        FSM_state = FSM_CHOOSING_CARD
                except Exception:
                    pass
        if (os.environ.get("HS_RECOMMENDATION_SOURCE") == "hearthmagician"
                and os.environ.get("HS_LOCAL_SINGLE")=="1"
                and FSM_state in (FSM_CHOOSING_CARD, FSM_BATTLING)
                and not stop_after_current_game):
            if not getattr(recommendation_capture, "queued", False):
                raise SystemExit("refusing existing match")
            request_stop_after_game()
        previous_state = FSM_state
        FSM_state = FSM_dispatch(FSM_state)
        if stop_after_mulligan and mulligan_submitted and FSM_state == FSM_BATTLING:
            info_print("实测：已提交盒子换牌动作并进入对战阶段。")
            return
        if stop_after_requeue:
            if (target_match_started and previous_state == FSM_QUITTING_BATTLE
                    and FSM_state == FSM_CHOOSING_HERO):
                finished_for_test = True
            if previous_state == FSM_MATCHING and FSM_state == FSM_CHOOSING_CARD:
                if not target_match_started:
                    target_match_started = True
                elif finished_for_test:
                    next_mulligan_for_test = True
            if (next_mulligan_for_test and previous_state == FSM_CHOOSING_CARD
                    and FSM_state == FSM_BATTLING):
                outcome = ("已提交盒子换牌动作" if mulligan_submitted
                           else "换牌动作未提交")
                info_print(f"实测：上一局结束并自动续局；{outcome}。")
                shutdown_event.set()
                return
    finally:
        if timer is not None:
            timer.cancel()





if __name__ == "__main__":
    keyboard.add_hotkey("ctrl+q", system_exit)

    init()
