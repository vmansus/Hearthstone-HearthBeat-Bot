"""Bound connection retries and quarantine only a failed Frida helper cache."""
import errno
import os
from pathlib import Path
import re
import tempfile


class ConnectionRecovery:
    MAX_FAILURES = 6

    def __init__(self, roots=None):
        if roots is None:
            roots = [tempfile.gettempdir()]
            if os.environ.get('LOCALAPPDATA'):
                roots.append(Path(os.environ['LOCALAPPDATA']) / 'Temp')
        self.roots = {Path(root).resolve() for root in roots}
        self.attempts = 0
        self.next_attempt = 0
        self.blocked = False
        self.repaired = set()
        self.status = {'state': 'connecting'}

    def ready(self, now):
        return not self.blocked and now >= self.next_attempt

    def connected(self):
        self.attempts = 0
        self.next_attempt = 0
        self.blocked = False
        self.status = {'state': 'connected'}

    def _cache(self, error):
        if type(error).__name__ not in ('PermissionDeniedError', 'PermissionError'):
            return None
        match = re.search(r'error moving file (.+[\\/]frida-helper-(?:x86_64|x86|arm64)'
                          r'\.exe\.[0-9a-f]{12}): Permission denied', str(error))
        if not match:
            return None
        cache = Path(match[1]).parent
        if (not re.fullmatch(r'frida-[0-9]+\.[0-9]+\.[0-9]+-[0-9a-f]{16}', cache.name)
                or cache.is_symlink() or cache.is_junction()):
            return None
        # GetTempPath may return an 8.3 alias (RUNNER~1). Compare canonical
        # parents on both sides, then mutate only the canonical direct child.
        cache = cache.resolve()
        if cache.parent not in self.roots or not cache.is_dir():
            return None
        return cache

    def failure(self, error, now):
        self.attempts += 1
        code = 'connection_failed'
        message = '盒子采集连接失败'
        recovery_error = None
        backup = None
        try:
            cache = self._cache(error)
        except OSError:
            # A failed path/ACL inspection must not crash the collector and
            # let its supervisor defeat the retry budget by respawning it.
            cache = None
        if cache is not None:
            code = 'helper_cache_conflict'
            message = '采集辅助文件缓存冲突，Windows 拒绝替换正在使用的文件'
            # A fixed sibling name persists the budget across collector restarts.
            # Never overwrite/delete it, alter loaded files, or kill helpers.
            backup = cache.with_name(cache.name + '.hearthbeat-recovery')
            if cache in self.repaired or backup.exists():
                self.blocked = True
                recovery_error = '缓存已恢复过一次；保留现场，停止重复生成辅助文件'
            else:
                self.repaired.add(cache)
                try:
                    cache.rename(backup)
                    message += '；旧目录已保留，下一次连接将重新生成缓存'
                except OSError as exc:
                    self.blocked = True
                    recovery_error = f'无法移开缓存（{type(exc).__name__}）；请在任务停止后检查目录权限或文件占用'
        if ((isinstance(error, OSError) and (error.errno == errno.ENOSPC
                                            or getattr(error, 'winerror', None) == 112))
                or any(text in str(error).lower() for text in
                       ('no space left on device', 'not enough space on the disk'))):
            code = 'disk_full'
            message = '磁盘空间不足，无法启动盒子采集器；请清理空间后重新启动自动任务'
            self.blocked = True
        if self.attempts >= self.MAX_FAILURES:
            self.blocked = True
        delay = min(2 ** (self.attempts - 1), 30)
        self.next_attempt = now + delay
        self.status = dict(state='blocked' if self.blocked else 'backoff',
                           code=code, message=message, attempts=self.attempts,
                           retry_seconds=None if self.blocked else delay,
                           detail=f'{type(error).__name__}: {error}',
                           recovery_error=recovery_error,
                           preserved_cache=str(backup) if backup else None)
        return self.status


def connection_notice(status):
    message = status.get('message', '盒子采集连接失败')
    if status.get('code') == 'connection_failed' and status.get('detail'):
        message += '：' + status['detail'][:300]
    if status.get('recovery_error'):
        message += '；' + status['recovery_error']
    if status.get('state') == 'blocked':
        return message + '。自动重连已暂停，修复环境后请重新启动自动任务；当前游戏不会关闭。'
    return message + f"；{status.get('retry_seconds', 1)} 秒后重试（第 {status.get('attempts', 1)} 次失败）。"
