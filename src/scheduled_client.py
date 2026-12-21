"""Start one configured Hearthstone installation through an existing Battle.net UI."""

from pathlib import Path
import subprocess
import time
import traceback

import psutil

from src.client_binding import (canonical_path, clients_for_executable,
                                window_for_client)


def existing_client(executable):
    """Pick the first visible instance for this exact executable path."""
    clients = clients_for_executable(executable)
    return next((client for client in clients if window_for_client(client)), None)


def _launcher_windows(executable):
    import win32gui
    import win32process

    target = canonical_path(executable)
    pids = set()
    for process in psutil.process_iter(["pid", "exe", "cmdline"]):
        try:
            args = process.info["cmdline"] or ()
            if (canonical_path(process.info["exe"] or "") == target
                    and not any(str(arg).startswith("--type=") for arg in args)):
                pids.add(process.info["pid"])
        except (psutil.Error, OSError, TypeError, ValueError):
            continue
    windows = []

    def collect(hwnd, _):
        if (win32gui.IsWindowVisible(hwnd)
                and win32gui.GetClassName(hwnd).startswith("Chrome_WidgetWin")):
            _, pid = win32process.GetWindowThreadProcessId(hwnd)
            if pid in pids:
                windows.append(hwnd)

    win32gui.EnumWindows(collect, None)
    return windows


def _invoke_existing_launcher(hwnd):
    """Invoke CEF's UI Automation button without focus or pointer input."""
    import win32con
    import win32gui
    from pywinauto import Desktop

    was_minimized = bool(win32gui.IsIconic(hwnd))
    if was_minimized:
        win32gui.ShowWindow(hwnd, win32con.SW_SHOWNOACTIVATE)
        time.sleep(0.2)
    try:
        window = Desktop(backend="uia").window(handle=hwnd)
        elements = window.descendants()
        tabs = [item for item in elements
                if (item.element_info.control_type == "TabItem"
                    and item.window_text() in ("炉石传说", "Hearthstone"))]
        if len(tabs) != 1:
            raise RuntimeError("现有战网窗口未显示已登录的炉石传说页面")
        if not tabs[0].iface_selection_item.CurrentIsSelected:
            tabs[0].select()
            time.sleep(0.2)
        elements = window.descendants()
        buttons = [item for item in elements
                   if (item.element_info.control_type == "Button"
                       and item.is_enabled()
                       and (item.window_text().startswith("进入游戏: 炉石传说")
                            or item.window_text().startswith("Play: Hearthstone")))]
        if len(buttons) != 1:
            raise RuntimeError("现有战网窗口中找不到可用的炉石“进入游戏”按钮")
        buttons[0].invoke()
    finally:
        if was_minimized and win32gui.IsWindow(hwnd):
            win32gui.ShowWindow(hwnd, win32con.SW_SHOWMINNOACTIVE)


