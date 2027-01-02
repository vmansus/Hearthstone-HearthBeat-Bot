"""Desktop update controls; downloads never run on the Tk event loop."""
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
import time

from src.app_identity import PRODUCT_VERSION
from src.app_paths import user_data_dir
from src.app_updates import (CHECK_INTERVAL, UpdateService, atomic_json,
                            handoff_payload, validate_staged, version_key)


class DesktopUpdates:
    def __init__(self, app, config):
        self.app = app
        self.check_enabled = app.tk.BooleanVar(value=bool(config.get('update_check_enabled', True)))
        self.auto = app.tk.BooleanVar(value=bool(config.get('update_auto_enabled', False)))
        self.prereleases = app.tk.BooleanVar(value=bool(config.get('update_prereleases', '-' in PRODUCT_VERSION)))
        self.status = app.tk.StringVar(value='当前版本 ' + PRODUCT_VERSION)
        self.service = UpdateService(user_data_dir(), PRODUCT_VERSION)
        self.busy = self.armed = self.stop_sent = False
        self.release = self.staged = None
        self.next_check = 0.
        self.failed_worker = False
        self.restore_pending = (user_data_dir() / 'updates/staged.json').is_file()
        self.entry_pending=bool(getattr(sys,'frozen',False) and not getattr(app,'preview',False))

    def repair_entry(self,automatic=False):
        if self.busy or self.armed:return
        from src.stable_entry import ensure_entry,verification_shortcuts
        application=Path(sys.executable).resolve().parent
        self._job('entry_ready',lambda:ensure_entry(application,user_data_dir(),verification_shortcuts(),repair_shortcuts=not automatic))

    def preferences(self):
        return dict(update_check_enabled=self.check_enabled.get(),
            update_auto_enabled=self.auto.get(), update_prereleases=self.prereleases.get())

    def _job(self, operation, work):
        if self.busy or self.app.closing:
            return
        self.busy = True
        def run():
            try:
                self.app.events.put(('update', (operation, work(), None)))
            except Exception as error:
                self.app.events.put(('update', (operation, None, str(error))))
        threading.Thread(target=run, name='release-' + operation, daemon=True).start()

    def check(self):
        if self.busy or self.armed:
            return
        self.status.set('正在检查 GitHub 更新…')
        self.next_check = time.monotonic() + CHECK_INTERVAL
        include = self.prereleases.get()
        self._job('checked', lambda: self.service.check(include))

    def download(self):
        if self.release is None or self.busy or self.armed:
            return
        self.status.set('正在后台下载 ' + self.release.version + '…')
        last = [-1]
        def progress(percent):
            # Coalesce repeated samples without hiding an entire 10% interval.
            rounded = int(percent)
            if rounded != last[0]:
                last[0] = rounded
                self.app.events.put(('update', ('progress', rounded, None)))
        def phase(message):self.app.events.put(('update',('phase',message,None)))
        self._job('prepared', lambda: self.service.prepare(self.release, progress, phase))

    def event(self, operation, value, error):
        if operation=='phase':
            self.status.set(value);self.app._append(value)
            return
        if operation == 'progress':
            self.status.set('文件准备完成，正在自检新版；当前对局继续运行' if value>=100 else '后台准备更新：' + str(value) + '%；当前对局继续运行')
            return
        self.busy = False
        if error:
            if operation=='entry_ready':
                self.app._append('固定启动入口未完成：'+error+'；可在“程序更新”中重试修复。')
                return
            self.status.set('更新未完成，继续使用当前版本；详情见运行日志')
            self.app._append('更新未完成，未替换当前程序：' + error)
            return
        if operation=='entry_ready':
            self.app._append('固定启动入口已准备：'+value['launcher'])
        elif operation == 'checked':
            self.release = value
            if value is None:
                self.status.set('当前已是所选通道的最新版本：' + PRODUCT_VERSION)
            else:
                self.status.set('有更新可用：' + value.version + '；可后台下载')
                self.app._append('有更新可用：' + value.version + '，可在“程序更新”中下载。')
                if self.auto.get():
                    self.download()
        elif operation in ('prepared', 'restored'):
            if value is None:return
            self.staged = value
            transfer=value.get('transfer')
            if transfer:
                self.app._append('增量更新：下载 %d 个文件（%.2f MiB），本地复用 %d 个文件（%.2f MiB）。' % (
                    transfer['downloaded_files'],transfer['downloaded_bytes']/1024**2,
                    transfer['reused_files'],transfer['reused_bytes']/1024**2))
            self.status.set(value['version'] + ' 已校验并准备完成；可在本局结束后应用')
            if self.auto.get():
                self.apply()

    def apply(self):
        if self.staged is None or self.busy or self.armed:
            return
        self.armed = True
        self.failed_worker = False
        self.status.set('新版已准备；等待本局自然结束后切换')

    def worker_exited(self, code):
        if self.armed and code != 0:
            self.armed = self.stop_sent = False
            self.failed_worker = True
            self.app.automation_requested = False
            self.status.set('Worker 异常退出；新版保留，等待手动应用，不自动恢复对局')

    def tick(self):
        app = self.app
        if app.closing:
            return
        if getattr(self,'entry_pending',False) and not self.busy and not self.armed:
            self.entry_pending=False;self.repair_entry(automatic=True);return
        if getattr(self,'restore_pending',False) and not self.busy and not self.armed:
            self.restore_pending=False
            def restore():
                staged=json.loads((user_data_dir()/'updates/staged.json').read_text(encoding='utf8'))
                return validate_staged(user_data_dir(),staged) if version_key(staged['version'])>version_key(PRODUCT_VERSION) else None
            self._job('restored',restore)
            return
        if self.armed:
            if app.launch_pending or app.recovery_pending:
                return
            if app.process is not None:
                if app.process.poll() is None and not self.stop_sent:
                    app._send_control('stop_after_game')
                    self.stop_sent = True
                    app._append('更新已准备：本局自然结束后切换新版，再继续下一局。')
                return
            try:
                self._handoff()
            except Exception as error:
                self.armed = self.stop_sent = False
                self.status.set('切换失败，旧版仍保留：' + str(error))
                app._append('更新切换失败：' + str(error))
            return
        if self.check_enabled.get() and not self.busy and time.monotonic() >= self.next_check:
            self.check()

    def _handoff(self):
        import psutil
        app = self.app
        # No Worker may survive the controller handoff.
        if app.process is not None or app._worker_job is not None:
            raise RuntimeError('Worker 尚未退出')
        staged = validate_staged(user_data_dir(), self.staged)
        if version_key(staged['version']) <= version_key(PRODUCT_VERSION):
            raise ValueError('拒绝回退到旧版本')
        client = app.bound_client
        packet = handoff_payload(staged, os.getpid(), psutil.Process().create_time(),
            Path(sys.executable).resolve().parent,
            app.automation_requested and not app.stop_for_schedule,
            client.pid if client else None, client.executable if client else '', app.schedule_running_key)
        packet['last_schedule_key'] = str(app.last_schedule_key) if app.last_schedule_key is not None else None
        packet['game_created'] = client.created_at if client else None
        packet['visible'] = app.root.state() == 'normal'
        atomic_json(user_data_dir() / 'updates/handoff.json', packet)
        environment = os.environ.copy()
        environment['PYINSTALLER_RESET_ENVIRONMENT'] = '1'
        environment['EMBERARK_DATA_DIR'] = str(user_data_dir())
        subprocess.Popen([str(Path(staged['application']) / 'EmberArk.exe'),
            '--update-handoff', packet['token']], cwd=staged['application'], env=environment,
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        app.closing = True
        # The owning poll loop destroys Tk exactly once, then releases its lease.


def finish_handoff(app, packet):
    """Called by the new controller after the old controller released its lease."""
    from src.client_binding import clients_for_executable
    from src.daily_schedule import DailyWindow
    from datetime import datetime, date
    app.last_schedule_key = date.fromisoformat(packet['last_schedule_key']) if packet.get('last_schedule_key') else None
    app.root.update_idletasks()
    if packet.get('visible') and os.name == 'nt':
        import win32gui, win32con
        hwnd = win32gui.GetAncestor(app.root.winfo_id(), 2)
        win32gui.ShowWindow(hwnd, win32con.SW_SHOWNOACTIVATE)
    pointer='active-files.json' if packet['staged'].get('mode')=='files' else 'active.json'
    atomic_json(user_data_dir() / 'updates' / pointer, packet['staged'])
    atomic_json(user_data_dir() / 'updates/handoff-complete.json',
                dict(version=PRODUCT_VERSION, at=time.time(), pid=os.getpid()))
    app.updates.status.set('已切换到 ' + PRODUCT_VERSION + '；配置和战绩已保留')
    app._append('更新完成：' + PRODUCT_VERSION + '；未操作真实鼠标。')
    if not packet.get('resume'):
        return
    scheduled_key = date.fromisoformat(packet['schedule_key']) if packet.get('schedule_key') else None
    if scheduled_key and (not app.applied_schedule_enabled or
            DailyWindow(app.applied_daily_start, app.applied_daily_end).active_key(datetime.now()) != scheduled_key):
        app._append('更新完成，但原定时任务已截止，保持停止。')
        return
    if app.game_exe.get().strip().casefold() != packet['game_executable'].casefold():
        app._append('客户端配置已变化，保持停止，未绑定其他客户端。')
        return
    candidates=[c for c in clients_for_executable(packet['game_executable']) if c.pid==packet.get('game_pid')
        and (packet.get('game_created') is None or abs(c.created_at-packet['game_created'])<.01)]
    if len(candidates)!=1:
        app._append('原绑定客户端已退出，更新后保持停止，未启动游戏。')
        return
    app._update_resume_client=candidates[0]
    app.root.after(500, lambda: app._start(scheduled=bool(scheduled_key), schedule_key=scheduled_key))
