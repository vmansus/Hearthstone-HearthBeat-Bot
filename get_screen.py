"""
主体代码引自 Demon_Hunter 的CSDN博客, 博客URL:https://blog.csdn.net/zhuisui_woxin/article/details/84345036
"""

import win32gui
import win32con
import win32com.client
import win32api
import win32process
import pywintypes
import numpy
from print_info import *

from constants.constants import *
from src.capture.screen_pixels import grab_screen_rect
from src.window_geometry import (
    WindowUnavailable, physical_coordinates, read_window_geometry,
)


HEARTHSTONE_BOX_TITLE_MARKERS = (
    "炉石传说盒子",
    "爐石戰記盒子",
)
HEARTHSTONE_BOX_EXECUTABLES = {"hsang.exe"}
_background_frames = None
_animation_reader = None
_bound_client = None


def bind_game_client(pid, executable):
    global _bound_client
    from src.client_binding import bind_pid
    _bound_client = bind_pid(pid, executable)
    return _bound_client


def has_bound_client():
    return _bound_client is not None


def get_bound_client():
    return _bound_client


def enable_background_capture():
    global _background_frames
    if _background_frames is None:
        from src.capture.box_window_capture import WindowFrames
        _background_frames = WindowFrames()


def get_HS_hwnd():
    if _bound_client is not None:
        from src.client_binding import window_for_client
        return window_for_client(_bound_client)
    hwnd = win32gui.FindWindow(None, "炉石传说")
    if hwnd != 0:
        return hwnd

    hwnd = win32gui.FindWindow(None, "《爐石戰記》")
    if hwnd != 0:
        return hwnd

    hwnd = win32gui.FindWindow(None, "Hearthstone")
    return hwnd


def get_battlenet_hwnd():
    hwnd = win32gui.FindWindow(None, "战网")
    if hwnd != 0:
        return hwnd

    hwnd = win32gui.FindWindow(None, "Battle.net")
    return hwnd


def test_hs_available():
    return get_HS_hwnd() != 0


def get_window_process_name(hwnd):
    process_handle = None
    try:
        _, process_id = win32process.GetWindowThreadProcessId(hwnd)
        access = win32con.PROCESS_QUERY_INFORMATION | win32con.PROCESS_VM_READ
        process_handle = win32api.OpenProcess(access, False, process_id)
        executable_path = win32process.GetModuleFileNameEx(process_handle, 0)
        return executable_path.rsplit("\\", 1)[-1]
    except (OSError, pywintypes.error):
        return ""
    finally:
        if process_handle:
            win32api.CloseHandle(process_handle)


def is_hearthstone_box_window(
        hwnd, title_func=win32gui.GetWindowText,
        process_name_func=get_window_process_name):
    if not hwnd:
        return False
    try:
        title = title_func(hwnd) or ""
    except Exception:
        return False
    if any(marker in title for marker in HEARTHSTONE_BOX_TITLE_MARKERS):
        return True
    try:
        process_name = process_name_func(hwnd) or ""
    except Exception:
        return False
    return process_name.lower() in HEARTHSTONE_BOX_EXECUTABLES


def is_allowed_hearthstone_foreground(
        hearthstone_hwnd, foreground_hwnd=None,
        title_func=win32gui.GetWindowText,
        process_name_func=get_window_process_name):
    if foreground_hwnd is None:
        foreground_hwnd = win32gui.GetForegroundWindow()
    return (foreground_hwnd == hearthstone_hwnd
            or is_hearthstone_box_window(
                foreground_hwnd, title_func, process_name_func))


def is_hearthstone_input_ready(hearthstone_hwnd):
    return is_allowed_hearthstone_foreground(hearthstone_hwnd)


def point_targets_hearthstone(
        x, y, hearthstone_hwnd, window_from_point=win32gui.WindowFromPoint,
        root_window=None):
    if root_window is None:
        root_window = lambda hwnd: win32gui.GetAncestor(hwnd, win32con.GA_ROOT)
    try:
        with physical_coordinates():
            hit_window = window_from_point((int(x), int(y)))
            return bool(hit_window and hearthstone_hwnd
                        and root_window(hit_window) == root_window(hearthstone_hwnd))
    except Exception:
        return False


def move_window_foreground(hwnd, name=""):
    try:
        if win32gui.IsIconic(hwnd):
            win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
        win32gui.BringWindowToTop(hwnd)
        shell = win32com.client.Dispatch("WScript.Shell")
        shell.SendKeys('%')
        win32gui.SetForegroundWindow(hwnd)
    except Exception as e:
        if name != "":
            warn_print(f"Open {name}: {e}")
        else:
            warn_print(e)
        return False
    return win32gui.GetForegroundWindow() == hwnd


def max_diff(img, pixel_list):
    ans = 0
    for pair in pixel_list:
        diff = abs(int(img[pair[0]][pair[1]][1]) -
                   int(img[pair[0]][pair[1]][0]))
        ans = max(ans, diff)
        # print(img[pair[0]][pair[1]])

    return ans


