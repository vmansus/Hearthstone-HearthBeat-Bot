"""Read-only capture of the recommendation visibly rendered beside the game."""

from __future__ import annotations

import hashlib
from pathlib import Path
import time
import uuid

import cv2
import numpy as np

from src.capture.screen_pixels import grab_screen_rect
from src.recommendation_models import FrameEvidence
from src.window_geometry import WindowUnavailable, read_window_geometry


class CaptureEnvironmentError(RuntimeError):
    """The visible desktop cannot provide a current recommendation."""


def _scan_width(client_width, dpi=96):
    # Follow proportionally scaled panels as well as DPI-scaled panes whose
    # width stays fixed when the user resizes the game window.
    return min(client_width, max(round(client_width * 0.40), round(350 * dpi / 96)))


def _default_window_reader():
    import win32gui
    from get_screen import get_HS_hwnd, is_allowed_hearthstone_foreground

    hwnd = get_HS_hwnd()
    if not hwnd:
        raise CaptureEnvironmentError("hearthstone_window_missing")
    if not is_allowed_hearthstone_foreground(hwnd, win32gui.GetForegroundWindow()):
        raise CaptureEnvironmentError("hearthstone_not_foreground")
    return read_window_geometry(hwnd)


def find_recommendation_panel(pixels):
    """Locate the panel's dark red header near the upper left of the image."""
    height, width = pixels.shape[:2]
    if width < 8 or height < 8:
        return None
    header_height = min(height, max(8, round(height * 0.28)))
    header = pixels[:header_height, :, :3]
    b, g, r = cv2.split(header)
    red = ((r >= 34) & (r < 158) & (r > g * 1.25) & (r > b * 1.15))
    kernel = np.ones((1, max(3, min(18, round(width * 0.035)))), dtype=np.uint8)
    horizontal = cv2.morphologyEx(red.astype(np.uint8), cv2.MORPH_CLOSE, kernel)
    _, _, regions, _ = cv2.connectedComponentsWithStats(horizontal)
    candidates = []
    min_span = max(8, min(72, round(width * 0.12), round(height * 0.18)))
    for x, y, span, band_height, _ in regions[1:]:
        if (x > width * 0.22 or span < min_span
                or band_height < max(2, min(5, height * 0.003))):
            continue
        band = red[y:y + band_height, x:x + span]
        body = pixels[y + band_height:y + band_height + max(8, height // 18),
                      x:x + span, :3]
        if float(np.mean(band)) < 0.38 or body.size == 0:
            continue
        dark_fraction = float(np.mean(np.max(body, axis=2) < 112))
        if dark_fraction >= 0.55:
            candidates.append((span * dark_fraction, int(x), int(y), int(span)))
    if not candidates:
        # A dark docked box can merge with the red game board in the mask.
        # Its vertical right edge remains visible across the middle rows.
        band = pixels[round(height * 0.25):round(height * 0.45), :, :3]
        if band.size:
            brightness = np.median(np.max(band, axis=2), axis=0)
            last = min(width - 12, round(width * 0.65))
            for edge in range(max(24, round(width * 0.15)), last):
                left_level = float(np.median(brightness[edge - 12:edge]))
                right_level = float(np.median(brightness[edge:edge + 12]))
                if left_level < 45 and right_level - left_level > 50:
                    right = min(width, edge + 5)
                    return 0, 0, right, min(height, round(right * 1.15))
        return None

    _, x, y, span = max(candidates)
    # The red strip can begin after the outer frame or be inset in the panel.
    margin = max(2, round(span * 0.05))
    left, top = max(0, x - margin), max(0, y - margin)
    right = min(width, x + span + margin)
    # Preserve the original panel's text scale on a tall screen when the
    # docked pane has a fixed width. OCR otherwise shrinks every line to fit.
    bottom = min(height, top + round((right - left) * 3.6))
    return left, top, right, bottom


class DesktopCapture:
    def __init__(self, screen_grabber=grab_screen_rect,
                 window_reader=_default_window_reader, clock=time.time):
        self.screen_grabber = screen_grabber
        self.window_reader = window_reader
        self.clock = clock

    def from_file(self, path: Path | str) -> FrameEvidence:
        data = np.fromfile(str(path), dtype=np.uint8)
        pixels = cv2.imdecode(data, cv2.IMREAD_COLOR)
        if pixels is None:
            raise CaptureEnvironmentError("frame_decode_failed")
        return self.from_array(pixels)

    def capture(self) -> FrameEvidence:
        try:
            geometry = self.window_reader()
            left, top, right, bottom = geometry.rect
            scan_right = left + _scan_width(right - left, geometry.dpi)
            pixels = self.screen_grabber((left, top, scan_right, bottom))
            if self.window_reader() != geometry:
                raise CaptureEnvironmentError("window_geometry_changed")
        except WindowUnavailable as exc:
            raise CaptureEnvironmentError(str(exc)) from exc
        return self.from_array(pixels, geometry=geometry, scan_only=True)

    def from_array(self, pixels, *, geometry=None, scan_only=False):
        if pixels is None or pixels.ndim != 3 or pixels.shape[2] < 3:
            raise CaptureEnvironmentError("invalid_frame")
        width = pixels.shape[1]
        search = pixels if scan_only else pixels[:, :_scan_width(width)]
        bounds = find_recommendation_panel(search)
        if bounds is None:
            raise CaptureEnvironmentError("recommendation_panel_missing")
        left, top, right, bottom = bounds
        roi = np.ascontiguousarray(search[top:bottom, left:right, :3])
        return FrameEvidence(
            frame_id=f"frame-{uuid.uuid4()}", captured_at=self.clock(),
            window_geometry=geometry, exact_hash=hashlib.sha256(roi).hexdigest(),
            perceptual_hash=self._perceptual_hash(roi), pixels=roi,
        )

    @staticmethod
    def crop_recommendation(frame: FrameEvidence) -> np.ndarray:
        return frame.pixels.copy()

    @staticmethod
    def _perceptual_hash(roi: np.ndarray) -> str:
        gray = cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY)
        resized = cv2.resize(gray, (16, 16), interpolation=cv2.INTER_AREA)
        bits = resized >= float(np.mean(resized))
        return np.packbits(bits).tobytes().hex()
