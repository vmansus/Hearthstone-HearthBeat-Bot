"""Bind automation to one exact Hearthstone installation and process."""

from dataclasses import dataclass
import os
from pathlib import Path

import psutil


def canonical_path(path):
    return os.path.normcase(str(Path(path).resolve(strict=False)))


@dataclass(frozen=True)
class BoundClient:
    pid: int
    executable: str
    created_at: float

    def is_alive(self):
        try:
            process = psutil.Process(self.pid)
            return (abs(process.create_time() - self.created_at) < 0.01
                    and canonical_path(process.exe()) == self.executable
                    and process.is_running())
        except (psutil.Error, OSError):
            return False

    def terminate(self):
        """Stop only this PID after checking identity again."""
        try:
            process = psutil.Process(self.pid)
            if (abs(process.create_time() - self.created_at) >= 0.01
                    or canonical_path(process.exe()) != self.executable):
                return False
            process.terminate()
        except (psutil.Error, OSError):
            return False
        return True


def clients_for_executable(executable):
    target = canonical_path(executable)
    matches = []
    for process in psutil.process_iter(["pid", "exe", "create_time"]):
        try:
            if canonical_path(process.info["exe"] or "") == target:
                matches.append(BoundClient(
                    process.info["pid"], target,
                    float(process.info["create_time"])))
        except (psutil.Error, OSError, ValueError, TypeError):
            continue
    return sorted(matches, key=lambda client: (client.created_at, client.pid))


def bind_pid(pid, executable):
    target = canonical_path(executable)
    process = psutil.Process(int(pid))
    if canonical_path(process.exe()) != target:
        raise ValueError("绑定进程与配置的炉石路径不一致")
    return BoundClient(int(pid), target, process.create_time())


def window_for_client(client):
    if not client.is_alive():
        return 0
    import win32gui
    import win32process

    found = []

    def collect(hwnd, _):
        if not win32gui.IsWindowVisible(hwnd):
            return
        _, pid = win32process.GetWindowThreadProcessId(hwnd)
        if pid != client.pid:
            return
        if win32gui.GetClassName(hwnd) != "UnityWndClass":
            return
        found.append(hwnd)

    win32gui.EnumWindows(collect, None)
    return found[0] if found else 0


def discover_game_paths():
    """Return installed/running candidates without silently choosing among them."""
    paths = set()
    for process in psutil.process_iter(["name", "exe"]):
        try:
            if (process.info["name"] or "").casefold() == "hearthstone.exe":
                paths.add(str(Path(process.info["exe"])))
        except (psutil.Error, OSError, TypeError):
            continue
    root = os.environ.get("ProgramFiles(x86)")
    if root:
        candidate = Path(root) / "Hearthstone" / "Hearthstone.exe"
        if candidate.is_file():
            paths.add(str(candidate))
    return sorted(paths, key=str.casefold)


def discover_battlenet_paths():
    paths = set()
    for process in psutil.process_iter(["name", "exe"]):
        try:
            if (process.info["name"] or "").casefold() == "battle.net.exe":
                paths.add(str(Path(process.info["exe"])))
        except (psutil.Error, OSError, TypeError):
            continue
    root = os.environ.get("ProgramFiles(x86)")
    if root:
        candidate = Path(root) / "Battle.net" / "Battle.net.exe"
        if candidate.is_file():
            paths.add(str(candidate))
    return sorted(paths, key=str.casefold)