def _launch_via_battlenet(executable, require_existing=False):
    launcher = Path(executable).resolve()
    if not launcher.is_file() or launcher.name.casefold() != "battle.net.exe":
        raise ValueError("请选择 Battle.net.exe 的完整路径")
    windows = _launcher_windows(launcher)
    if not windows:
        if require_existing:
            raise RuntimeError('闪退恢复需要已登录的战网窗口；未启动新的战网登录窗口')
        # Open one launcher only when none is present. Authentication remains
        # with Battle.net; the program never reads or enters credentials.
        subprocess.Popen([str(launcher)], cwd=str(launcher.parent),
                         creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        deadline = time.monotonic() + 25
        while time.monotonic() < deadline and not windows:
            time.sleep(0.5)
            windows = _launcher_windows(launcher)
    if len(windows) != 1:
        raise RuntimeError("无法唯一确定已登录的战网窗口；请关闭多余的战网实例")
    _invoke_existing_launcher(windows[0])


def authenticated_background_launch(game, launcher, arguments):
    """Let Battle.net authenticate, guarding only its exact-path new client."""
    import os,win32process
    from src.background_launch import GuardedClientLaunch
    windows=_launcher_windows(launcher)
    if len(windows)!=1:raise RuntimeError('后台恢复需要唯一的已登录战网窗口')
    launcher_pid=win32process.GetWindowThreadProcessId(windows[0])[1]
    agent_root=canonical_path(Path(os.environ['PROGRAMDATA'])/'Battle.net/Agent')
    agents=[]
    for process in psutil.process_iter(['name','exe']):
        if (process.info['name'] or '').casefold()!='agent.exe':continue
        if canonical_path(process.info['exe'] or '').startswith(agent_root+os.sep):agents.append(process.pid)
    if len(agents)!=1:raise RuntimeError('无法唯一确定当前战网 Agent，未启动前台恢复')
    return GuardedClientLaunch(game,launcher_pid,agents[0],lambda:_invoke_existing_launcher(windows[0]))


def launch_game(game_executable, launcher_executable="", mode="battlenet", *, require_existing_launcher=False,recovery_launch_args=None):
    game = Path(game_executable).resolve()
    if not game.is_file() or game.name.casefold() != "hearthstone.exe":
        raise ValueError("请选择 Hearthstone.exe 的完整路径")
    if mode == "battlenet":
        if require_existing_launcher:
            return authenticated_background_launch(game,Path(launcher_executable).resolve(),recovery_launch_args)
        return _launch_via_battlenet(launcher_executable,require_existing=require_existing_launcher)
    if mode == "direct":
        # Direct launch does not supply Battle.net authentication on current
        # clients. Do not start a game that can only show a login error.
        raise RuntimeError("当前炉石客户端需要战网登录，请选择“通过战网”")
    raise ValueError("启动方式必须为战网或直接启动")


def wait_for_client(executable, timeout=120, interval=1, cancelled=lambda: False):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if cancelled():
            return None
        client = existing_client(executable)
        if client is not None:
            return client
        time.sleep(interval)
    return None


def wait_for_client_ready(client, reader, timeout=120, interval=.5,cancelled=lambda:False,on_login=None,on_status=lambda packet:None):
    """A startup window alone does not mean Unity's input loop is usable."""
    deadline=time.monotonic()+timeout
    login_attempts=0;next_login_attempt=0;last_scene=None;last_error=None;failures=0
    def report(phase,**values):
        on_status(dict(phase=phase,scene=last_scene,game_pid=client.pid if hasattr(client,'pid') else None,
            read_failures=failures,update_hook=getattr(reader,'startup_update_hook',None),**values))
    report('reading_state')
    while time.monotonic()<deadline:
        if cancelled():return False
        if not client.is_alive():raise RuntimeError('恢复中的客户端再次退出')
        try:
            info=reader.execute()
            if not isinstance(info,dict) or not isinstance(info.get('scene'),str) or not info['scene']:
                raise RuntimeError('startup_scene_unavailable')
            last_scene=info['scene'];last_error=None
            if last_scene=='FATAL_ERROR':raise ValueError('客户端处于断线或登录失败页面')
            if last_scene=='GAMEPLAY' and not info.get('game_type'):
                raise RuntimeError('startup_game_type_unavailable')
            if last_scene in ('HUB','TOURNAMENT','GAMEPLAY'):
                report('ready');return True
            report('waiting_scene')
            if (info.get('scene')=='LOGIN' and on_login is not None and login_attempts<2
                    and time.monotonic()>=next_login_attempt):
                # A popup may appear late: a read-only "not visible" result
                # must not consume its input budget. Rate-limit every probe.
                next_login_attempt=time.monotonic()+2
                try:
                    if on_login():login_attempts+=1
                except Exception as error:
                    login_attempts+=1
                    last_error=type(error).__name__+':'+str(error)
                    report('login_error',error=last_error,traceback=traceback.format_exc())
        except ValueError as error:
            report('failed',error=type(error).__name__+':'+str(error),traceback=traceback.format_exc());raise
        except Exception as error:
            failures+=1;last_error=type(error).__name__+':'+str(error)
            report('read_error',error=last_error,traceback=traceback.format_exc())
        time.sleep(interval)
    report('timeout',error=last_error)
    detail='最近场景：'+str(last_scene or '未读到')
    if last_error:detail+='；最近读取异常：'+last_error
    raise TimeoutError('已找到客户端，但 %s 秒内未能确认就绪（%s），未启动输入 Worker'%(timeout,detail))
