"""Settings for reading and validating recommendations."""

from dataclasses import dataclass


@dataclass(frozen=True)
class RecommendationConfig:
    max_attempts: int = 3
    stable_frames: int = 2
    min_ocr_confidence: float = 0.85
    retry_interval_seconds: float = 0.1
    mulligan_ready_delay_seconds: float = 0.0
    recognition_timeout_seconds: float = 2.0
    result_timeout_seconds: float = 5.0
