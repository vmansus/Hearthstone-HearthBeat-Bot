"""Hearthstone-Script MESSAGE input bridge for the current game window.

The native files are supplied by an installed Hearthstone-Script release.
This module does not bundle or modify them.
"""

import ctypes
import json
import os
from pathlib import Path
from queue import Empty, Queue
import re
import subprocess
import sys
import threading
import time

import psutil
import win32process

from src.window_geometry import WindowUnavailable


MESSAGE_MODE = 0


class NativeMessageInputDirect:
    def __init__(self, native_dir: Path, java_home: Path | None = None):
        native_dir = Path(native_dir).resolve()
        self.library_path = native_dir / "csystem.dll"
        self.game_dll = native_dir / "hs.dll"
        self.injector = native_dir / "inject-util.exe"
        interception = native_dir / "interception.dll"
        missing = [p.name for p in (self.library_path, self.game_dll,
                                    self.injector, interception)
                   if not p.is_file()]
        if missing:
            raise WindowUnavailable("MESSAGE 原生文件缺失：" + ", ".join(missing))
        java_home = Path(java_home) if java_home else _find_java_home()
        if java_home is None or not (java_home / "bin" / "server" / "jvm.dll").is_file():
            raise WindowUnavailable("MESSAGE 组件需要本机 JDK 的 jvm.dll")
        self.dll_directories = [
            os.add_dll_directory(str(path)) for path in
            (native_dir, java_home / "bin", java_home / "bin" / "server")]
        try:
            library = ctypes.CDLL(str(self.library_path))
        except OSError as exc:
            raise WindowUnavailable("无法加载 Hearthstone-Script 的 csystem.dll") from exc
        library.isConnected.argtypes = ()
        library.isConnected.restype = ctypes.c_bool
        library.isDllLoadedInProcess.argtypes = (ctypes.c_int64, ctypes.c_char_p)
        library.isDllLoadedInProcess.restype = ctypes.c_bool
        library.mouseHook.argtypes = (ctypes.c_bool,)
        library.mouseHook.restype = None
        library.simulateHumanMoveMouse.argtypes = (
            ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
            ctypes.c_void_p, ctypes.c_int, ctypes.c_int)
        library.simulateHumanMoveMouse.restype = None
        for name in ("leftClick", "rightClick"):
            method = getattr(library, name)
            method.argtypes = (ctypes.c_int64, ctypes.c_int64,
                               ctypes.c_void_p, ctypes.c_int)
            method.restype = None
        self.library = library
        self.connected_pid = None
        self.previous = (0, 0)

    def ensure_ready(self, hwnd: int) -> None:
        if not hwnd:
            raise WindowUnavailable("炉石传说窗口不存在")
        _, pid = win32process.GetWindowThreadProcessId(hwnd)
        try:
            executable = Path(psutil.Process(pid).exe())
        except (psutil.Error, OSError) as exc:
            raise WindowUnavailable("无法确认目标窗口所属进程") from exc
        if executable.name.casefold() != "hearthstone.exe":
            raise WindowUnavailable("目标窗口不属于 Hearthstone.exe")

        loaded = self.library.isDllLoadedInProcess(pid, b"hs.dll")
        if self.connected_pid != pid or not self.library.isConnected() or not loaded:
            if not self.library.isConnected() or not loaded:
                try:
                    result = subprocess.run(
                        [str(self.injector), executable.name, str(self.game_dll)],
                        cwd=str(self.injector.parent), capture_output=True,
                        timeout=15, check=False)
                except OSError as exc:
                    if getattr(exc, "winerror", None) == 740:
                        raise WindowUnavailable(
                            "Hearthstone-Script 的 inject-util.exe 要求管理员权限") from exc
                    raise WindowUnavailable("MESSAGE 组件加载失败") from exc
                except subprocess.TimeoutExpired as exc:
                    raise WindowUnavailable("MESSAGE 组件加载失败") from exc
                output = (result.stdout + result.stderr).lower()
                if result.returncode != 0 or b"completed" not in output:
                    raise WindowUnavailable("MESSAGE 组件未能连接到炉石客户端")
                deadline = time.monotonic() + 10
                while not self.library.isConnected() and time.monotonic() < deadline:
                    time.sleep(0.2)
                if not self.library.isConnected():
                    raise WindowUnavailable("MESSAGE 组件连接超时")
            self.library.mouseHook(True)
            self.connected_pid = pid
            self.previous = (0, 0)

    def click(self, hwnd: int, point: tuple[int, int], button: str) -> None:
        self.ensure_ready(hwnd)
        x, y = point
        previous = self.previous
        trace = os.environ.get("HS_MESSAGE_TRACE") == "1"
        if trace:
            print(f"message_click:begin:{button}:{point}:{previous}", flush=True)
        if previous != point:
            self.library.simulateHumanMoveMouse(
                *previous, x, y, ctypes.c_void_p(hwnd), 8, MESSAGE_MODE)
            if trace:
                print("message_click:moved", flush=True)
            # Match MouseUtil: let the game consume the virtual move before
            # sending the button event to the same client position.
            time.sleep(0.15)
        method = self.library.leftClick if button == "left" else self.library.rightClick
        method(x, y, ctypes.c_void_p(hwnd), MESSAGE_MODE)
        self.previous = point
        if trace:
            print("message_click:done", flush=True)

    def drag(self,hwnd,start,end):
        import win32gui
        from src.window_geometry import read_window_geometry
        self.ensure_ready(hwnd)
        geometry=read_window_geometry(hwnd)
        width,height=geometry.size
        if any(not (0<=p[0]<width and 0<=p[1]<height) for p in (start,end)):
            raise WindowUnavailable('MESSAGE 拖动坐标越界')
        def send(message,flags,point):
            x,y=point
            win32gui.PostMessage(hwnd,message,flags,(y<<16)|(x&0xffff))
        def move(point):
            self.library.simulateHumanMoveMouse(*self.previous,*point,ctypes.c_void_p(hwnd),8,MESSAGE_MODE)
            self.previous=tuple(point)
        move(start)
        time.sleep(.1)
        held=False
        try:
            send(0x0201,1,start)  # WM_LBUTTONDOWN / MK_LBUTTON
            held=True
            time.sleep(.08)
            for step in range(1,9):
                if read_window_geometry(hwnd)!=geometry:
                    raise WindowUnavailable('MESSAGE 拖动过程中窗口尺寸或缩放已变化')
                point=tuple(round(a+(b-a)*step/8) for a,b in zip(start,end))
                move(point)
                send(0x0200,1,point)  # WM_MOUSEMOVE while held
                time.sleep(.035)
            time.sleep(.1)
        finally:
            if held:send(0x0202,0,self.previous)  # release even on failure

    def move(self,hwnd,point):
        self.ensure_ready(hwnd)
        self.library.simulateHumanMoveMouse(*self.previous,*point,ctypes.c_void_p(hwnd),8,MESSAGE_MODE)
        self.previous=tuple(point)