def catch_screen(name=None, frame_grabber=None):
    """Capture the game client using physical desktop coordinates."""
    if frame_grabber is not None:
        return frame_grabber()
    hwnd = win32gui.FindWindow(None, name) if name else get_HS_hwnd()
    if not hwnd:
        return None
    geometry = read_window_geometry(hwnd)
    return grab_screen_rect(geometry.rect)


# Points sampled by the original UI state detector in the reference layout.
STATE_POINTS = ((1090, 1070), (705, 305), (960, 860))
STATE_COLORS = (
    (FSM_MAIN_MENU, 0, (23, 52, 105)),
    (FSM_MAIN_MENU, 1, (21, 43, 95)),
    (FSM_MAIN_MENU, 0, (20, 51, 104)),
    (FSM_CHOOSING_HERO, 0, (8, 18, 24)),
    (FSM_MATCHING, 0, (17, 18, 19)),
    (FSM_CHOOSING_CARD, 2, (71, 71, 71)),
)


def classify_game_state(pixels, geometry, *, client_coordinates=False):
    left, top, _, _ = geometry.rect
    height, width = pixels.shape[:2]
    if (width, height) != geometry.size:
        return FSM_ERROR
    for state, point_index, color in STATE_COLORS:
        if client_coordinates:
            x, y = geometry.client_point(*STATE_POINTS[point_index])
        else:
            x, y = geometry.screen_point(*STATE_POINTS[point_index])
            x, y = x - left, y - top
        sample = pixels[max(0, y - 1):y + 2, max(0, x - 1):x + 2, :3]
        # Retain the exact reference pixel and allow small changes from scaling.
        if (numpy.array_equal(pixels[y, x, :3], color)
                or numpy.max(numpy.abs(numpy.median(sample, axis=(0, 1)) - color)) <= 4):
            return state
    return FSM_BATTLING


def native_scene_state(info):
    scene=info.get('scene')
    if scene=='HUB':return FSM_MAIN_MENU
    if scene=='TOURNAMENT':return FSM_MATCHING if info.get('finding_game') is True else FSM_CHOOSING_HERO
    if scene=='GAMEPLAY':
        # Missing native mulligan metadata is not permission to classify the
        # board as a lobby by a coincidentally matching pixel. The card phase
        # already resolves mulligan, live turns and finished games via logs.
        return FSM_BATTLING if info.get('mulligan_active') is False else FSM_CHOOSING_CARD
    return FSM_ERROR


def get_state():
    hwnd = get_HS_hwnd()
    if not hwnd:
        return FSM_LEAVE_HS
    if _background_frames is not None:
        if get_bound_client() is not None:
            from src.client_session_tools import bound_game_info
            try:state=native_scene_state(bound_game_info() or {})
            except Exception:return FSM_ERROR
            if state is not None:return state
        from src.capture.box_window_capture import read_client_pixels
        from src.capture.desktop_capture import CaptureEnvironmentError
        try:
            geometry, pixels = read_client_pixels(_background_frames, hwnd)
        except (CaptureEnvironmentError, WindowUnavailable, OSError):
            return FSM_ERROR
        return classify_game_state(pixels, geometry, client_coordinates=True)
    if not is_allowed_hearthstone_foreground(hwnd):
        return FSM_ERROR
    try:
        geometry = read_window_geometry(hwnd)
        for point in STATE_POINTS:
            if not point_targets_hearthstone(*geometry.screen_point(*point), hwnd):
                return FSM_ERROR
        pixels = grab_screen_rect(geometry.rect)
        if (read_window_geometry(hwnd) != geometry
                or not is_allowed_hearthstone_foreground(hwnd)):
            return FSM_ERROR
    except (WindowUnavailable, OSError):
        return FSM_ERROR
    return classify_game_state(pixels, geometry)


def client_animation_ready():
    global _animation_reader
    if _animation_reader is None:
        from src.client_animation import ClientAnimationReader
        import FSM_action
        _animation_reader=ClientAnimationReader(FSM_action._active_log_root())
    return _animation_reader.ready()


def player_action_ui_ready():
    if _background_frames is None:
        return False
    from src.capture.box_window_capture import read_client_pixels
    from src.mulligan_ui import end_turn_button_enabled
    try:
        geometry,pixels=read_client_pixels(_background_frames,get_HS_hwnd())
        return end_turn_button_enabled(pixels,geometry)
    except Exception:
        return False


def terminate_HS():
    if _bound_client is not None:
        _bound_client.terminate()
        return
    hwnd = get_HS_hwnd()
    if hwnd == 0:
        return
    _, process_id = win32process.GetWindowThreadProcessId(hwnd)
    handle = win32api.OpenProcess(win32con.PROCESS_TERMINATE, 0, process_id)
    win32api.TerminateProcess(handle, 0)
    win32api.CloseHandle(handle)
