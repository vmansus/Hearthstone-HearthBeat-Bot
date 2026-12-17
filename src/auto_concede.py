"""Threshold confirmation and bounded concession, independent of player turns."""
import math
import time


class AutoConcede:
    def __init__(self, clock=time.monotonic, retry_interval=3.0, max_attempts=3, max_defer_seconds=15.0):
        self.clock = clock
        self.retry_interval = retry_interval
        self.max_attempts = max_attempts
        self.max_defer_seconds = max_defer_seconds
        self.generation = None
        self.reset()

    def reset(self):
        self.reason = None
        self.low_readings = 0
        self.requested = False
        self.failed = False
        self.submitted = False
        self.confirmed = False
        self.receipt_match_key = None
        self.attempts = 0
        self.next_attempt = 0.0
        self.deferred_since = None

    def bind(self, generation):
        if generation != self.generation:
            self.generation = generation
            self.reset()

    @property
    def active(self):
        return self.requested and not self.failed and not self.confirmed

    def observe(self, value, threshold):
        if self.requested or self.failed:
            return False
        if value is None or isinstance(value, bool) or not math.isfinite(value) or not 0 <= value <= 100:
            self.low_readings = 0
            return False
        self.low_readings = self.low_readings + 1 if value <= threshold else 0
        if self.low_readings >= 2:
            self.requested = True
            self.reason = 'winrate'
            return True
        return False

    def step(self, submit):
        if not self.active or self.clock() < self.next_attempt:
            return None
        if self.attempts >= self.max_attempts:
            self.failed = True
            return 'failed'
        self.attempts += 1
        self.next_attempt = self.clock() + self.retry_interval
        result = submit()
        if result is None:
            # The native menu explicitly reported no input while temporarily
            # disabled. Do not spend an actual attempt on an animation boundary.
            self.attempts -= 1
            now = self.clock()
            if self.deferred_since is None:self.deferred_since = now
            if now-self.deferred_since >= self.max_defer_seconds:
                self.failed = True
                return 'failed'
            self.next_attempt = now + .25
            return 'deferred'
        self.deferred_since = None
        if result:
            self.submitted = True
            return 'submitted'
        return 'menu_unconfirmed'
