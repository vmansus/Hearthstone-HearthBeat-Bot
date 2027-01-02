"""Native Windows control panel and frozen worker entry point."""

from __future__ import annotations

import ctypes
import json
import os
from pathlib import Path
import queue
import subprocess
import sys
import threading
import time
from datetime import datetime
from src.app_identity import WINDOW_TITLE, WORKER_EXECUTABLE, WORKER_EXECUTABLES, PRODUCT_VERSION


APP_ROOT = (Path(sys.executable).resolve().parent if getattr(sys, "frozen", False)
            else Path(__file__).resolve().parent)
EMOTE_LABELS = {
    "hello": "你好", "thanks": "谢谢", "well_played": "打得不错",
    "wow": "哇哦", "oops": "失误", "threaten": "威胁",
}
from src.queue_mode import QUEUE_MODE_LABELS
from src.decision_sources import SOURCES as RECOMMENDATION_SOURCES


def source_label(value):
    return next((label for label,key in RECOMMENDATION_SOURCES.items()
                 if key == value),'OCR 识别')


def _legacy_bots():
    """Find only this project's earlier unbound CLI controllers."""
    import psutil

    project = (APP_ROOT.parent.parent if getattr(sys, "frozen", False)
               else APP_ROOT).resolve()
    found = []
    for process in psutil.process_iter(["pid", "cmdline"]):
        try:
            args = [str(arg).casefold() for arg in
                    (process.info.get("cmdline") or ())]
            if (process.pid != os.getpid()
                    and "--message-native-dir" in args
                    and any(arg.endswith("main.py") for arg in args)
                    and Path(process.cwd()).resolve() == project):
                found.append(process)
        except (psutil.Error, OSError):
            continue
    return found


def stop_legacy_bots() -> tuple[int, ...]:
    """Hand off the old CLI controller when desktop Start is requested."""
    found = _legacy_bots()
    pids = []
    for process in found:
        try:
            process.terminate()
            pids.append(process.pid)
        except (psutil.Error, OSError):
            continue
    return tuple(pids)


def another_bot_is_running(game_executable=None) -> bool:
    """Block another desktop worker bound to this installation."""
    try:
        import psutil
        from src.client_binding import canonical_path

        target = canonical_path(game_executable) if game_executable else None
        if _legacy_bots():
            return True
        for process in psutil.process_iter(["pid", "cmdline"]):
            try:
                if process.info["pid"] == os.getpid():
                    continue
                args = [str(arg).casefold() for arg in
                        (process.info.get("cmdline") or ())]
            except psutil.Error:
                continue
            if "--bot" in args and any(
                    Path(arg).name in WORKER_EXECUTABLES for arg in args):
                index = args.index("--bot")
                if target is None or (len(args) > index + 3
                                      and canonical_path(args[index + 3]) == target):
                    return True
    except Exception:
        return False
    return False


def _bot_process(native_dir: str, pid: int, game_executable: str,
                 deck_name: str) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace",
                               line_buffering=True, write_through=True)
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace",
                               line_buffering=True, write_through=True)
    from get_screen import bind_game_client

    client = bind_game_client(pid, game_executable)
    print(f"已绑定炉石客户端 PID {client.pid}：{client.executable}", flush=True)
    from src.client_session_tools import ClientSessionTools
    state=None
    health=ClientSessionTools(client.pid,client.executable,
                              APP_ROOT/'ui/EmberArk.SessionTools.v37.dll','game_info')
    try:
        state=health.execute()
        if state.get('scene')=='FATAL_ERROR':
            print('客户端处于断线页面，请重新打开该炉石客户端后再开始；自动任务未启动。',flush=True)
            return 1
    except Exception as exc:
        print('客户端启动状态暂未读取：'+str(exc),flush=True)
    finally:
        health.close()
    from web_ui import _apply_constants, load_config

    config = load_config()
    if config.get('queue_mode','casual') not in QUEUE_MODE_LABELS:
        raise ValueError('不支持的对战模式。')
    battlegrounds=False
    os.environ['HS_GAME_MODE']='constructed'
    from print_info import set_log_level
    # The desktop filters its own view. Keep ordinary events for later replay.
    set_log_level('INFO')
    os.environ['HS_INPUT_BACKEND']=str(config.get('input_backend','isolated_client'))
    collector = None
    source = os.environ.get('HS_SELECTED_RECOMMENDATION_SOURCE') or config.get(
        'recommendation_source','ocr')
    if source not in RECOMMENDATION_SOURCES.values():
        raise ValueError('推荐数据源无效')
    if battlegrounds and source!='component':
        raise ValueError('酒馆战棋单人模式需要选择“通讯直读”推荐数据源')
    for key in ('HS_RECOMMENDATION_SOURCE','HS_BOX_COMPONENT_PACKET','HS_BOX_GAME_PID'):
        os.environ.pop(key,None)
    print('本次决策来源：'+source_label(source),flush=True)
    if source == "hearthmagician":
        if config.get("queue_mode")=="wild_ranked":
            raise ValueError("本地 AI 仅支持标准模式。请选择标准排位或使用标准套牌的休闲对战。")
        if not isinstance(state,dict):
            raise RuntimeError("cannot verify idle client")
        if not deck_name.strip() or config.get("input_backend","isolated_client")!="isolated_client":
            raise ValueError("本地 AI 需要选择套牌和隔离输入")
        from src.decision_sources import preflight
        preflight(source,APP_ROOT)
        os.environ.update(HS_RECOMMENDATION_SOURCE=source, HS_BOX_GAME_PID=str(pid))
    if source == 'component':
        import atexit
        import psutil
        from src.startup_dependencies import component_box_pid,StartupDependencyError
        try:boxes=[component_box_pid()]
        except StartupDependencyError as exc:
            print('启动前检查未通过：'+str(exc),flush=True)
            return 1
        runtime = APP_ROOT / 'runtime'
        runtime.mkdir(exist_ok=True)
        packet = runtime / f'box-component-{pid}.json'
        os.environ.update(HS_RECOMMENDATION_SOURCE='component',
                          HS_BOX_COMPONENT_PACKET=str(packet),
                          HS_BOX_GAME_PID=str(pid))
        arguments = ['--box-collector', str(boxes[0]), str(pid),
                     str(Path(game_executable).parent / 'Logs'), str(packet),
                     str(runtime/f'box-recommendations-{pid}.jsonl')]
        command = ([sys.executable] + arguments if getattr(sys,'frozen',False)
                   else [sys.executable,str(Path(__file__).resolve())] + arguments)
        collector_log=runtime/f'box-collector-{pid}.log'
        from src.box_component_supervisor import CollectorSupervisor
        collector=CollectorSupervisor(command,collector_log,notify=lambda text:print(text,flush=True))
        collector.tick()
        print(f'盒子采集器 PID {collector.process.pid}；详细日志：{collector_log}',flush=True)
        atexit.register(collector.close)
    target_logs = Path(game_executable).parent / "Logs"
    if config.get("log_root"):
        if Path(config["log_root"]).resolve() != target_logs.resolve():
            raise ValueError("日志目录必须属于绑定的炉石客户端")
    _apply_constants(str(config.get("name") or "").strip(),
                     str(target_logs))

    def control():
        for line in sys.stdin:
            command = line.strip()
            try:
                import FSM_action as fsm
                if command == "reload_deck":
                    fsm.pending_deck = str(load_config().get("deck_name", "")).strip()
                elif command in ("telegram:on", "telegram:off"):
                    fsm.telegram_enabled = command == "telegram:on"
                elif command == "stop_after_game":
                    fsm.request_stop_after_game()
                elif command == "stop_now":
                    fsm.request_immediate_stop()
            except Exception as exc:
                print(f"控制指令失败：{type(exc).__name__}:{exc}", flush=True)

    import FSM_action as fsm
    fsm.desired_deck_name = deck_name.strip()
    from main import run_foreground
    def initialized():
        import atexit
        from src.match_options import load_match_options
        if not battlegrounds and load_match_options().rank_hold_enabled:
            from src.rank_hold import runtime
            hold=runtime();atexit.register(hold.close)
        from src.statistics_service import StatisticsService, default_statistics_path
        from src.runtime_logging import install_session_log
        print('完整运行日志：'+str(install_session_log(default_statistics_path().parent/'logs')),flush=True)
        try:
            if not battlegrounds:
                def notify_stats(text):
                    if text.startswith("统计已更新："):
                        fsm._panel_signal("@event:result:" + text.split(" · ")[-1])
                    print(text)
                statistics = StatisticsService(target_logs,game_executable,deck_name,notify=notify_stats,source=source,
                    game_pid=pid,player_name=str(config.get('name') or '').strip())
                fsm.statistics_service = statistics
                statistics.start()
                atexit.register(statistics.close)
        except Exception as exc:
            print('统计初始化失败：'+str(exc),flush=True)
        threading.Thread(target=control,name='desktop-control',daemon=True).start()
        from src.client_recovery import WorkerHealthPublisher
        health_reporter=WorkerHealthPublisher(ClientSessionTools(pid,game_executable,
            APP_ROOT/'ui/EmberArk.SessionTools.v37.dll','game_info'),
            APP_ROOT/'runtime'/f'client-health-{pid}.json',os.getpid(),pid)
        health_reporter.start();atexit.register(health_reporter.close)
        if collector is not None:collector.start_monitor()
    outcome=run_foreground(native_dir,on_initialized=initialized)
    return int(outcome or 0)


