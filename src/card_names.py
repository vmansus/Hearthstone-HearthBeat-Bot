"""Offline card-name lookup with validated metadata reloads."""
import json
from pathlib import Path
import threading


class CardNameIndex:
    def __init__(self, path):
        self.path = Path(path)
        self._stamp = None
        self._cards = {}
        self._lock = threading.RLock()

    def _read(self):
        with self._lock:
            try:
                stat = self.path.stat()
                stamp = (stat.st_mtime_ns, stat.st_size)
                if stamp == self._stamp:
                    return self._cards
                rows = json.loads(self.path.read_text(encoding='utf8'))
                if not isinstance(rows, list):
                    raise ValueError('Card metadata must be a list')
                cards = {}
                for row in rows:
                    if not isinstance(row, dict) or not isinstance(row.get('id'), str):
                        raise ValueError('Invalid card record')
                    cards[row['id']] = row
            except (OSError, ValueError):
                return self._cards
            self._cards, self._stamp = cards, stamp
            return cards

    def cards(self):
        return dict(self._read())

    def name(self, card_id):
        if not card_id:
            return 'Unknown'
        return self._read().get(card_id, {}).get('name') or 'Unknown:' + str(card_id)
