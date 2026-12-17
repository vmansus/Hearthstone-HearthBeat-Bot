import unittest
from types import SimpleNamespace

import numpy as np

from src.flow.recommendation_flow import (
    FlowStepStatus, RecommendationFlow, ResultStatus,
)
from src.recommendation_models import (
    ActionKind, OcrEvidence, ProposedAction, ValidationResult,
)


class FlowConfirmationTests(unittest.TestCase):
    def test_confirmation_checks_log_once_without_sleep_or_ocr(self):
        before = SimpleNamespace(game_num_turns_in_play=1, is_my_turn=True)
        after = SimpleNamespace(game_num_turns_in_play=2, is_my_turn=False)
        samples = iter(((after, 2),))
        sleeps = []
        flow = RecommendationFlow(
            None, None, None, lambda: next(samples), None, None, None,
            sleep=sleeps.append)
        proposed = SimpleNamespace(normalized_instruction="结束回合",
                                   action=ActionKind.END_TURN)
        adapted = SimpleNamespace(postcondition="turn_changed",
                                  source_entity_id=None, target_entity_id=None)
        result = flow._verify_result(proposed, adapted, None, before, 1)
        self.assertEqual(result, ResultStatus.WAITING_RECOMMENDATION)
        self.assertEqual(sleeps, [])

    def test_action_signature_detects_small_text_change(self):
        image = np.zeros((160, 180, 3), dtype=np.uint8)
        changed = image.copy()
        changed[70:73, 40:43] = 255
        first = SimpleNamespace(pixels=image)
        second = SimpleNamespace(pixels=changed)
        self.assertNotEqual(RecommendationFlow._action_signature(first),
                            RecommendationFlow._action_signature(second))

    def test_one_ocr_read_per_executed_action(self):
        pixels = np.zeros((160, 180, 3), dtype=np.uint8)
        frame_number = 0
        read_count = 0

        class Capture:
            def capture(self):
                nonlocal frame_number
                frame_number += 1
                return SimpleNamespace(frame_id=str(frame_number),
                                       pixels=pixels,
                                       window_geometry="same-window")

            def crop_recommendation(self, frame):
                return frame.pixels

        class Reader:
            def read(self, frame_supplier, _):
                nonlocal read_count
                read_count += 1
                frame = frame_supplier()
                return OcrEvidence(frame.frame_id, 0, (), "结束回合", 1.0,
                                   "test", "raw")

            def read_frame(self, *_):
                raise AssertionError("second OCR read")

        before = SimpleNamespace(game_num_turns_in_play=1, is_my_turn=True)
        after = SimpleNamespace(game_num_turns_in_play=2, is_my_turn=False)
        states = iter(((before, 1), (before, 1), (after, 2)))
        proposed = ProposedAction("a", "1", 0, 1, 1, "结束回合", "结束回合",
                                  ActionKind.END_TURN, ocr_confidence=1.0,
                                  semantic_confidence=1.0)
        adapted = SimpleNamespace(
            manual_action="end_turn", postcondition="turn_changed",
            source_entity_id=None, target_entity_id=None)
        flow = RecommendationFlow(
            Capture(), Reader(),
            SimpleNamespace(parse=lambda *_: proposed),
            lambda: next(states), lambda *_: adapted,
            SimpleNamespace(validate=lambda *_: ValidationResult.allow(
                (adapted, "key"))),
            SimpleNamespace(execute=lambda *_: SimpleNamespace(
                executed=True, recovery_needed=False)))
        result = flow.run_player_turn_step()
        self.assertEqual(result.status, FlowStepStatus.OBSERVE)
        self.assertEqual(read_count, 1)
        self.assertEqual(frame_number, 2)


if __name__ == "__main__":
    unittest.main()
