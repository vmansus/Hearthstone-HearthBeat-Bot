"""Shared game coordinates in the Windows virtual desktop's physical pixels."""

from contextlib import contextmanager
import ctypes
from ctypes import wintypes
from dataclasses import dataclass


# The original action coordinates describe the game client in this layout.
REFERENCE_WIDTH = 1920
REFERENCE_HEIGHT = 1080
PER_MONITOR_AWARE_V2 = ctypes.c_void_p(-4)


class WindowUnavailable(RuntimeError):
    """A game window or an expected point is temporarily unavailable."""


@contextmanager
def physical_coordinates():
    """Use the same physical coordinates for screenshots, hit tests and input."""
    set_context = ctypes.windll.user32.SetThreadDpiAwarenessContext
    set_context.argtypes = (ctypes.c_void_p,)
    set_context.restype = ctypes.c_void_p
    previous = set_context(PER_MONITOR_AWARE_V2)
    if not previous:
        raise WindowUnavailable("无法读取当前显示器的物理像素坐标")
    try:
        yield
    finally:
        set_context(previous)


@dataclass(frozen=True)
class WindowGeometry:
    handle: int
    rect: tuple[int, int, int, int]
    dpi: int

    @property
    def size(self):
        left, top, right, bottom = self.rect
        return right - left, bottom - top

    def screen_point(self, x, y):
        """Project a reference-layout point into the current game client."""
        width, height = self.size
        left, top, _, _ = self.rect
        return (left + min(width - 1, round(x * width / REFERENCE_WIDTH)),
                top + min(height - 1, round(y * height / REFERENCE_HEIGHT)))

    def client_point(self, x, y):
        """Map a reference point into the centered 16:9 game content area."""
        width, height = self.size
        scale = min(width / REFERENCE_WIDTH, height / REFERENCE_HEIGHT)
        px = round(width / 2 + (x - REFERENCE_WIDTH / 2) * scale)
        py = round(height / 2 + (y - REFERENCE_HEIGHT / 2) * scale)
        return (max(0, min(width - 1, px)),
                max(0, min(height - 1, py)))


def read_window_geometry(hwnd):
    import pywintypes
    import win32gui

    with physical_coordinates():
        if not hwnd or not win32gui.IsWindowVisible(hwnd) or win32gui.IsIconic(hwnd):
            raise WindowUnavailable("炉石传说窗口暂不可见")
        try:
            left, top, right, bottom = win32gui.GetClientRect(hwnd)
            origin = win32gui.ClientToScreen(hwnd, (left, top))
            end = win32gui.ClientToScreen(hwnd, (right, bottom))
        except (OSError, pywintypes.error) as exc:
            raise WindowUnavailable("读取窗口尺寸失败") from exc
        if end[0] <= origin[0] or end[1] <= origin[1]:
            raise WindowUnavailable("窗口客户区为空")
        get_dpi = ctypes.windll.user32.GetDpiForWindow
        get_dpi.argtypes = (wintypes.HWND,)
        get_dpi.restype = wintypes.UINT
        dpi = get_dpi(hwnd)
        if not dpi:
            raise WindowUnavailable("窗口已关闭或正在切换显示器")
        return WindowGeometry(hwnd, (*origin, *end), dpi)
