"""Atomic snapshots shared by the collector and recommendation reader."""
import json
import os
from pathlib import Path
import threading


def replace_packet(temp, destination):
    if os.name == 'nt' and destination.exists():
        import ctypes
        kernel32 = ctypes.WinDLL('kernel32', use_last_error=True)
        replace = kernel32.ReplaceFileW
        replace.argtypes = (ctypes.c_wchar_p, ctypes.c_wchar_p, ctypes.c_wchar_p,
                            ctypes.c_uint32, ctypes.c_void_p, ctypes.c_void_p)
        replace.restype = ctypes.c_int
        if not replace(str(destination), str(temp), None, 0, None, None):
            raise ctypes.WinError(ctypes.get_last_error())
    else:
        os.replace(temp, destination)


def read_packet(path):
    if os.name != 'nt':
        return json.loads(Path(path).read_text(encoding='utf8'))
    import msvcrt
    import win32con
    import win32file
    import pywintypes
    # Ordinary Python open() denies replacement while the handle is open.
    try:
        handle = win32file.CreateFile(
            str(path), win32con.GENERIC_READ,
            win32con.FILE_SHARE_READ | win32con.FILE_SHARE_WRITE | win32con.FILE_SHARE_DELETE,
            None, win32con.OPEN_EXISTING, win32con.FILE_ATTRIBUTE_NORMAL, None)
    except pywintypes.error as exc:
        import ctypes
        raise ctypes.WinError(exc.winerror) from exc
    try:
        fd = msvcrt.open_osfhandle(int(handle), os.O_RDONLY | os.O_BINARY)
    except Exception:
        handle.Close()
        raise
    handle.Detach()  # fd now owns the Windows handle.
    with os.fdopen(fd, 'r', encoding='utf8') as stream:
        return json.load(stream)


class PacketPublisher:
    """Retain the latest packet through transient Windows sharing violations."""
    def __init__(self, path):
        self.path = Path(path)
        self.pending = None
        self.lock = threading.Lock()

    def publish(self, packet):
        with self.lock:
            self.pending = json.dumps(packet, ensure_ascii=False)
            return self._flush()

    def flush(self):
        with self.lock:
            return self._flush()

    def _flush(self):
        if self.pending is None:
            return True
        temp = self.path.with_suffix('.tmp')
        try:
            try:
                temp.write_text(self.pending, encoding='utf8')
            except FileNotFoundError:
                # Fresh installs and updates deliberately omit runtime data.
                self.path.parent.mkdir(parents=True, exist_ok=True)
                temp.write_text(self.pending, encoding='utf8')
            replace_packet(temp, self.path)
        except OSError as exc:
            # Retry on the collector tick; do not drop the recommendation or
            # hold up callback delivery with a long retry/sleep loop.
            if (isinstance(exc, PermissionError) or
                    getattr(exc, 'winerror', None) in (5, 32, 33, 1175, 1176, 1177)):
                return False
            raise
        self.pending = None
        return True
