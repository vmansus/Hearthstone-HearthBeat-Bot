"""Require a stable, high-confidence recommendation before parsing."""

from dataclasses import replace
import hashlib
import os
import time

import cv2

from src.ocr.preprocess import iter_preprocess_recommendation


class OcrRejectedError(RuntimeError):
    pass


class StableRecommendationReader:
    def __init__(self, config, backend, sleep=time.sleep,
                 text_normalizer=None, required_headers=()):
        self.config = config
        self.backend = backend
        self.sleep = sleep
        self.text_normalizer = text_normalizer or self._normalize
        self.required_headers = tuple(required_headers)
        self._last_image_key = None
        self._last_evidence = None
        self._last_recognized_at = 0.0

    def read(self, frame_supplier, roi_supplier):
        previous_text = None
        stable_count = 0
        latest = None
        for attempt in range(self.config.max_attempts):
            frame = frame_supplier()
            roi = roi_supplier(frame)
            evidence = self._recognize_roi(roi, frame.frame_id)
            if evidence is None:
                previous_text = None
                stable_count = 0
                if attempt + 1 < self.config.max_attempts:
                    self.sleep(self.config.retry_interval_seconds)
                continue
            text = evidence.normalized_text
            if evidence.confidence >= self.config.min_ocr_confidence and text:
                stable_count = stable_count + 1 if text == previous_text else 1
                previous_text = text
                latest = evidence
                if stable_count >= self.config.stable_frames:
                    return latest
            else:
                previous_text = None
                stable_count = 0
            if attempt + 1 < self.config.max_attempts:
                self.sleep(self.config.retry_interval_seconds)
        raise OcrRejectedError("recommendation_not_stable")

    def read_frame(self, frame, roi_supplier):
        evidence = self._recognize_roi(roi_supplier(frame), frame.frame_id)
        if evidence is None:
            raise OcrRejectedError("recommendation_not_confident")
        return evidence

    def invalidate_cache(self):
        self._last_image_key = None
        self._last_evidence = None
        self._last_recognized_at = 0.0

    def _recognize_roi(self, roi, frame_id):
        text_height = min(roi.shape[0], round(roi.shape[1] * 1.5))
        high_contrast = cv2.cvtColor(
            roi[:text_height], cv2.COLOR_BGR2GRAY) >= 160
        image_key = (roi.shape, hashlib.blake2b(
            high_contrast.tobytes(), digest_size=16).digest())
        if (image_key == self._last_image_key
                and self._last_evidence is not None
                and time.monotonic() - self._last_recognized_at <= 2.0):
            if os.environ.get("HS_MESSAGE_TRACE") == "1":
                print("ocr:cache_hit", flush=True)
            return replace(self._last_evidence, frame_id=frame_id,
                           created_at=time.time())
        for candidate_name, candidate in iter_preprocess_recommendation(roi):
            started = time.perf_counter()
            evidence = self.backend.recognize(
                candidate, frame_id, candidate_name)
            if os.environ.get("HS_MESSAGE_TRACE") == "1":
                elapsed = time.perf_counter() - started
                print(f"ocr:recognize:{candidate_name}:{elapsed:.3f}",
                      flush=True)
            evidence = self._action_evidence(evidence)
            if (evidence.confidence >= self.config.min_ocr_confidence
                    and evidence.normalized_text):
                self._last_image_key = image_key
                self._last_evidence = evidence
                self._last_recognized_at = time.monotonic()
                return evidence
        self._last_image_key = None
        self._last_evidence = None
        return None

    def _action_evidence(self, evidence):
        if self.required_headers:
            header_lines = [
                line for line in evidence.lines
                if line.text.strip() in self.required_headers]
            # The header must match literally. Small-panel preprocessing can
            # lower its score even when the action lines are still clear.
            min_header_confidence = self.config.min_ocr_confidence
            if evidence.preprocessing == "small_panel_v1":
                min_header_confidence -= 0.05
            if (not header_lines or max(
                    line.confidence for line in header_lines)
                    < min_header_confidence):
                return type(evidence)(
                    evidence.frame_id, evidence.created_at, (), "", 0.0,
                    evidence.backend, evidence.preprocessing)
        normalized_text = self.text_normalizer(evidence.normalized_text)
        expected_lines = normalized_text.splitlines()
        relevant_lines = []
        expected_index = 0
        for line in evidence.lines:
            normalized_line = self.text_normalizer(line.text)
            parts = normalized_line.splitlines()
            if not parts:
                continue
            if (expected_lines[expected_index:
                               expected_index + len(parts)] == parts):
                relevant_lines.append(line)
                expected_index += len(parts)
        relevant_lines = tuple(relevant_lines)
        confidence = (min(line.confidence for line in relevant_lines)
                      if relevant_lines else evidence.confidence)
        return type(evidence)(
            evidence.frame_id, evidence.created_at, relevant_lines,
            normalized_text, confidence, evidence.backend,
            evidence.preprocessing)

    @staticmethod
    def _normalize(text):
        return "\n".join(
            line.strip() for line in (text or "").splitlines()
            if line.strip())
