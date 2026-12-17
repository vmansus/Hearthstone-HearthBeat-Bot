"""Capture what is visible on the Windows virtual desktop."""

import numpy as np
from PIL import ImageGrab

from src.window_geometry import physical_coordinates


def grab_screen_rect(rect):
    """Return BGR pixels, including drawn overlays and secondary monitors."""
    with physical_coordinates():
        rgb = np.asarray(ImageGrab.grab(
            bbox=rect, all_screens=True, include_layered_windows=True))
    return np.ascontiguousarray(rgb[:, :, ::-1])