class NativeMessageInput:
    """Keep the native DLL outside the OCR and game-state process."""

    def __init__(self, native_dir: Path):
        self.native_dir = Path(native_dir).resolve()
        self.worker = None
        self.responses = None
        self._startup_completed = False

    def _start_worker(self):
        if self.worker is not None and self.worker.poll() is None:
            return False
        self._close_worker()
        env = os.environ.copy()
        env["HS_MESSAGE_TRACE"] = "0"
        self.responses = Queue()
        command = ([sys.executable, "--native-worker", str(self.native_dir)]
                   if getattr(sys, "frozen", False) else
                   [sys.executable, "-u", "-m", "src.message_input_worker",
                    str(self.native_dir)])
        helper=getattr(self,'helper_executable',None)
        if helper:
            command=[str(helper),'--native-worker',str(self.native_dir)]
        error_stream = None
        try:
            self.error_log_path = (Path(os.environ.get('LOCALAPPDATA',str(Path.home())))
                                   /'EmberArk'/'logs'/'message-input-errors.log')
            self.error_log_path.parent.mkdir(parents=True,exist_ok=True)
            error_stream = self.error_log_path.open('a',encoding='utf8',buffering=1)
        except OSError:
            pass
        try:
            self.worker = subprocess.Popen(
                command,
                cwd=str(Path(__file__).resolve().parents[1]), env=env,
                stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                stderr=error_stream or subprocess.DEVNULL, text=True, encoding="utf-8",
                bufsize=1, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        finally:
            if error_stream is not None:error_stream.close()
        thread = threading.Thread(
            target=self._read_responses,
            args=(self.worker.stdout, self.responses), daemon=True)
        thread.start()
        return True

    @staticmethod
    def _read_responses(stream, responses):
        try:
            for line in stream:
                try:
                    responses.put(json.loads(line))
                except json.JSONDecodeError:
                    responses.put({"ok": False, "error": "invalid_worker_response"})
        finally:
            responses.put({"ok": False, "error": "worker_exited"})

    def _close_worker(self):
        worker, self.worker = self.worker, None
        if worker is None:
            return None
        try:
            if worker.stdin:
                worker.stdin.close()
            if worker.poll() is None:
                worker.terminate()
            worker.wait(timeout=2)
        except (OSError, subprocess.TimeoutExpired):
            if worker.poll() is None:
                worker.kill()
        return worker.poll()

    def click(self, hwnd: int, point: tuple[int, int], button: str) -> None:
        return self._request({'hwnd':hwnd,'point':point,'button':button})

    def drag(self,hwnd,start,end):
        # Hotpatched parents may still own an old click-only child.
        if getattr(self,'_legacy_helper',False):
            self._close_worker()
            self._legacy_helper=False
        return self._request({'hwnd':hwnd,'operation':'drag','start':start,'end':end})

    def move(self,hwnd,point):
        if getattr(self,'_legacy_helper',False):
            self._close_worker();self._legacy_helper=False
        return self._request({'hwnd':hwnd,'operation':'move','point':point})

    def _request(self,request):
        warm = getattr(self,'_startup_completed',False)
        started = self._start_worker()
        timeout = (8 if warm else 35) if started else 5
        began = time.monotonic()
        pid = self.worker.pid
        if os.environ.get("HS_MESSAGE_TRACE") == "1":
            print(f"message_input:begin:{request}", flush=True)
        try:
            self.worker.stdin.write(json.dumps(request) + "\n")
            self.worker.stdin.flush()
            response = self.responses.get(timeout=timeout)
        except (BrokenPipeError, OSError, Empty) as exc:
            code = self._close_worker()
            raise WindowUnavailable(
                f'MESSAGE 输入子进程未响应；等待上限 {timeout} 秒，PID {pid}，退出码 {code}；'
                '本次输入状态未确认，重新校验局面后再试') from exc
        if not response.get("ok"):
            code = self._close_worker()
            raise WindowUnavailable(
                f'MESSAGE 输入失败：{response.get("error")}；PID {pid}，退出码 {code}')
        self._startup_completed = True
        elapsed = time.monotonic()-began
        if elapsed > 1:
            print(f'[{time.strftime("%H:%M:%S")}] MESSAGE 输入耗时 {elapsed:.2f} 秒；PID {pid}',flush=True)
        if os.environ.get("HS_MESSAGE_TRACE") == "1":
            print("message_click:done", flush=True)


def _find_java_home() -> Path | None:
    configured = os.environ.get("JAVA_HOME")
    if configured:
        return Path(configured)
    try:
        result = subprocess.run(
            ["java", "-XshowSettings:properties", "-version"],
            capture_output=True, text=True, timeout=5, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return None
    match = re.search(r"(?m)^\s*java\.home\s*=\s*(.+?)\s*$",
                      result.stderr + result.stdout)
    return Path(match.group(1)) if match else None
