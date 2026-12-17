"""Read server game-end receipts without waiting for rendered animation tasks."""
from power_log import find_latest_power_log


class ConcedeReceipt:
    def __init__(self, log_root):
        self.log_root = log_root
        self.path = None
        self.offset = 0
        self.partial = b''
        self.match_key = None
        self.complete = False
        self.conceded = False

    def poll(self):
        path = find_latest_power_log(self.log_root)
        if path is None: return self
        if path != self.path or path.stat().st_size < self.offset:
            self.path, self.offset, self.partial = path, 0, b''
            self.match_key = None
            self.complete = self.conceded = False
        with path.open('rb') as stream:
            stream.seek(self.offset)
            raw = self.partial + stream.read()
        start = self.offset - len(self.partial)
        self.offset += len(raw) - len(self.partial)
        raw, separator, self.partial = raw.rpartition(b'\n')
        if not separator:
            self.partial = raw + self.partial
            return self
        marker = b'GameState.DebugPrintPower() - CREATE_GAME'
        latest = raw.rfind(marker)
        if latest >= 0:
            self.match_key = (str(path), start + latest)
            self.complete = self.conceded = False
            raw = raw[latest:]
        for line in raw.splitlines():
            if b'GameState.DebugPrintPower() - ' not in line: continue
            if b'tag=PLAYSTATE value=CONCEDED' in line: self.conceded = True
            if b'tag=STATE value=COMPLETE' in line: self.complete = True
        return self
