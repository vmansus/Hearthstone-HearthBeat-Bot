import unittest

import numpy as np

from src.ocr.stable_reader import StableRecommendationReader
from src.recommendation_config import RecommendationConfig
from src.recommendation_models import OcrEvidence, OcrLine


class RecognitionBackend:
    def __init__(self):
        self.calls = 0

    def recognize(self, image, frame_id, preprocessing):
        self.calls += 1
        text = "play" if image.max() == 0 else "end turn"
        return OcrEvidence(frame_id, 0.0, (OcrLine(text, 0.99),),
                           text, 0.99, "test", preprocessing)


class Frame:
    def __init__(self, frame_id, pixels):
        self.frame_id = frame_id
        self.pixels = pixels


class StableReaderCacheTests(unittest.TestCase):
    def test_identical_pixels_reuse_ocr_with_fresh_frame_identity(self):
        backend = RecognitionBackend()
        reader = StableRecommendationReader(
            RecommendationConfig(), backend, sleep=lambda _: None)
        first = np.zeros((40, 40, 3), dtype=np.uint8)
        frames = iter((Frame("first", first),
                       Frame("second", np.full_like(first, 5))))
        evidence = reader.read(lambda: next(frames), lambda frame: frame.pixels)
        self.assertEqual((evidence.frame_id, backend.calls), ("second", 1))

        same = reader.read_frame(Frame("third", first.copy()),
                                 lambda frame: frame.pixels)
        self.assertEqual((same.frame_id, backend.calls), ("third", 1))

        changed = reader.read_frame(Frame("fourth", np.full_like(first, 255)),
                                    lambda frame: frame.pixels)
        self.assertEqual((changed.normalized_text, backend.calls),
                         ("end turn", 2))


if __name__ == "__main__":
    unittest.main()
