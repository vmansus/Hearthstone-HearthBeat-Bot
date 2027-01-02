"""Per-worker metrics keyed by the end offset of the PowerTaskList game header."""
from collections import Counter, OrderedDict
from threading import Lock

_lock = Lock()
_frames = OrderedDict()
_runtime = {}


def configure(model, digest, profile, device):
    with _lock:
        _runtime.update(model=model, digest=digest, profile=profile, device=device)


def count(match, **values):
    if not match:
        return
    with _lock:
        bucket = _frames.setdefault(str(match), Counter())
        bucket.update(values)
        while len(_frames) > 8:
            _frames.popitem(last=False)


def snapshot(match, source):
    with _lock:
        if source != "hearthmagician":
            return {}
        return {**_runtime, **_frames.get(str(match), {})}
