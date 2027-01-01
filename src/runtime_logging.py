"""Persist worker output without buffering an entire turn in a pipe."""
import atexit
from datetime import datetime
import os
from pathlib import Path
import sys
from threading import RLock
from src.log_policy import LogFilter


class StreamRelay:
    def __init__(self, original, stream, lock):
        self.original, self.stream, self.lock = original, stream, lock
        self.encoding = 'utf8'
        self.pending = ''
        self.filter = LogFilter()

    def write(self, text):
        with self.lock:
            self.pending += text
            while '\n' in self.pending:
                line, self.pending = self.pending.split('\n', 1)
                if self.filter.accepts(line):
                    self._write(line + '\n')
            self.flush()
        return len(text)

    def panel_signal(self, packet):
        """Send internal status only to the desktop, regardless of log severity."""
        with self.lock:
            if self.original is not None:
                self.original.write(packet + "\n")
                self.original.flush()

    def _write(self, text):
        self.stream.write(text)
        if self.original is not None:
            self.original.write(text)

    def finish(self):
        with self.lock:
            if self.pending and self.filter.accepts(self.pending):
                self._write(self.pending)
            self.pending = ''
            self.flush()

    def flush(self):
        with self.lock:
            self.stream.flush()
            if self.original is not None:
                self.original.flush()

    def isatty(self):
        return False


def install_session_log(directory):
    path = Path(directory)
    path.mkdir(parents=True, exist_ok=True)
    target = path / f'worker-{os.getpid()}-{datetime.now():%Y%m%d-%H%M%S}.log'
    stream = target.open('a', encoding='utf8', buffering=1)
    original_out, original_err = sys.stdout, sys.stderr
    lock = RLock()
    out = sys.stdout = StreamRelay(original_out, stream, lock)
    err = sys.stderr = StreamRelay(original_err, stream, lock)

    def close():
        with lock:
            out.finish()
            err.finish()
            if sys.stdout is out: sys.stdout = original_out
            if sys.stderr is err: sys.stderr = original_err
            stream.close()

    atexit.register(close)
    return target