def _self_check() -> int:
    """Exercise the packaged imports and OCR engine without touching the game."""
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    report = {"frozen": bool(getattr(sys, "frozen", False)),
              "root": str(APP_ROOT), "checks": {}}
    for name, check in (
        ("config", lambda: __import__("src.match_options").match_options.load_match_options()),
        ("window_capture", lambda: __import__("src.capture.box_window_capture")),
        ("fsm", lambda: __import__("FSM_action")),
        ("natural_behavior", lambda: __import__("src.natural_behavior")),
        ("ocr", lambda: __import__("src.ocr.paddle_adapter", fromlist=["PaddleOcrAdapter"]).PaddleOcrAdapter().load()),
    ):
        try:
            check()
            report["checks"][name] = "ok"
        except Exception as exc:
            report["checks"][name] = f"{type(exc).__name__}:{exc}"
    (APP_ROOT / "desktop-self-check.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf8")
    return 0 if all(value == "ok" for value in report["checks"].values()) else 1


class DesktopApp:
    def __init__(self, *, preview=False, background=False, ui_scale=None):
        self.preview=preview
        import tkinter as tk
        from tkinter import filedialog, messagebox, ttk

        from web_ui import load_config

        self.tk, self.ttk = tk, ttk
        self.filedialog, self.messagebox = filedialog, messagebox
        self.root = tk.Tk()
        if ui_scale is not None:
            self.root.tk.call('tk', 'scaling', float(ui_scale))
        if preview or background:self.root.withdraw()
        if background and os.name=="nt":self.root.attributes("-disabled",True)
        self.root.title(WINDOW_TITLE)
        icon=APP_ROOT/'assets'/'hearthbeat.ico'
        if icon.is_file():self.root.iconbitmap(str(icon))
        self.root.geometry(f"{min(1160,self.root.winfo_screenwidth()-80)}x{min(830,self.root.winfo_screenheight()-100)}")
        self.root.minsize(960, 720)
        self.root.configure(bg="#f3f6fa")
        self.root.protocol("WM_DELETE_WINDOW", self._close)
        self.process = None
        self._worker_job = None
        self.bound_client = None
        self.launch_pending = False
        self.launch_generation = 0
        self.schedule_running_key = None
        self.last_schedule_key = None
        self.next_schedule_attempt = 0.0
        self.stop_for_schedule = False
        self.events = queue.Queue()
        self.closing = False
        self.stop_requested_at = None
        config = load_config()
        from src.client_recovery import RecoveryBudget
        self.recovery_enabled=tk.BooleanVar(value=bool(config.get('auto_crash_recovery_enabled',False)))
        self.recovery_budget=RecoveryBudget()
        self.recovery_probe=None
        self.recovery_health=None
        self.recovery_request=None
        self.recovery_pending=False
        self.recovery_due=0.0
        self.automation_requested=False
        self.recommendation_source = tk.StringVar(value=source_label(
            config.get('recommendation_source','ocr')))
        self.saved_box_mode=config.get("box_read_mode","component")
        self.active_source = None

        native_default = APP_ROOT / "native"
        configured_native = Path(str(config.get("message_native_dir") or "native"))
        if not configured_native.is_absolute():
            configured_native = APP_ROOT / configured_native
        if not configured_native.is_dir():
            configured_native = native_default
        self.native_dir = tk.StringVar(value=str(configured_native))
        from src.log_policy import LogFilter, DISPLAY_LEVELS
        level=config.get('log_level','INFO')
        self.log_level=tk.StringVar(value=level if level in DISPLAY_LEVELS else 'INFO')
        from collections import deque
        self._log_filter = LogFilter()
        self._log_history = {level: deque(maxlen=800) for level in DISPLAY_LEVELS}
        self.log_root = tk.StringVar(value=str(config.get("log_root") or ""))
        self.concede_enabled = tk.BooleanVar(
            value=bool(config.get("auto_concede_enabled", False)))
        self.rank_hold_enabled = tk.BooleanVar(value=bool(config.get('rank_hold_enabled',False)))
        self.threshold = tk.StringVar(value=str(
            config.get("auto_concede_threshold", 10)))
        self.start_enabled = tk.BooleanVar(
            value=bool(config.get("start_emote_enabled", False)))
        self.start_emote = tk.StringVar(value=EMOTE_LABELS.get(
            config.get("start_emote", "hello"), "你好"))
        self.end_enabled = tk.BooleanVar(
            value=bool(config.get("end_emote_enabled", False)))
        self.end_emote = tk.StringVar(value=EMOTE_LABELS.get(
            config.get("end_emote", "well_played"), "打得不错"))
        from src.client_binding import discover_battlenet_paths, discover_game_paths

        games = discover_game_paths()
        launchers = discover_battlenet_paths()
        self.game_exe = tk.StringVar(value=str(
            config.get("game_exe_path") or (games[0] if len(games) == 1 else "")))
        self.launcher_exe = tk.StringVar(value=str(
            config.get("launcher_exe_path") or
            (launchers[0] if len(launchers) == 1 else "")))
        self.launch_mode = tk.StringVar(value="battlenet")
        self.deck_name = tk.StringVar(value=str(config.get("deck_name") or ""))
        self.queue_mode = tk.StringVar(value=QUEUE_MODE_LABELS.get(config.get("queue_mode","casual"),"休闲"))
        self.schedule_enabled = tk.BooleanVar(value=bool(
            config.get("daily_schedule_enabled", False)))
        self.daily_start = tk.StringVar(value=str(
            config.get("daily_start") or "00:00"))
        self.daily_end = tk.StringVar(value=str(
            config.get("daily_end") or "08:00"))
        self.applied_schedule_enabled = self.schedule_enabled.get()
        self.applied_daily_start = self.daily_start.get()
        self.applied_daily_end = self.daily_end.get()
        self.status = tk.StringVar(value="待机")
        from src.desktop_updates import DesktopUpdates
        self.updates = DesktopUpdates(self, config)
        self._build()
        self.telegram.controller.saved = self.telegram.controller.preferences()
        if background:
            self.root.update_idletasks()
            if os.name=="nt":
                _startup_user32=ctypes.windll.user32
                _startup_hwnd=_startup_user32.GetAncestor(self.root.winfo_id(),2)
                _startup_style=_startup_user32.GetWindowLongW(_startup_hwnd,-20)
                _startup_user32.SetWindowLongW(_startup_hwnd,-20,_startup_style|0x08000000)
                def _enable_background_panel():
                    _startup_user32.SetWindowLongW(_startup_hwnd,-20,_startup_style)
                    self.root.attributes("-disabled",False)
                self.root.after(2000,_enable_background_panel)
            self.root.iconify()
        self.status.trace_add("write", lambda *_: self._update_status_style())
        if not preview:
            self.root.after(250, self._poll)
            self.root.after(1000, self._tick_schedule)

    def _prepare_acceleration(self):
        if self.recommendation_source.get() != "本地 AI" or getattr(self, "_cuda_started", False):
            return
        self._cuda_started = True
        def prepare_background():
            from src.cuda_runtime import gpu_name, prepare
            def report(message):
                self.events.put(("cuda", message))
            try:
                name = gpu_name()
                if not name:
                    report("未检测到兼容显卡或驱动 · CPU")
                    return
                report(f"{name} · 检查 CUDA")
                prepare(report)
                report(f"CUDA 已就绪 · {name} · 下次启动任务生效")
            except Exception as exc:
                report(f"CUDA 准备失败 · 使用 CPU ({type(exc).__name__})")
        threading.Thread(target=prepare_background,daemon=True).start()

    def _build_natural_page(self,notebook):
        from src.desktop_design import build_natural_page
        build_natural_page(self,notebook,EMOTE_LABELS)

    def _build(self):
        from src.desktop_design import build_desktop
        build_desktop(self,EMOTE_LABELS,RECOMMENDATION_SOURCES)

    def _path_row(self, frame, row, label, variable, browse):
        ttk = self.ttk
        ttk.Label(frame, text=label).grid(row=row, column=0, sticky="w", pady=5)
        ttk.Entry(frame, textvariable=variable).grid(row=row, column=1,
                                                      sticky="ew", pady=5)
        ttk.Button(frame, text="浏览…", command=browse).grid(row=row, column=2,
                                                        sticky="e", padx=(8, 0), pady=5)

    def _choose_native(self):
        path = self.filedialog.askdirectory(initialdir=self.native_dir.get())
        if path:
            self.native_dir.set(path)

    def _choose_log(self):
        path = self.filedialog.askdirectory(initialdir=self.log_root.get())
        if path:
            self.log_root.set(path)

    def _choose_game(self):
        path = self.filedialog.askopenfilename(
            title="选择炉石传说程序", filetypes=[("炉石程序", "Hearthstone.exe"),
                                                 ("程序", "*.exe")])
        if path:
            self.game_exe.set(path)

    def _choose_launcher(self):
        path = self.filedialog.askopenfilename(
            title="选择战网程序", filetypes=[("战网程序", "Battle.net.exe"),
                                             ("程序", "*.exe")])
        if path:
            self.launcher_exe.set(path)

    def _save(self, remote=False):
        from src.match_options import MatchOptions
        from src.daily_schedule import DailyWindow
        from web_ui import load_config, save_config

        try:
            source = RECOMMENDATION_SOURCES.get(self.recommendation_source.get())
            if source is None:
                raise ValueError('请选择有效的推荐数据源')
            queue_mode=next((key for key,label in QUEUE_MODE_LABELS.items() if label==self.queue_mode.get()),None)
            if queue_mode is None:raise ValueError('请选择有效的对战模式')
            from src.log_policy import DISPLAY_LEVELS
            if self.log_level.get() not in DISPLAY_LEVELS:
                raise ValueError('请选择有效的日志级别')
            threshold = int(self.threshold.get())
            options = MatchOptions.from_dict({
                **{key:var.get() for key,var in self.natural_vars.items()},
                "natural_frequency":{'少量':'low','适中':'medium','较多':'high'}[self.natural_frequency.get()],
                "natural_emote":next(key for key,value in EMOTE_LABELS.items() if value==self.natural_emote.get()),
                **{key:int(variable.get()) for key,variable in self.natural_emote_limits.items()},
                "natural_reply_emote":next(key for key,value in {'same':'跟随对手',**EMOTE_LABELS}.items() if value==self.natural_reply_emote.get()),
                "auto_concede_enabled": self.concede_enabled.get(),
                "rank_hold_enabled": self.rank_hold_enabled.get(),
                "auto_concede_threshold": threshold,
                "start_emote_enabled": self.start_enabled.get(),
                "start_emote": next(key for key, value in EMOTE_LABELS.items()
                                    if value == self.start_emote.get()),
                "end_emote_enabled": self.end_enabled.get(),
                "end_emote": next(key for key, value in EMOTE_LABELS.items()
                                  if value == self.end_emote.get()),
            })
            DailyWindow(self.daily_start.get().strip(),
                        self.daily_end.get().strip())
            game_path = Path(self.game_exe.get().strip())
            if (self.game_exe.get().strip() and
                    (not game_path.is_file() or
                     game_path.name.casefold() != "hearthstone.exe")):
                raise ValueError("请选择有效的 Hearthstone.exe 路径")
            launcher_path = Path(self.launcher_exe.get().strip())
            if (self.launcher_exe.get().strip() and
                    (not launcher_path.is_file() or
                     launcher_path.name.casefold() != "battle.net.exe")):
                raise ValueError("请选择有效的 Battle.net.exe 路径")
            if self.launch_mode.get() != "battlenet":
                raise ValueError("启动方式无效")
            if self.schedule_enabled.get() and not self.game_exe.get().strip():
                raise ValueError("定时运行需要指定 Hearthstone.exe 路径")
            if (self.schedule_enabled.get() and
                    self.launch_mode.get() == "battlenet" and
                    not self.launcher_exe.get().strip()):
                raise ValueError("通过战网启动需要指定 Battle.net.exe 路径")
        except (ValueError, StopIteration) as exc:
            if remote:
                return False
            self.messagebox.showerror("配置有误", str(exc) or "请选择有效的表情")
            return False
        config = load_config()
        before = dict(config)
        config.update(options.as_dict())
        config.update(self.updates.preferences())
        config.pop('name',None)
        config["box_read_mode"]=RECOMMENDATION_SOURCES[self.box_mode.get()]
        config.update(recommendation_source=source,log_level=self.log_level.get(),
                      log_root=self.log_root.get().strip(),
                      message_native_dir=self.native_dir.get().strip(),
                      game_exe_path=self.game_exe.get().strip(),
                      launcher_exe_path=self.launcher_exe.get().strip(),
                      launch_mode=self.launch_mode.get(),
                      deck_name=self.deck_name.get().strip(),queue_mode=queue_mode,
                      auto_crash_recovery_enabled=self.recovery_enabled.get(),
                      daily_schedule_enabled=self.schedule_enabled.get(),
                      daily_start=self.daily_start.get().strip(),
                      daily_end=self.daily_end.get().strip())
        if config != before:
            save_config(config)
            if remote and load_config() != config:
                return False
            if any(config[k] != before.get(k) for k in ('deck_name', 'queue_mode')):
                self._send_control('reload_deck')
            self._append("配置已保存。")
        if getattr(self, "telegram", None):
            self.telegram.controller.saved = self.telegram.controller.preferences()
        self.applied_schedule_enabled = self.schedule_enabled.get()
        self.applied_daily_start = self.daily_start.get().strip()
        self.applied_daily_end = self.daily_end.get().strip()
        return True

    def _start(self, scheduled=False, schedule_key=None, remote=False):
        if getattr(getattr(self,'updates',None),'armed',False):
            self._append('已安排更新交接，等待旧 Worker 退出；未启动重复任务。')
            return
        self._update_handoff_start = getattr(self,'_update_resume_client',None) is not None
        if self.process is not None or self.launch_pending:
            return
        game_path = self.game_exe.get().strip()
        self._remote_start = remote
        if not (self._save(remote=True) if remote else self._save()):
            return
        self.start_source = RECOMMENDATION_SOURCES[self.recommendation_source.get()]
        if self.start_source == "hearthmagician":
            from src.decision_sources import preflight, StartupDependencyError
            try:
                preflight(self.start_source, APP_ROOT)
            except StartupDependencyError as exc:
                self._start_error(str(exc), scheduled)
                return
        native = Path(self.native_dir.get())
        from web_ui import load_config
        backend=load_config().get('input_backend','isolated_client')
        component_dir=APP_ROOT/'ui' if backend=='isolated_client' else native
        required=('EmberArk.InputBridge.v5.dll','EmberArk.SessionTools.v37.dll','EmberArk.UiRead.v062.dll') if backend=='isolated_client' else ('csystem.dll','hs.dll','interception.dll','inject-util.exe')
        missing = [name for name in required if not (component_dir / name).is_file()]
        if missing:
            self._start_error("运行组件缺少：" + ", ".join(missing),
                              scheduled)
            return
        if self.log_root.get().strip() and not Path(self.log_root.get()).is_dir():
            self._start_error("炉石日志目录不存在", scheduled)
            return
        if not game_path:
            self._start_error("请先指定 Hearthstone.exe 路径", scheduled)
            return
        if (self.log_root.get().strip() and
                Path(self.log_root.get()).resolve() !=
                (Path(game_path).parent / "Logs").resolve()):
            self._start_error("日志目录必须属于指定的炉石客户端", scheduled)
            return
        stopped = () if remote else stop_legacy_bots()
        if stopped:
            self._append(f"已接管旧命令行自动对战进程：{', '.join(map(str, stopped))}")
        if another_bot_is_running(game_path):
            if remote:
                self.status.set("已有任务，未重复启动")
                return
            if scheduled:
                self.status.set('当前客户端已有自动对战进程，统计面板可正常查看。')
                self.next_schedule_attempt=time.monotonic()+60
                return
            from src.desktop_handoff import running_controller, show_controller
            owner = running_controller(game_path)
            if owner is not None and show_controller(owner):
                self.status.set('已打开正在运行的控制窗口')
                self._append('该客户端已有任务，已显示其控制窗口；未重复启动 Worker。')
                if owner != os.getpid():
                    self.root.after(0, self.root.destroy)
                return
            self._start_error("该炉石客户端已有自动对战进程，未启动重复任务。", scheduled)
            return
        self.launch_pending = True
        self.automation_requested = True
        if not scheduled:
            from src.client_recovery import RecoveryBudget
            from src.daily_schedule import DailyWindow
            self.recovery_budget=RecoveryBudget();self.recovery_request=None;self.recovery_pending=False
            if self.applied_schedule_enabled:
                self.last_schedule_key=DailyWindow(self.applied_daily_start,self.applied_daily_end).active_key(datetime.now())
        self.launch_generation += 1
        self.stop_for_schedule = False
        self.schedule_running_key = schedule_key if scheduled else None
        self.status.set("正在定位或启动指定的炉石客户端…")
        self._append(f"正在绑定：{game_path}")
        threading.Thread(target=self._locate_client,
                         args=(self.launch_generation, game_path,
                               self.launcher_exe.get().strip(),
                               self.launch_mode.get()), daemon=True).start()

    def _start_error(self, message, scheduled):
        self._append("启动失败：" + message)
        self.status.set("启动失败")
        if scheduled:
            self.next_schedule_attempt = time.monotonic() + 60
            self.schedule_running_key = None
        elif not getattr(self,'_update_handoff_start',False) and not getattr(self,'_remote_start',False):
            self.messagebox.showerror("启动失败", message)

    def _locate_client(self, generation, game_path, launcher_path, mode, recovery=False):
        from src.client_binding import clients_for_executable
        from src.scheduled_client import launch_game, wait_for_client,wait_for_client_ready
        from src.startup_diagnostics import StartupDiagnostics
        from src.app_paths import user_data_dir
        diagnostic=StartupDiagnostics(user_data_dir()/'logs',os.getpid(),generation,
            lambda packet:self.events.put(('client_progress',(generation,packet))))
        diagnostic(dict(phase='finding_client',game_path=game_path))

        guard=None
        client=None
        try:
            if self.closing or generation!=self.launch_generation:return
            if getattr(self, 'start_source', None) in ('component','ocr'):
                from src.box_startup import ensure_box
                ensure_box(lambda: self.closing or generation != self.launch_generation)
            resume_client=getattr(self,'_update_resume_client',None)
            self._update_resume_client=None
            if resume_client is not None:
                if not resume_client.is_alive():raise RuntimeError('更新前绑定的客户端已退出；未改绑或重开游戏')
                client=resume_client
            else:
                if not clients_for_executable(game_path):
                    diagnostic(dict(phase='launching_client',game_path=game_path))
                    guard=launch_game(game_path, launcher_path, mode,require_existing_launcher=recovery,
                                recovery_launch_args=getattr(self,'recovery_launch_args',[]) if recovery else None)
                client = wait_for_client(game_path,cancelled=lambda: self.closing or generation!=self.launch_generation)
            if client is None:
                raise TimeoutError("两分钟内未找到指定路径的炉石窗口")
            diagnostic(dict(phase='client_found',game_pid=client.pid))
            from src.client_session_tools import ClientSessionTools
            ready_reader=ClientSessionTools(client.pid,client.executable,APP_ROOT/'ui/EmberArk.SessionTools.v37.dll','startup_state')
            try:
                from src.startup_ui import continue_startup
                cancelled=lambda:self.closing or generation!=self.launch_generation
                if not wait_for_client_ready(client,ready_reader,cancelled=cancelled,
                    on_login=lambda:continue_startup(client,cancelled),on_status=diagnostic):return
                from src.queue_mode import validate_active_game_mode,configured_queue_mode
                diagnostic(dict(phase='mode_validation',game_pid=client.pid))
                validate_active_game_mode(ready_reader.last_result,configured_queue_mode())
            finally:ready_reader.close()
            previous_health=getattr(self,'recovery_health',None)
            if previous_health is not None:
                previous_health.close()
                if not previous_health.wait_closed(3):raise RuntimeError('旧监测通道尚未释放，暂不启动 Worker')
                self.recovery_health=None
            self.events.put(("client_ready", (generation, client)))
        except Exception as exc:
            import traceback
            diagnostic(dict(phase='failed',game_pid=getattr(client,'pid',None),error=type(exc).__name__+':'+str(exc),traceback=traceback.format_exc()))
            if recovery and client is not None:self.events.put(('recovery_client_error',(generation,client,str(exc))))
            else:self.events.put(("client_error", (generation, str(exc))))
        finally:
            if hasattr(guard,'close'):
                proof=guard.close()
                from src.component_packet_store import PacketPublisher
                PacketPublisher(APP_ROOT/'runtime/recovery-launch-latest.json').publish(dict(
                    at=time.time(),game_pid=getattr(guard,'pid',None),**proof))

    def _start_worker(self, client):
        from src.decision_sources import preflight,StartupDependencyError
        source=getattr(self,"start_source",None) or RECOMMENDATION_SOURCES[self.recommendation_source.get()]
        try:
            preflight(source,APP_ROOT)
        except StartupDependencyError as exc:
            self.automation_requested=False
            self.launch_pending=False
            self.status.set("本地 AI 不可用" if source=="hearthmagician" else "等待炉石盒子")
            self._append("启动前检查未通过："+str(exc))
            self._set_buttons(False)
            return
        from src.client_recovery import ClientExitProbe
        if getattr(self,'recovery_probe',None) is not None:self.recovery_probe.close()
        self.recovery_probe=ClientExitProbe(client)
        if getattr(self,'recovery_health',None) is not None:self.recovery_health.close()
        self.recovery_health=None
        self.automation_requested=True
        import psutil
        args=psutil.Process(client.pid).cmdline()[1:]
        self.recovery_launch_args=args if len(args)==3 and args[:2]==['-launch','-uid'] else []
        native = Path(self.native_dir.get())
        if getattr(sys, "frozen", False):
            command = [str(APP_ROOT / WORKER_EXECUTABLE),
                       "--bot", str(native), str(client.pid),
                       client.executable, self.deck_name.get().strip()]
        else:
            command = [sys.executable, str(Path(__file__).resolve()),
                       "--bot", str(native), str(client.pid),
                       client.executable, self.deck_name.get().strip()]
        env = os.environ.copy()
        env.update(PYTHONUTF8="1", PYTHONUNBUFFERED="1",
                   PYTHONIOENCODING="utf-8")
        selected = getattr(self,'start_source',
                           RECOMMENDATION_SOURCES[self.recommendation_source.get()])
        self._actual_device = ""
        if selected == "hearthmagician" and hasattr(self, "ai_device"):
            self.ai_device.set(getattr(self, "_cuda_status", "正在启动本地 AI"))
        env['HS_SELECTED_RECOMMENDATION_SOURCE'] = selected
        env['EMBERARK_LOG_LEVEL'] = 'INFO'
        try:
            from src.owned_processes import WorkerJob
            self._worker_job = WorkerJob()
            self.process = self._worker_job.spawn(
                command, cwd=str(APP_ROOT), env=env,
                stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT, text=True, encoding="utf8",
                errors="replace", bufsize=1,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            self.last_worker_pid=self.process.pid
            if getattr(self,'telegram',None) and self.telegram.controller.bot and self.telegram.cfg.get("owner"):
                self._send_control("telegram:on")
        except OSError as exc:
            if self._worker_job is not None:
                self._worker_job.close()
                self._worker_job = None
            self.process = None
            self._start_error(str(exc), bool(self.schedule_running_key))
            if self.stop_for_schedule:
                self._finish_scheduled_stop()
            return
        self._set_buttons(True)
        if self.schedule_running_key is not None:
            self.last_schedule_key = self.schedule_running_key
        self.active_source = selected
        self.status.set('运行中 · '+source_label(selected)+' · 后台 MESSAGE 输入')
        self._append(f"自动对战已启动（进程 {self.process.pid}，游戏 PID {client.pid}）。")
        threading.Thread(target=self._read_output, args=(self.process,),
                         daemon=True).start()

    def _read_output(self, process):
        try:
            for line in process.stdout:
                self.events.put(("log", line.rstrip("\r\n")))
        except Exception as exc:
            self.events.put(("log", f"读取日志失败：{exc}"))
        # EOF can precede process termination. Only _poll owns exit detection.

    def _send_control(self, command):
        if self.process is None or self.process.poll() is not None:
            return
        try:
            self.process.stdin.write(command + "\n")
            self.process.stdin.flush()
        except OSError as exc:
            self._append(f"发送停止指令失败：{exc}")

    def _stop_after_game(self):
        self.automation_requested=False
        self.recovery_request=None
        self._after_game_worker = self.process
        self._send_control("stop_after_game")
        self.status.set("本局结束后停止")
        self.after_button.configure(state="disabled")

    def _stop_now(self):
        self._after_game_worker = None
        self.automation_requested=False
        self.recovery_request=None
        self.recovery_pending=False
        if self.applied_schedule_enabled:
            from src.daily_schedule import DailyWindow
            self.last_schedule_key=DailyWindow(self.applied_daily_start,self.applied_daily_end).active_key(datetime.now())
        if self.schedule_running_key is not None and not self.stop_for_schedule:
            self.schedule_running_key = None
        if self.launch_pending:
            self.launch_generation+=1
            self.launch_pending=False
            self.status.set("启动与自动恢复已取消")
            self._set_buttons(False)
            return
        self._send_control("stop_now")
        self.status.set("正在停止…")
        self.stop_requested_at = time.monotonic()
        self.stop_button.configure(state="disabled")

    def _set_buttons(self, running):
        self.start_button.configure(state="disabled" if running else "normal")
        self.after_button.configure(state="normal" if running else "disabled")
        self.stop_button.configure(state="normal" if running else "disabled")

    def _update_status_style(self):
        value = self.status.get()
        if "失败" in value or "异常" in value:
            style = "StatusError.TLabel"
        elif "运行中" in value or "已停止" in value:
            style = "StatusSuccess.TLabel"
        else:
            style = "Status.TLabel"
        self.status_label.configure(style=style)

    def _tick_schedule(self):
        from src.daily_schedule import DailyWindow

        if not self.applied_schedule_enabled and self.schedule_running_key is not None:
            self.schedule_running_key = None
            self.stop_for_schedule = False
        try:
            key = (DailyWindow(self.applied_daily_start,
                               self.applied_daily_end).active_key(
                                   datetime.now())
                   if self.applied_schedule_enabled else None)
        except ValueError:
            key = None
        if self.schedule_running_key is not None and key != self.schedule_running_key:
            self._append("定时时段结束，正在停止自动对战并关闭绑定的客户端。")
            self.stop_for_schedule = True
            self.schedule_running_key = None
            if self.process is not None:
                self._stop_now()
            elif not self.launch_pending:
                self._finish_scheduled_stop()
        elif (key is not None and key != self.last_schedule_key
              and time.monotonic() >= self.next_schedule_attempt
              and self.process is None and not self.launch_pending
              and not self.stop_for_schedule and not self.closing):
            self._start(scheduled=True, schedule_key=key)
        if not self.closing:
            self.root.after(1000, self._tick_schedule)

    def _finish_scheduled_stop(self):
        if self.bound_client is not None:
            client = self.bound_client
            try:
                closed = client.terminate()
                self._append(f"定时结束：{'已关闭' if closed else '已不存在'}绑定的炉石 PID {client.pid}。")
            except Exception as exc:
                self._append(f"关闭绑定的炉石客户端失败：{exc}")
            self.bound_client = None
        self.stop_for_schedule = False
        self.status.set("定时任务已停止，等待下次时段")

    def _telegram_call(self, method, *args):
        page = getattr(self, "telegram", None)
        if page and page.controller.bot:
            try:
                if method == "event":
                    page.event(*args)
                else:
                    getattr(page.controller, method)(*args)
            except Exception as exc:
                page.status.set("远程操作未完成，请重新查询 · " + type(exc).__name__)

    def _append(self, line):
        self._telegram_call("observe", line)
        if line.startswith(("@hb:", "@event:")):
            return
        from src.log_policy import enabled
        level = self._log_filter.classify(line)
        if level == "DEBUG":
            return
        if level == "ERROR" or any(word in line for word in ("失败", "异常", "错误", "超时")):
            tag = "error"
        elif any(word in line for word in ("已启动", "已绑定", "已选择", "已关闭")):
            tag = "success"
        else:
            tag = "muted"
        entry = (line + "\n", tag)
        selected = self.log_level.get()
        # Keep a bounded history per view so INFO chatter cannot evict errors.
        for minimum, history in self._log_history.items():
            if not enabled(level, minimum):
                continue
            trim = history[0][0].count('\n') if len(history) == history.maxlen else 0
            history.append(entry)
            if minimum == selected:
                self._render_log((entry,), trim=trim)

    def _render_log(self, entries, *, reset=False, trim=0):
        self.log.configure(state="normal")
        try:
            if reset:
                self.log.delete("1.0", "end")
            elif trim:
                self.log.delete("1.0", f"{trim + 1}.0")
            if entries:
                self.log.insert("end", *(part for entry in entries for part in entry))
            self.log.see("end")
        finally:
            self.log.configure(state="disabled")

    def _change_log_level(self):
        from web_ui import load_config, save_config
        value = self.log_level.get()
        if value not in self._log_history:
            return
        self._render_log(self._log_history[value], reset=True)
        config = load_config()
        config.pop("name", None)
        config["log_level"] = value
        save_config(config)

    def _tick_recovery(self):
        if getattr(getattr(self,'updates',None),'armed',False):return
        if (not getattr(self,'automation_requested',False) or self.closing
                or self.stop_for_schedule or getattr(self,'_recovery_install_hold',False)
                or not self.recovery_enabled.get()):return
        client=self.bound_client
        if client is None or self.launch_pending:return
        if client.is_alive():
            from src.client_recovery import ClientHealthPoller,WorkerHealthFile
            worker_alive=self.process is not None and self.process.poll() is None
            health=getattr(self,'recovery_health',None)
            if worker_alive:
                if not getattr(health,'in_worker',False) or health.worker_pid!=self.process.pid:
                    if health is not None:health.close()
                    self.recovery_health=WorkerHealthFile(APP_ROOT/'runtime'/f'client-health-{client.pid}.json',client.pid,self.process.pid)
            elif health is None or getattr(health,'in_worker',False):
                if health is not None:health.close()
                self.recovery_health=ClientHealthPoller(client,APP_ROOT/'ui/EmberArk.SessionTools.v37.dll')
            fatal=self.recovery_health.confirmed_fatal()
            if not fatal:return
            if self.recovery_request is None:
                self.recovery_request=dict(old_game_pid=client.pid,old_worker_pid=self.process.pid if self.process else getattr(self,'last_worker_pid',None),executable=client.executable,proof='confirmed_fatal_error_screen')
                self.recovery_due=max(self.recovery_due,time.monotonic()+2)
                self._append('连续确认客户端处于关闭／连接中断页面，准备关闭并重新恢复。')
                if self.process is not None and self.process.poll() is None:
                    self._send_control('stop_now');self.stop_requested_at=time.monotonic()
            if self.process is not None:return
            if self.recovery_request.get('proof')!='confirmed_fatal_error_screen':return
            if not client.terminate():return
            self.recovery_health.close();self.recovery_health=None
            if client.is_alive():return
        if self.recovery_request is None:
            proof=self.recovery_probe.evidence() if self.recovery_probe is not None else None
            if not proof:return
            self.recovery_request=dict(old_game_pid=client.pid,old_worker_pid=self.process.pid if self.process else getattr(self,'last_worker_pid',None),executable=client.executable,proof=proof)
            self.recovery_due=time.monotonic()+2
            self._append('检测到绑定客户端闪退（'+proof+'），准备自动恢复。')
            if self.process is not None and self.process.poll() is None:
                self._send_control('stop_now')
                self.stop_requested_at=time.monotonic()
        if self.process is not None or time.monotonic()<self.recovery_due:return
        if not self.recovery_budget.reserve():
            self._append('自动恢复已暂停：30 分钟内已尝试 3 次，请检查客户端。')
            self.status.set('自动恢复次数已达上限')
            self.automation_requested=False
            return
        self.launch_pending=True;self.recovery_pending=True;self.launch_generation+=1
        self.status.set('正在恢复闪退的客户端…')
        threading.Thread(target=self._locate_client,args=(self.launch_generation,
            self.recovery_request['executable'],self.launcher_exe.get().strip(),self.launch_mode.get(),True),daemon=True).start()

    def _recovery_failed(self, message):
        self.recovery_pending=False
        self.recovery_due=time.monotonic()+self.recovery_budget.retry_delay()
        self._append('自动恢复失败：'+message)
        self.status.set('自动恢复失败，等待重试')

    def _poll(self):
        if self.process is not None and self.process.poll() is not None:
            self.events.put(('exit', self.process))
        while True:
            try:
                kind, value = self.events.get_nowait()
            except queue.Empty:
                break
            if kind == "log":
                if value.startswith("本地 AI 推理设备 · "):
                    self._actual_device = value.split(" · ",1)[1]
                    self.ai_device.set(self._actual_device)
                self._append(value)
            elif kind == "cuda":
                self._cuda_status = value
                actual = getattr(self, "_actual_device", "")
                self.ai_device.set(actual + "\n" + value if actual and "CPU" in actual else actual or value)
            elif kind == "source_ready":
                from src.source_switch import finish_change
                finish_change(self, value)
            elif kind == "telegram":
                self._telegram_call("event", *value)
            elif kind == 'update':
                self.updates.event(*value)
            elif kind=='client_progress':
                generation,packet=value
                if generation!=self.launch_generation or not self.launch_pending:continue
                from src.startup_diagnostics import startup_message
                message=startup_message(packet)
                self.status.set(message);self._append(message)
                path=packet.get('diagnostic_path')
                if path and getattr(self,'_startup_diagnostic_path',None)!=path:
                    self._startup_diagnostic_path=path;self._append('启动诊断日志：'+path)
            elif kind == "client_ready":
                generation, client = value
                if generation != self.launch_generation:
                    continue
                self.launch_pending = False
                if self.recovery_pending:
                    from src.client_recovery import rebind_validation_plan
                    request=self.recovery_request or {}
                    rebind_validation_plan(APP_ROOT/'runtime/special-validation-plan.json',
                        request.get('old_game_pid'),client.pid,request.get('old_worker_pid'))
                    self.recovery_pending=False;self.recovery_request=None
                self.bound_client = client
                self._append(f"已绑定炉石 PID {client.pid}：{client.executable}")
                if self.stop_for_schedule or self.closing:
                    self._finish_scheduled_stop()
                else:
                    self._start_worker(client)
            elif kind == "client_error":
                generation, message = value
                if generation != self.launch_generation:
                    continue
                self.launch_pending = False
                if self.recovery_pending:self._recovery_failed(message)
                else:self._start_error(message, bool(self.schedule_running_key))
                if self.stop_for_schedule:
                    self._finish_scheduled_stop()
            elif kind=='recovery_client_error':
                generation,client,message=value
                if generation!=self.launch_generation:continue
                self.launch_pending=False
                from src.client_recovery import rebind_validation_plan,ClientExitProbe
                request=self.recovery_request or {}
                rebind_validation_plan(APP_ROOT/'runtime/special-validation-plan.json',request.get('old_game_pid'),client.pid,request.get('old_worker_pid'))
                self.bound_client=client
                if self.recovery_probe is not None:self.recovery_probe.close()
                self.recovery_probe=ClientExitProbe(client)
                if getattr(self,'recovery_health',None) is not None:self.recovery_health.close()
                self.recovery_health=None
                self.recovery_request=None
                self._recovery_failed(message)
            elif kind == "exit" and value is self.process:
                code = value.poll()
                if code is None:
                    continue
                after_game = getattr(self, "_after_game_worker", None) is value
                self._after_game_worker = None
                if self._worker_job is not None:
                    self._worker_job.close()
                    self._worker_job = None
                self._append(f"自动对战进程已退出（代码 {code}）。")
                self.process = None
                self.updates.worker_exited(code)
                self.stop_requested_at = None
                stopped = "本局结束，已停止" if after_game else "已停止"
                self.status.set(stopped if code == 0 else "异常退出")
                if code==3:
                    self.automation_requested=False
                    self.recovery_request=None
                    self.status.set('操作回执未确认，已暂停')
                self._set_buttons(False)
                from src.source_switch import after_exit
                after_exit(self, value, code)
                if self.stop_for_schedule:
                    self._finish_scheduled_stop()
        if (self.process is not None and self.stop_requested_at is not None
                and time.monotonic() - self.stop_requested_at > 12
                and self.process.poll() is None):
            self._append("停止超时，正在结束后台进程。")
            if self._worker_job is not None:
                self._worker_job.terminate()
            else:
                self.process.terminate()
            self.stop_requested_at = None
        self._tick_recovery()
        self.updates.tick()
        self._telegram_call("tick")
        if self.closing and self.process is None and not self.launch_pending:
            self.root.destroy()
            return
        self.root.after(250, self._poll)

    def _close(self):
        if getattr(self, "telegram", None):
            self.telegram.close()
        self.automation_requested=False
        if self.process is None and not self.launch_pending:
            self.root.destroy()
            return
        self.closing = True
        self._stop_now()

    def run(self):
        def check_instance():
            lease = getattr(self, '_desktop_instance', None)
            if lease is not None and lease.consume_show():
                self.root.deiconify()
                self.root.lift()
            self.root.after(250, check_instance)
        self.root.after(250, check_instance)
        try:
            self.root.mainloop()
        finally:
            if self._worker_job is not None:
                self._worker_job.close()
                self._worker_job = None


def main(argv):
    if argv and argv[0] == '--desktop-check':
        verification_desktop_bound=False
        name=os.environ.get('EMBERARK_CHECK_DESKTOP','')
        if os.name=='nt' and name:
            if not name.startswith('HearthBeatVerify-') or any(c in name for c in ('/','\\',':')):
                raise ValueError('Invalid verification desktop')
            user32=ctypes.WinDLL('user32',use_last_error=True)
            user32.OpenDesktopW.argtypes=[ctypes.c_wchar_p,ctypes.c_uint32,ctypes.c_bool,ctypes.c_uint32]
            user32.OpenDesktopW.restype=ctypes.c_void_p
            user32.SetThreadDesktop.argtypes=[ctypes.c_void_p]
            user32.GetThreadDesktop.argtypes=[ctypes.c_uint32]
            user32.GetThreadDesktop.restype=ctypes.c_void_p
            user32.GetUserObjectInformationW.argtypes=[ctypes.c_void_p,ctypes.c_int,ctypes.c_void_p,ctypes.c_uint32,ctypes.c_void_p]
            current=user32.GetThreadDesktop(ctypes.windll.kernel32.GetCurrentThreadId())
            desktop_name=ctypes.create_unicode_buffer(256)
            if not user32.GetUserObjectInformationW(current,2,desktop_name,ctypes.sizeof(desktop_name),None):
                raise ctypes.WinError(ctypes.get_last_error())
            if desktop_name.value != name:
                handle=user32.OpenDesktopW(name,0,False,0x01ff)
                if not handle or not user32.SetThreadDesktop(handle):raise ctypes.WinError(ctypes.get_last_error())
            verification_desktop_bound=True
        foreground_before=int(ctypes.windll.user32.GetForegroundWindow()) if os.name=='nt' else None
        ui_scale=float(argv[argv.index('--ui-scale')+1]) if '--ui-scale' in argv else None
        app=DesktopApp(preview=True,background='--background' in argv,ui_scale=ui_scale)
        try:
            if os.environ.get('EMBERARK_CHECK_DESKTOP','').startswith('HearthBeatVerify-'):
                app.root.deiconify()
            app.root.update_idletasks()
            app.statistics_panel.refresh()
            app.root.update_idletasks()
            if '--background' in argv:
                deadline=time.monotonic()+2.5
                while time.monotonic()<deadline:
                    app.root.update()
                    time.sleep(.02)
            report=dict(frozen=bool(getattr(sys,'frozen',False)),title=app.root.title(),version=PRODUCT_VERSION,
                verification_desktop_bound=verification_desktop_bound,
                log_level=app.log_level.get(),queue_modes=list(QUEUE_MODE_LABELS.values()),
                update_check_enabled=app.updates.check_enabled.get(),
                update_auto_enabled=app.updates.auto.get(),
                natural_interaction={**{key:int(value.get()) for key,value in app.natural_emote_limits.items()},
                    'reply_enabled':app.natural_vars['natural_reply_enabled'].get(),
                    'scroll_available':hasattr(app,'natural_scroller')},
                username_input_present=hasattr(app,'name'),
                navigation_width=app.navigation_frame.winfo_width(),
                brand_width=app.brand_label.winfo_width(),
                brand_required_width=app.brand_label.winfo_reqwidth(),
                ui_scale=float(app.root.tk.call('tk','scaling')),
                brand_fits=(app.brand_label.winfo_width()>=app.brand_label.winfo_reqwidth()
                    and app.brand_label.winfo_rootx()+app.brand_label.winfo_width()
                    <=app.navigation_frame.winfo_rootx()+app.navigation_frame.winfo_width()-20),
                foreground_before=foreground_before,
                foreground_after=int(ctypes.windll.user32.GetForegroundWindow()) if os.name=='nt' else None,
                tabs=[app.notebook.tab(tab,'text') for tab in app.notebook.tabs()],
                deck_rows=len(app.statistics_panel.table.get_children()),
                values={key:value.get() for key,value in app.statistics_panel.values.items()},
                account_values={key:value.get() for key,value in app.statistics_panel.account_values.items()})
            if os.name=='nt':
                owner=ctypes.c_ulong()
                ctypes.windll.user32.GetWindowThreadProcessId(ctypes.c_void_p(report['foreground_after']),ctypes.byref(owner))
                report['foreground_owned_by_probe']=owner.value==os.getpid()
            print(json.dumps(report,ensure_ascii=True))
            if len(argv)>1:Path(argv[1]).write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf8')
            return 0
        finally:app.root.destroy()
    if argv and argv[0] == '--rank-snapshot':
        from src.client_rank_reader import read_ranks
        try:
            print(json.dumps({'ranks':read_ranks(int(argv[1]),argv[2])}))
            return 0
        except Exception as exc:
            print(json.dumps({'error':type(exc).__name__+':'+str(exc)}))
            return 1
    if argv and argv[0] == '--box-collector':
        if hasattr(sys.stdout,'reconfigure'):
            sys.stdout.reconfigure(encoding='utf8',line_buffering=True)
        from src.box_component_collector import main as collect_box
        collect_box(*argv[1:])
        return 0
    if argv and argv[0] == "--native-worker":
        from src.message_input_worker import main as run_worker
        return run_worker(argv[1:])
    if argv and argv[0] == "--bot":
        if len(argv) != 5:
            return 2
        return _bot_process(argv[1], int(argv[2]), argv[3], argv[4])
    if argv and argv[0] == "--self-check":
        return _self_check()
    handoff = None
    if argv[:1] == ['--update-handoff']:
        if len(argv) != 2:return 2
        from src.app_paths import user_data_dir
        from src.app_updates import wait_for_handoff
        handoff = wait_for_handoff(user_data_dir(), argv[1], APP_ROOT, PRODUCT_VERSION)
        argv = ['--background']
    if argv and argv!=["--background"]:
        return 2
    from src.desktop_instance import DesktopInstance
    lease = DesktopInstance()
    try:
        if not lease.owner:
            if handoff is not None:raise RuntimeError('更新交接时已有其他控制窗口，未重复启动')
            lease.request_show()
            return 0
        app = DesktopApp(background=bool(argv))
        app._desktop_instance = lease
        if handoff is not None:
            from src.desktop_updates import finish_handoff
            finish_handoff(app, handoff)
        app.run()
    finally:
        lease.close()
    return 0


if __name__ == "__main__":
    if sys.argv[1:2] == ['--desktop-check']:
        # Packaging probes must fail with a report, not a modal error dialog.
        try:
            result = main(sys.argv[1:])
        except Exception:
            import traceback
            if len(sys.argv) > 2:
                Path(sys.argv[2]).with_suffix('.error.txt').write_text(traceback.format_exc(), encoding='utf8')
            result = 1
        raise SystemExit(result)
    raise SystemExit(main(sys.argv[1:]))
