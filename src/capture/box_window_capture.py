"""Read the composited game window, including the docked HSAng panels."""

import ctypes
from ctypes import wintypes
from threading import Condition
from time import monotonic

import numpy as np

from src.capture.desktop_capture import CaptureEnvironmentError, DesktopCapture, _scan_width
from src.window_geometry import WindowUnavailable, read_window_geometry


def _frame_bounds(hwnd):
    # DWM's extended frame is returned in physical pixels, as are WGC frames.
    bounds = wintypes.RECT()
    extended_frame_bounds = 9
    result = ctypes.windll.dwmapi.DwmGetWindowAttribute(
        wintypes.HWND(hwnd), extended_frame_bounds, ctypes.byref(bounds),
        ctypes.sizeof(bounds))
    if result != 0:
        raise CaptureEnvironmentError("window_frame_bounds_unavailable")
    return bounds.left, bounds.top, bounds.right, bounds.bottom


class WindowFrames:
    """Hold one WGC session and deliver fresh frames."""

    def __init__(self):
        self.ready = Condition()
        self.hwnd = None
        self.session = None
        self.latest = None
        self.closed = False

    def read(self, hwnd, timeout=1.5):
        if self.hwnd != hwnd or self.closed:
            self.close()
            self._open(hwnd)

        def fresh():
            return self.latest is not None and monotonic() - self.latest[0] <= timeout

        with self.ready:
            arrived = self.ready.wait_for(lambda: fresh() or self.closed, timeout)
            if not arrived or self.closed:
                raise CaptureEnvironmentError("window_frame_unavailable")
            _, pixels = self.latest
            self.latest = None
            return pixels

    def _open(self, hwnd):
        try:
            from windows_capture import WindowsCapture
        except ImportError as exc:
            raise CaptureEnvironmentError("windows_capture_dependency_missing") from exc
        self.hwnd = hwnd
        self.closed = False
        try:
            capture = WindowsCapture(window_hwnd=hwnd, cursor_capture=False)

            @capture.event
            def on_frame_arrived(frame, capture_control):
                with self.ready:
                    now = monotonic()
                    # An idle consumer needs one recent frame, not a full
                    # pixel copy at the game's 120 FPS. A consumed frame is
                    # replaced immediately, so action reads do not wait.
                    if self.latest is not None and now-self.latest[0] < .05:
                        return
                    self.latest = now, frame.frame_buffer.copy()
                    self.ready.notify()

            @capture.event
            def on_closed():
                with self.ready:
                    self.closed = True
                    self.ready.notify_all()

            self.session = capture.start_free_threaded()
        except Exception as exc:
            self.hwnd = None
            raise CaptureEnvironmentError("window_capture_failed") from exc

    def close(self):
        if self.session is not None:
            session, self.session = self.session, None
            if not session.is_finished():
                session.stop()
            session.wait()
        with self.ready:
            self.latest = None
            self.hwnd = None
            self.closed = True


class BoxWindowCapture(DesktopCapture):
    def __init__(self):
        super().__init__()
        self.frames = WindowFrames()

    def capture(self):
        from get_screen import get_HS_hwnd

        hwnd = get_HS_hwnd()
        if not hwnd:
            raise CaptureEnvironmentError("hearthstone_window_missing")
        geometry, pixels = read_client_pixels(self.frames, hwnd)
        scan_right = _scan_width(geometry.size[0], geometry.dpi)
        frame = self.from_array(pixels[:, :scan_right, :3],
                                geometry=geometry, scan_only=True)
        if not recommendation_header_visible(frame.pixels):
            raise CaptureEnvironmentError("recommendation_panel_not_visible")
        return frame

    def capture_winrate(self):
        """Expose the full top strip; the monitor learns the actual AI label."""
        from get_screen import get_HS_hwnd

        geometry, pixels = read_client_pixels(self.frames, get_HS_hwnd())
        bottom=min(pixels.shape[0],max(round(48*geometry.dpi/96.0),round(geometry.size[1]*.06)))
        self.winrate_geometry=geometry
        return np.ascontiguousarray(pixels[:bottom, :, :3])

    def close(self):
        self.frames.close()


def read_client_pixels(frames, hwnd):
    """Capture the client area without requiring foreground ownership."""
    if not hwnd:
        raise CaptureEnvironmentError("hearthstone_window_missing")
    try:
        geometry = read_window_geometry(hwnd)
        bounds = _frame_bounds(hwnd)
        pixels = frames.read(hwnd)
        if read_window_geometry(hwnd) != geometry or _frame_bounds(hwnd) != bounds:
            raise CaptureEnvironmentError("window_geometry_changed")
    except WindowUnavailable as exc:
        raise CaptureEnvironmentError(str(exc)) from exc

    frame_left, frame_top, frame_right, frame_bottom = bounds
    left, top, right, bottom = geometry.rect
    if (pixels.shape[:2] != (frame_bottom - frame_top, frame_right - frame_left)
            or not (frame_left <= left < right <= frame_right
                    and frame_top <= top < bottom <= frame_bottom)):
        raise CaptureEnvironmentError("window_frame_geometry_mismatch")
    return geometry, pixels[top - frame_top:bottom - frame_top,
                            left - frame_left:right - frame_left, :3]


def recommendation_header_visible(panel):
    """Reject the opponent tracker tab before starting expensive OCR."""
    height, width = panel.shape[:2]
    start = min(height, round(width * 0.23))
    stop = min(height, round(width * 0.90))
    if stop - start < 4:
        return False
    stripe = panel[start:stop, :max(1, round(width * 0.90)), :3]
    b, g, r = (stripe[:, :, channel].astype(np.float32)
               for channel in range(3))
    red = ((r >= 34) & (r < 158) & (r > g * 1.25)
           & (r > b * 1.15))
    rows = np.mean(red, axis=1) >= 0.30
    return bool(np.any(np.convolve(rows.astype(np.uint8),
                                   np.ones(4, dtype=np.uint8), "valid") >= 4))
