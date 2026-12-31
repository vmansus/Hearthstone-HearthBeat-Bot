"""Bounded post-match account reads, independent of input and rank failures."""
from threading import Lock
import time


class AccountProgress:
    def __init__(self, store, client_key, pid, executable, notify=print):
        self.store, self.client_key = store, client_key
        self.pid, self.executable, self.notify = pid, executable, notify
        self.lock = Lock()
        self.generation = 0
        self.pending = False
        self.retry_at = 0.
        self.failures = 0
        self.followup = False

    def request(self, *, followup=False):
        with self.lock:
            self.generation += 1
            self.pending = True
            self.retry_at = 0.
            self.failures = 0
            self.followup = followup

    def poll(self):
        from src.client_account_reader import read_account
        with self.lock:
            if not self.pending or self.pid is None or time.monotonic() < self.retry_at:
                return False
            generation = self.generation
        try:
            snapshot = read_account(self.pid, self.executable)
            self.store.update_account(self.client_key, snapshot)
            error = bool(snapshot.get('errors')) or any(
                snapshot.get(key) is None for key in ('gold','pass_level','track_id'))
        except Exception as exc:
            snapshot = {'errors': {'gold': str(exc), 'pass_level': str(exc)}}
            self.store.update_account(self.client_key, snapshot)
            error = True
        exhausted = False
        with self.lock:
            # A new match/menu request arriving during the read must survive.
            if generation != self.generation:
                return not error
            if error:
                self.failures += 1
                if self.failures >= 5:
                    self.pending = False
                    exhausted = True
                else:
                    self.retry_at = time.monotonic() + min(30, 2 ** self.failures)
            elif self.followup:
                # Rewards may arrive after the initial result. One delayed read,
                # never a high-frequency poll, catches that settlement update.
                self.followup = False
                self.retry_at = time.monotonic() + 6
            else:
                self.pending = False
        if exhausted:
            self.notify('通行证与金币暂未完整读取，已保留上次数据；下次结算再刷新。')
        return not error
