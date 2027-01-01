import win32gui
import win32api
import win32con
import pywintypes
import time
from pynput.mouse import Button, Controller
import random
from contextlib import contextmanager
from contextvars import ContextVar

from constants.constants import *
from print_info import *
from get_screen import *


from src.window_geometry import (
    WindowUnavailable, physical_coordinates, read_window_geometry,
)


action_geometry = ContextVar("action_geometry", default=None)
message_input = None
ui_reader = None


def configure_message_input(native_dir):
    global message_input
    import os
    if os.environ.get('HS_INPUT_BACKEND')=='isolated_client':
        from src.isolated_input import IsolatedClientInput
        from src.card_catalog import data_root
        client=get_bound_client()
        if client is None or not client.is_alive():raise WindowUnavailable('虚拟输入需要绑定有效客户端')
        message_input=IsolatedClientInput(client,data_root()/'ui/EmberArk.InputBridge.v5.dll')
        message_input._request('status')
        return
    from src.native_message_input import NativeMessageInput
    message_input = NativeMessageInput(native_dir)


def configure_client_ui(dll_path=None):
    global ui_reader
    import psutil,win32process
    from pathlib import Path
    from src.card_catalog import data_root
    from src.client_ui_reader import ClientUiReader
    hwnd=get_HS_hwnd();pid=win32process.GetWindowThreadProcessId(hwnd)[1]
    if ui_reader is not None and ui_reader.pid==pid:return ui_reader
    if ui_reader is not None:ui_reader.close()
    dll=Path(dll_path) if dll_path else data_root()/'ui'/'EmberArk.UiRead.v062.dll'
    if not dll.is_file():return None
    ui_reader=ClientUiReader(pid,psutil.Process(pid).exe(),dll)
    return ui_reader


def client_action_ui_ready():
    if ui_reader is None:return player_action_ui_ready()
    ui=ui_reader.snapshot(.1)
    return (ui.get('is_my_turn') is True and ui.get('input_enabled') is True
            and ui.get('end_turn_ready') is True and ui.get('option_id') is not None)


def open_live_minion_abilities(source,option_id,skill_card_id):
    from src.client_session_tools import open_bound_minion_abilities
    return open_bound_minion_abilities(source,option_id,skill_card_id)


