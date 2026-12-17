"""Compatibility entry points backed by one thread-safe application logger."""
import time
from pathlib import Path
from threading import RLock
from constants import constants as settings
from src.log_policy import enabled, normalized_level
import os

_streams = {}
_lock = RLock()


def set_log_level(value):
    value = normalized_level(value)
    os.environ['EMBERARK_LOG_LEVEL'] = value
    settings.DEBUG_PRINT = value == 'DEBUG'
    settings.DEBUG_FILE_WRITE = value == 'DEBUG'


def print_info_init(directory='log'):
    with _lock:
        print_info_close()
        path = Path(directory)
        path.mkdir(parents=True, exist_ok=True)
        for level in ('ERROR', 'WARN', 'DEBUG', 'SYS', 'INFO'):
            _streams[level] = (path / f'{level.lower()}_log.txt').open(
                'a', encoding='utf8', buffering=1)


def print_info_close():
    with _lock:
        for stream in _streams.values():
            stream.close()
        _streams.clear()


def current_time():
    return time.strftime('%H:%M:%S', time.localtime())


def _emit(level, message):
    if not enabled('INFO' if level == 'SYS' else level):
        return
    line = f'[{current_time()} {level}] {message}'
    with _lock:
        if getattr(settings, level + '_PRINT', False):
            print(line, flush=True)
        stream = _streams.get(level)
        if stream is not None and getattr(settings, level + '_FILE_WRITE', False):
            stream.write(line + '\n')


def error_print(message): _emit('ERROR', message)
def warn_print(message): _emit('WARN', message)
def debug_print(message=''): _emit('DEBUG', message)
def sys_print(message): _emit('SYS', message)
def info_print(message): _emit('INFO', message)
