"""Keep only this worker's recommendation collector alive."""
from pathlib import Path
import subprocess
import time
from threading import Event,Thread
from src.collector_connection import ConnectionRecovery,connection_notice


class CollectorSupervisor:
    def __init__(self,command,log_path,notify=print,spawn=subprocess.Popen,clock=time.monotonic):
        self.command=command
        self.log_path=Path(log_path)
        self.notify=notify
        self.spawn=spawn
        self.process=None
        self.stopped=Event()
        self.thread=None
        self.clock=clock
        self.retry=ConnectionRecovery(roots=[])
        self.started_at=0

    def tick(self):
        if self.stopped.is_set():return
        now=self.clock()
        if self.process is not None and self.process.poll() is None:
            if now-self.started_at>=10:self.retry.connected()
            return
        if self.process is not None:
            status=self.retry.failure(RuntimeError(f'采集器退出（代码 {self.process.returncode}）'),now)
            self.process=None
            self.notify(connection_notice(status))
        if not self.retry.ready(now):return
        try:
            with self.log_path.open('a',encoding='utf8') as stream:
                self.process=self.spawn(self.command,stdin=subprocess.PIPE,stdout=stream,
                    stderr=subprocess.STDOUT,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
            self.started_at=now
        except OSError as exc:
            self.notify(connection_notice(self.retry.failure(exc,now)))

    def start_monitor(self):
        def watch():
            while not self.stopped.wait(.5):
                try:self.tick()
                except Exception as exc:self.notify('采集器恢复失败：'+str(exc))
        self.thread=Thread(target=watch,name='box-collector-supervisor',daemon=True)
        self.thread.start()

    def close(self):
        self.stopped.set()
        if self.thread is not None:self.thread.join(2)
        if self.process is not None and self.process.poll() is None:
            try:
                self.process.stdin.write(b'stop\n');self.process.stdin.flush()
                self.process.wait(8)
            except (OSError,AttributeError,ValueError,subprocess.TimeoutExpired):pass
        if self.process is not None and self.process.poll() is None:
            self.process.terminate()
            try:self.process.wait(3)
            except subprocess.TimeoutExpired:self.process.kill()