def click_live_entity(entity_id,hover_check=True):
    """Press only a current entity, using native popup hits for choice actors."""
    observations=[];expected_choice=None
    def not_sent(message):
        error=WindowUnavailable(message);error.input_sent=False
        error.entity_id=entity_id;error.hit_observations=list(observations)
        return error
    if ui_reader is None or message_input is None:raise not_sent('实时实体点击需要隔离输入与只读界面查询')
    def choice_key(ui):
        c=ui.get('choice') or {}
        return (c.get('shown'),c.get('suboption'),c.get('id'),c.get('source'),(c.get('parent') or {}).get('entity_id'))
    def presented(ui):
        c=ui.get('choice') or {}
        return c.get('shown') is True and any(v.get('entity_id')==entity_id for v in c.get('cards',[]))
    def locate(ui):
        if expected_choice is not None and choice_key(ui)!=expected_choice:raise not_sent('选牌界面已变化，未发送旧选项点击')
        cards=list(ui.get('board',[]))+list(ui.get('enemy_board',[]))+list(ui.get('hand',[]))+[
            c for c in (ui.get('hero'),ui.get('enemy_hero'),ui.get('power')) if c]
        cards+=list((ui.get('battlegrounds') or {}).get('controls',[]))
        if presented(ui):cards=(ui.get('choice') or {})['cards']
        matches=[c for c in cards if c.get('entity_id')==entity_id]
        if len(matches)!=1:raise not_sent('目标实体已变化或不在可见区域')
        return matches[0]
    def hit(ui,card):
        diag=ui.get('input_diagnostics') or {}
        if not ui.get('moused_entity_id') and diag.get('card_raycast') is True and diag.get('raycast_entity_id')==entity_id:
            return True
        if presented(ui) and card.get('choice_ready') is True:
            diag=ui.get('input_diagnostics') or {}
            wanted=card.get('actor_instance');actual=diag.get('raycast_actor_instance')
            if diag.get('raycast_entity_id')==entity_id:return True
            if wanted is not None and actual is not None:return actual==wanted
            if diag.get('card_raycast') is False:return False
        return ui.get('moused_entity_id')==entity_id
    hwnd=get_HS_hwnd();geometry=read_window_geometry(hwnd)
    expected=action_geometry.get()
    if expected is not None and expected!=geometry:raise not_sent('实体点击前窗口已变化')
    ui=ui_reader.snapshot(0);card=locate(ui)
    location=card.get('card_type')=='LOCATION' and card in ui.get('board',[])
    original_option=ui.get('option_id')
    if presented(ui):expected_choice=choice_key(ui)
    if hover_check and card.get('zone')=='HAND' and card.get('hand_hit_point'):
        offsets=((0,0),(0,-.06),(-.03,-.04),(.03,-.04),(-.05,-.03),(0,-.1))
    elif hover_check and card.get('zone')=='HAND':
        offsets=((0,-.06),(-.03,-.04),(.03,-.04),(-.05,-.03),(0,-.1),(0,0))
    elif location and hover_check:
        # Newly played locations can slide into place after input is enabled.
        # Track the current center before trying nearby points, without clicking.
        offsets=((0,0),(0,0),(0,0),(0,-.018),(-.018,0),(.018,0),(0,.018))
    else:offsets=((0,0),(-.018,0),(.018,0),(0,-.018),(0,.018)) if hover_check else ((0,0),)
    for dx,dy in offsets:
        point=card.get('point') or {}
        hp=card.get('hit_point') if presented(ui) else card.get('hand_hit_point') if card.get('zone')=='HAND' else None
        if hp and hp.get('z',0)>0 and 0<=hp.get('x',-1)<geometry.size[0] and 0<=hp.get('y',-1)<geometry.size[1]:point=hp
        if card.get('active') is False or point.get('z',0)<=0:raise not_sent('目标实体尚不可见')
        x=round(point['x']+dx*ui['height']);y=round(point['y']+dy*ui['height'])
        if not (0<=x<geometry.size[0] and 0<=y<geometry.size[1]):continue
        if (ui['width'],ui['height'])!=geometry.size or read_window_geometry(hwnd)!=geometry:raise not_sent('实体点击过程中窗口已变化')
        if hover_check:
            message_input.move(hwnd,(x,y))
            ui=ui_reader.snapshot(0);card=locate(ui)
            if not hit(ui,card):ui=ui_reader.snapshot(0);card=locate(ui)
            if location:
                if (ui.get('option_id')!=original_option or ui.get('is_my_turn') is False
                        or ui.get('input_enabled') is False or card not in ui.get('board',[])
                        or card.get('active') is False or card.get('card_type')!='LOCATION'):
                    raise not_sent('地标可操作状态已变化，未发送点击')
                center=card.get('point') or {}
                if (not hit(ui,card) or center.get('z',0)<=0 or
                        abs(center['x']-point['x'])>geometry.size[1]*.008 or
                        abs(center['y']-point['y'])>geometry.size[1]*.008):
                    time.sleep(.025)
                    continue
            observations.append(dict(point=[x,y],moused=ui.get('moused_entity_id'),actor=(ui.get('input_diagnostics') or {}).get('raycast_actor_instance'),raycast_entity=(ui.get('input_diagnostics') or {}).get('raycast_entity_id'),input_mouse=ui.get('input_mouse')))
            if not hit(ui,card):continue
        if read_window_geometry(hwnd)!=geometry:raise not_sent('实体点击确认时窗口已变化')
        message_input.click(hwnd,(x,y),'left')
        return
    raise not_sent(f'虚拟鼠标未命中目标实体 {entity_id}，未发送点击')


def rand_sleep(interval):
    if message_input is not None and interval <= OPERATE_INTERVAL:
        time.sleep(0.025)
        return
    base_time = interval * 0.75
    rand_time = interval * 0.5 * random.random()  # avg = 0.25 * interval
    time.sleep(base_time + rand_time)


