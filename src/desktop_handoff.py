"""Locate the controller of an existing Worker and show it without activation."""
import os
from pathlib import Path
import psutil


def running_controller(game_path):
    target = os.path.normcase(str(Path(game_path).resolve()))
    for process in psutil.process_iter(['name','cmdline','ppid']):
        try:
            if (process.info.get('name') or '').casefold() != 'emberarkworker.exe':
                continue
            args = process.info.get('cmdline') or []
            if '--bot' not in args:
                continue
            index = args.index('--bot')
            if len(args) <= index + 3 or os.path.normcase(str(Path(args[index+3]).resolve())) != target:
                continue
            parent = psutil.Process(process.info['ppid'])
            if parent.name().casefold() == 'emberark.exe':
                return parent.pid
        except (psutil.Error, ValueError, OSError):
            continue
    return None


def show_controller(pid):
    import win32gui, win32process, win32con
    windows = []
    def collect(hwnd, _):
        if (win32process.GetWindowThreadProcessId(hwnd)[1] == pid
                and any(name in win32gui.GetWindowText(hwnd) for name in ('EmberArk','HearthBeat'))):
            windows.append(hwnd)
    win32gui.EnumWindows(collect, None)
    if not windows:
        return False
    win32gui.ShowWindow(windows[0], win32con.SW_SHOWNOACTIVATE)
    return True
