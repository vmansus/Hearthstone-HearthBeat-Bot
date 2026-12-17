"""Track client-side Power.log task completion before clicking moving cards."""
import re
import time
from pathlib import Path
from power_log import find_latest_power_log


class ClientAnimationReader:
    def __init__(self,log_root,clock=time.monotonic,settle_seconds=.08):
        self.log_root=Path(log_root)
        self.clock=clock
        self.settle_seconds=settle_seconds
        self.path=None
        self.offset=0
        self.active=None
        self.ended_at=None

    def ready(self):
        path=find_latest_power_log(self.log_root)
        if path is None:return False
        try:
            if path!=self.path or path.stat().st_size<self.offset:
                self.path=path;self.offset=0;self.active=None;self.ended_at=None
            with path.open('rb') as stream:
                stream.seek(self.offset)
                for raw in stream:
                    if not raw.endswith(b'\n'):break
                    self.offset=stream.tell()
                    text=raw.decode('utf8',errors='replace')
                    if 'GameState.DebugPrintPower() - CREATE_GAME' in text:
                        self.active=None;self.ended_at=None
                    if m:=re.search(r'PowerProcessor.PrepareHistoryForCurrentTaskList\(\) - m_currentTaskList=(\d+)',text):
                        self.active=m[1]
                    elif m:=re.search(r'PowerProcessor.EndCurrentTaskList\(\) - m_currentTaskList=(\d+)',text):
                        if self.active==m[1]:
                            self.active=None;self.ended_at=self.clock()
            return self.active is None and (self.ended_at is None or
                self.clock()-self.ended_at>=self.settle_seconds)
        except OSError:return False