def center_mouse(mouse=None):
    """Park in the game client if its neutral point is visible."""
    if message_input is not None:
        return
    with physical_coordinates():
        hwnd = get_HS_hwnd()
        if not hwnd or win32gui.GetForegroundWindow() != hwnd:
            return
        try:
            geometry = read_window_geometry(hwnd)
        except WindowUnavailable:
            return
        point = geometry.screen_point(480, 540)
        if point_targets_hearthstone(*point, hwnd):
            (mouse or Controller()).position = point


@contextmanager
def hearthstone_action_session(expected_geometry=None):
    """Keep all clicks in one action bound to the same window geometry."""
    active_geometry = action_geometry.get()
    if active_geometry is not None:
        if expected_geometry is not None and expected_geometry != active_geometry:
            raise WindowUnavailable("炉石传说窗口位置、大小或缩放已变化")
        yield
        return
    geometry = expected_geometry or read_window_geometry(get_HS_hwnd())
    token = action_geometry.set(geometry)
    try:
        yield
    finally:
        action_geometry.reset(token)
        time.sleep(0.02 if message_input is not None else 0.1)
        center_mouse()


def run_hearthstone_action(action):
    with hearthstone_action_session():
        return action()


def _send_physical_click(mouse, point, button, check_target):
    check_target()
    mouse.position = point
    rand_sleep(0.1)
    check_target()
    actual = mouse.position
    if actual != point:
        raise WindowUnavailable(f"鼠标未到达目标位置 {point}，当前坐标为 {actual}")
    mouse.press(button)
    try:
        rand_sleep(0.1)
    finally:
        mouse.release(button)


def click_button(x, y, button, require_hearthstone=True):
    with physical_coordinates():
        hwnd = get_HS_hwnd() if require_hearthstone else get_battlenet_hwnd()
        geometry = read_window_geometry(hwnd)
        if require_hearthstone:
            expected = action_geometry.get()
            if expected is not None and geometry != expected:
                raise WindowUnavailable("炉石传说窗口位置、大小或缩放已变化")
            if message_input is not None:
                if read_window_geometry(hwnd) != geometry:
                    raise WindowUnavailable("炉石传说窗口位置、大小或缩放已变化")
                message_input.click(
                    hwnd, geometry.client_point(x, y),
                    "left" if button == Button.left else "right")
                return
            point = geometry.screen_point(x, y)
        else:
            if message_input is not None:
                raise WindowUnavailable("MESSAGE 模式不操作战网窗口")
            point = (x, y)

        def check(point_to_check, *, allow_box=False):
            if read_window_geometry(hwnd) != geometry:
                raise WindowUnavailable("窗口位置、大小或缩放已变化")
            foreground = win32gui.GetForegroundWindow()
            if foreground != hwnd and not (
                    allow_box and is_allowed_hearthstone_foreground(hwnd, foreground)):
                raise WindowUnavailable("目标窗口不在前台，等待窗口可用")
            if not point_targets_hearthstone(*point_to_check, hwnd):
                raise WindowUnavailable(f"点击位置 {point_to_check} 被遮挡或超出窗口")

        mouse = Controller()
        if require_hearthstone and win32gui.GetForegroundWindow() != hwnd:
            # Unity may consume a click on its inactive window to activate it.
            activation = geometry.screen_point(1800, 500)
            _send_physical_click(
                mouse, activation, Button.right,
                lambda: check(activation, allow_box=True))
            rand_sleep(0.25)
        _send_physical_click(mouse, point, button, lambda: check(point))


def click_client_point(x, y):
    """MESSAGE-only click at a verified game client pixel coordinate."""
    if message_input is None:
        raise WindowUnavailable("此操作需要 MESSAGE 输入")
    hwnd = get_HS_hwnd()
    geometry = read_window_geometry(hwnd)
    expected = action_geometry.get()
    if expected is not None and geometry != expected:
        raise WindowUnavailable("炉石传说窗口位置、大小或缩放已变化")
    width, height = geometry.size
    if not 0 <= x < width or not 0 <= y < height:
        raise WindowUnavailable("点击坐标超出炉石客户区")
    message_input.click(hwnd, (int(x), int(y)), "left")


def left_click(x, y, require_hearthstone=True):
    x += random.randint(-2, 3)
    y += random.randint(-2, 3)
    click_button(x, y, Button.left, require_hearthstone)


