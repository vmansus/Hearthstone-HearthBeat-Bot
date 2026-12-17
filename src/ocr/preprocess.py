"""Versioned image preprocessing candidates for HSAng's dark panel."""

import cv2
import numpy as np


def iter_preprocess_recommendation(image: np.ndarray):
    """Generate OCR candidates lazily, stopping work after a successful one."""
    height, width = image.shape[:2]
    scale = min(3.0, 900 / width)
    # A long blank band below the recommendation lets OCR magnify its text
    # without including the decorative footer. Keep full-panel fallbacks.
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    text_rows = np.flatnonzero(
        np.count_nonzero(gray[:, 2:-5] > 90, axis=1) >= 3)
    gaps = np.flatnonzero((np.diff(text_rows) >= max(12, width * 0.25))
                          & (text_rows[:-1] >= width * 0.20))
    if gaps.size:
        end = min(height, text_rows[gaps[0]] + round(width * 0.125))
        if width < 170:
            zoom = min(5.0, 900 / width)
            yield "small_panel_v1", cv2.resize(
                image[:end], None, fx=zoom, fy=zoom, interpolation=cv2.INTER_LINEAR)
        else:
            compact_scale = min(3.0, max(1.0, 450 / width))
            yield "compact_color_v1", cv2.resize(
                image[:end], None, fx=compact_scale, fy=compact_scale,
                interpolation=(cv2.INTER_CUBIC if compact_scale > 1
                               else cv2.INTER_AREA))
    # Keep small glyphs large enough for PaddleOCR without creating enormous
    # inputs when the panel is already rendered at a large physical size.
    scaled = cv2.resize(
        image, None, fx=scale, fy=scale,
        interpolation=cv2.INTER_CUBIC if scale > 1 else cv2.INTER_AREA)
    yield "scaled_color_v1", scaled
    gray = cv2.cvtColor(scaled, cv2.COLOR_BGR2GRAY)
    clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8)).apply(gray)
    yield "gray_clahe_v1", clahe
    binary = cv2.inRange(scaled, (105, 105, 105), (255, 255, 255))
    yield "light_text_binary_v1", binary


def preprocess_recommendation(image: np.ndarray) -> dict[str, np.ndarray]:
    """Compatibility wrapper for callers that require every candidate."""
    return dict(iter_preprocess_recommendation(image))
