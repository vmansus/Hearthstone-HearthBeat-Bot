"""Known client scenes never load the login screen OCR engine."""
import unittest
from types import SimpleNamespace as NS
from unittest.mock import Mock, patch


class StartupSceneGateTests(unittest.TestCase):
    def test_non_login_scenes_skip_capture_and_ocr(self):
        import FSM_action as fsm
        with patch.object(fsm.click, 'message_input', Mock()), \
             patch.object(fsm, 'recommendation_reader', NS(backend=Mock())) as reader, \
             patch('src.capture.box_window_capture.WindowFrames') as frames:
            for scene in ('HUB', 'TOURNAMENT', 'GAMEPLAY', None):
                with patch('src.client_session_tools.bound_game_info', return_value={'scene': scene}):
                    self.assertFalse(fsm.dismiss_launch_prompt_if_visible())
            frames.assert_not_called()
            reader.backend.recognize.assert_not_called()

    def test_failed_scene_read_defers_without_loading_ocr(self):
        import FSM_action as fsm
        with patch.object(fsm.click, 'message_input', Mock()), \
             patch('src.client_session_tools.bound_game_info', side_effect=RuntimeError('not ready')), \
             patch('src.capture.box_window_capture.WindowFrames') as frames:
            self.assertFalse(fsm.dismiss_launch_prompt_if_visible())
            frames.assert_not_called()