def right_click(x, y, require_hearthstone=True):
    click_button(x, y, Button.right, require_hearthstone)


def choose_my_board_entity(entity_index, entity_num):
    rand_sleep(OPERATE_INTERVAL)
    x = 960 - (entity_num - 1) * 70 + entity_index * 140
    y = 600
    left_click(x, y)


def choose_my_minion(mine_index, mine_num):
    choose_my_board_entity(mine_index, mine_num)


def choose_my_hero():
    rand_sleep(OPERATE_INTERVAL)
    left_click(960, 850)


def choose_opponent_minion(oppo_index, oppo_num):
    rand_sleep(OPERATE_INTERVAL)
    x = 960 - (oppo_num - 1) * 70 + oppo_index * 140
    y = 400
    left_click(x, y)


def choose_oppo_hero():
    rand_sleep(OPERATE_INTERVAL)
    left_click(960, 200)


def cancel_click():
    rand_sleep(TINY_OPERATE_INTERVAL)
    right_click(1700, 400)


def test_click():
    rand_sleep(TINY_OPERATE_INTERVAL)
    left_click(1700, 400)


HAND_CARD_X = [
    [],  # 0
    [885],  # 1
    [820, 980],  # 2
    [750, 890, 1040],  # 3
    [690, 820, 970, 1130],  # 4
    [680, 780, 890, 1010, 1130],  # 5
    [660, 750, 840, 930, 1020, 1110],  # 6
    [660, 733, 810, 885, 965, 1040, 1120],  # 7
    [650, 720, 785, 855, 925, 995, 1060, 1130],  # 8
    [650, 710, 765, 825, 880, 950, 1010, 1070, 1140],  # 9
    [647, 700, 750, 800, 860, 910, 970, 1020, 1070, 1120]  # 10
]


def choose_card(card_index, card_num):
    if message_input is not None and ui_reader is not None:
        current=ui_reader.snapshot(0);hand=current.get('hand',[])
        cards=[c for c in hand if c.get('position')==card_index+1]
        if len(hand)!=card_num or len(cards)!=1:
            error=WindowUnavailable('手牌数量或位置已变化，未点击旧位置')
            error.input_sent=False
            raise error
        identity=cards[0]['entity_id']
        if (current.get('held_card') or {}).get('entity_id')!=identity:
            click_live_entity(identity)
        return
    rand_sleep(OPERATE_INTERVAL)

    assert 0 <= card_index < card_num <= 10
    # x = START[card_num] + 65 + STEP[card_num] * card_index
    x = HAND_CARD_X[card_num][card_index]

    y = 1000
    left_click(x, y)


def drag_card_to_deck(card_index,card_num):
    """Use the isolated MESSAGE channel; never fall back to the real cursor."""
    if message_input is None:raise WindowUnavailable('牌库拖动需要 MESSAGE 输入')
    if not 0<=card_index<card_num<=10:raise WindowUnavailable('无效的拖动手牌位置')
    hwnd=get_HS_hwnd()
    geometry=read_window_geometry(hwnd)
    expected=action_geometry.get()
    if expected is not None and geometry!=expected:
        raise WindowUnavailable('拖动前窗口尺寸或缩放已变化')
    message_input.drag(hwnd,geometry.client_point(HAND_CARD_X[card_num][card_index],1000),
                       geometry.client_point(1650,760))


DISCOVER_CARD_X = {
    1: (960,),
    2: (760, 1160),
    3: (560, 960, 1360),
    4: (420, 780, 1140, 1500),
}


def choose_discover_card(choice_index, choice_count):
    """Click the chosen card in the current game client."""
    if ui_reader is not None and message_input is not None:
        ui=ui_reader.snapshot(0);choice=ui.get('choice') or {};cards=choice.get('cards',[])
        if not choice.get('shown') or len(cards)!=choice_count or not 0<=choice_index<len(cards):
            raise WindowUnavailable('选择界面数量或索引已变化')
        selected=cards[choice_index];point=selected.get('point') or {}
        if selected.get('active') is False or point.get('z',0)<=0:
            raise WindowUnavailable('选择选项尚不可交互')
        click_client_point(round(point['x']),round(point['y']))
        return
    if choice_count not in DISCOVER_CARD_X:raise WindowUnavailable('动态选项布局需要原生界面查询')
    positions = DISCOVER_CARD_X[choice_count]
    assert 0 <= choice_index < len(positions)
    rand_sleep(OPERATE_INTERVAL)
    y = 540 if choice_count == 1 else 500
    left_click(positions[choice_index], y)


STARTING_CARD_X = {
    3: [600, 960, 1320],
    5: [600, 850, 1100, 1350],
}


def replace_starting_card(card_index, hand_card_num):
    assert hand_card_num in STARTING_CARD_X
    assert card_index < len(STARTING_CARD_X[hand_card_num])

    rand_sleep(OPERATE_INTERVAL)
    left_click(STARTING_CARD_X[hand_card_num][card_index], 500)


def mulligan_status():
    if message_input is None:
        return None
    from src.client_session_tools import bound_game_info
    return bound_game_info() or {}


def mulligan_ui_ready():
    if message_input is None:
        return True
    import get_screen
    from src.capture.box_window_capture import read_client_pixels
    from src.mulligan_ui import confirm_button_visible
    frames=get_screen._background_frames
    if frames is None:
        return False
    try:
        geometry,pixels=read_client_pixels(frames,get_HS_hwnd())
        return confirm_button_visible(pixels,geometry)
    except Exception:
        return False


def click_middle():
    rand_sleep(OPERATE_INTERVAL)
    left_click(960, 500)


def click_setting():
    rand_sleep(OPERATE_INTERVAL)
    left_click(1880, 1050)


def choose_and_use_spell(card_index, card_num):
    choose_card(card_index, card_num)
    click_middle()


# 第[i]个随从左边那个空隙记为第[i]个gap
def put_minion(gap_index, minion_num):
    rand_sleep(OPERATE_INTERVAL)

    if minion_num >= 7:
        warn_print(f"Try to put a minion but there has already been {minion_num} minions")

    x = 960 - (minion_num - 1) * 70 + 140 * gap_index - 70
    y = 600
    left_click(x, y)


def put_enemy_minion(gap_index,entity_num):
    if not 0<=gap_index<=entity_num<7:raise WindowUnavailable('无效的敌方放置位置')
    left_click(960-(entity_num-1)*70+140*gap_index-70,400)


def match_opponent():
    from src.deck_selection import match_bound_queue, DeckSelectionPending
    try:
        if match_bound_queue():return
    except DeckSelectionPending:
        return
    # 一些奇怪的错误提示
    commit_error_report()
    rand_sleep(OPERATE_INTERVAL)
    left_click(1400, 900)


def enter_battle_mode():
    if message_input is not None:
        from src.client_session_tools import enter_constructed_lobby
        return enter_constructed_lobby()
    # 一些奇怪的错误提示
    commit_error_report()
    rand_sleep(OPERATE_INTERVAL)
    left_click(950, 320)


def commit_choose_card():
    rand_sleep(OPERATE_INTERVAL)
    left_click(960, 850)


def end_turn():
    rand_sleep(OPERATE_INTERVAL)
    left_click(1550, 500)


def commit_error_report():
    # 一些奇怪的错误提示
    left_click(1100, 820)
    # 如果已断线, 点这里时取消
    left_click(960, 650)


def emoj(target=None):
    emoj_list = [(800, 880), (800, 780), (800, 680), (1150, 680), (1150, 780)]
    right_click(960, 830)
    rand_sleep(OPERATE_INTERVAL)

    if target is None:
        x, y = emoj_list[random.randint(1, 4)]
    else:
        x, y = emoj_list[target]
    left_click(x, y)
    rand_sleep(OPERATE_INTERVAL)


# Coordinates correspond to Hearthstone-Script GameUtil's six GameRect emotes.
# All actions pass through click_button, which uses MESSAGE input when enabled.
EMOTE_POINTS = {
    "hello": (710, 861),
    "thanks": (710, 683),
    "well_played": (705, 772),
    "wow": (1160, 686),
    "oops": (1226, 773),
    "threaten": (1220, 865),
}


def send_emote(name):
    if name not in EMOTE_POINTS:
        raise ValueError(f"Unsupported emote: {name}")
    right_click(960, 830)
    rand_sleep(OPERATE_INTERVAL)
    left_click(*EMOTE_POINTS[name])


def concede_battle(backend=None, *, allow_open=True):
    """Click a positively identified concession button, never a guessed slot."""
    if message_input is None:
        raise WindowUnavailable("自动投降需要 MESSAGE 输入")
    if getattr(message_input,'is_isolated',False) is True:
        from src.concede_ui import NativeConcedeUi
        from src.client_session_tools import bound_concede_step
        ui=getattr(concede_battle,'_ui',None)
        if not isinstance(ui,NativeConcedeUi):
            if ui is not None:ui.close()
            ui=concede_battle._ui=NativeConcedeUi(bound_concede_step)
        return ui.submit(get_HS_hwnd(),None,cancel_click,allow_open=allow_open)
    if backend is None:
        raise WindowUnavailable('缺少投降菜单识别器，尚未提交投降')
    from src.concede_ui import ConcedeUi
    ui = getattr(concede_battle, '_ui', None)
    if ui is None or ui.backend is not backend:
        if ui is not None: ui.close()
        ui = concede_battle._ui = ConcedeUi(backend)
    try:
        return ui.submit(get_HS_hwnd(), click_client_point, cancel_click,allow_open=allow_open)
    finally:
        # The menu is sampled only during concession; do not keep a full-rate
        # capture session running throughout the rest of the match.
        ui.close()


def click_skill():
    rand_sleep(OPERATE_INTERVAL)
    left_click(1150, 850)


def use_skill_no_point():
    click_skill()
    cancel_click()


def use_skill_point_mine(my_index, my_num):
    click_skill()

    if my_index < 0:
        choose_my_hero()
    else:
        choose_my_minion(my_index, my_num)

    cancel_click()


def minion_beat_minion(mine_index, mine_number, oppo_index, oppo_num):
    _choose_my_attacker(mine_index, mine_number)
    _choose_attack_target(oppo_index, oppo_num)
    _finish_attack()


def minion_beat_hero(mine_index, mine_number):
    _choose_my_attacker(mine_index, mine_number)
    _choose_attack_target_hero()
    _finish_attack()


def hero_beat_minion(oppo_index, oppo_num):
    _choose_my_hero_attacker()
    _choose_attack_target(oppo_index, oppo_num)
    _finish_attack()


def hero_beat_hero():
    _choose_my_hero_attacker()
    _choose_attack_target_hero()
    _finish_attack()


def _choose_my_attacker(mine_index, mine_number):
    time.sleep(0.05)
    x = 960 - (mine_number - 1) * 70 + mine_index * 140
    left_click(x, 600)


def _choose_my_hero_attacker():
    time.sleep(0.05)
    left_click(960, 850)


def _choose_attack_target(oppo_index, oppo_num):
    time.sleep(0.05)
    x = 960 - (oppo_num - 1) * 70 + oppo_index * 140
    left_click(x, 400)


def _choose_attack_target_hero():
    time.sleep(0.05)
    left_click(960, 200)


def _finish_attack():
    # Target selection submits the attack. A following right click can cancel
    # it before the background client consumes the target event.
    if message_input is not None:
        return
    time.sleep(0.05)
    right_click(1700, 400)


def enter_HS():
    rand_sleep(1)

    if test_hs_available():
        if message_input is None:
            move_window_foreground(get_HS_hwnd(), "炉石传说")
        return

    if message_input is not None:
        raise WindowUnavailable("MESSAGE 模式需要已启动的炉石传说窗口")

    battlenet_hwnd = get_battlenet_hwnd()

    if battlenet_hwnd == 0:
        error_print("未找到应用战网")
        return False

    move_window_foreground(battlenet_hwnd, "战网")

    rand_sleep(1)

    with physical_coordinates():
        geometry = read_window_geometry(battlenet_hwnd)
        left, _, _, bottom = geometry.rect
        scale = geometry.dpi / 96
        left_click(left + round(180 * scale), bottom - round(110 * scale),
                   require_hearthstone=False)
    return True


