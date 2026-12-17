import unittest
from types import SimpleNamespace
from unittest.mock import Mock, PropertyMock, patch

import numpy as np

import click
from get_screen import STATE_COLORS, STATE_POINTS, classify_game_state
from src.capture.desktop_capture import CaptureEnvironmentError, DesktopCapture
from src.parser.recommendation_parser import RecommendationParseError, RecommendationParser
from src.safety.recommendation_validator import ConsumedActionStore, RecommendationValidator
from src.window_geometry import WindowGeometry, WindowUnavailable


MODES = (
    ((0, 0, 1920, 1080), 96),
    ((1208, 858, 2510, 1565), 120),
    ((-1600, 60, -320, 780), 144),
    ((0, -1440, 3440, 0), 192),
    ((0, 0, 5120, 1440), 96),
    ((100, 0, 1000, 1200), 168),
    ((0, 0, 320, 240), 96),
)


class AdaptiveWindowTests(unittest.TestCase):
    def test_reference_coordinates_project_into_each_client(self):
        for rect, dpi in MODES:
            with self.subTest(rect=rect, dpi=dpi):
                window = WindowGeometry(1, rect, dpi)
                left, top, right, bottom = rect
                self.assertEqual(window.screen_point(0, 0), (left, top))
                self.assertEqual(window.screen_point(960, 540),
                                 (round((left + right) / 2), round((top + bottom) / 2)))

    def test_screen_state_uses_rescaled_points(self):
        for rect, dpi in MODES:
            with self.subTest(rect=rect, dpi=dpi):
                window = WindowGeometry(1, rect, dpi)
                width, height = window.size
                pixels = np.empty((height, width, 3), dtype=np.uint8)
                for expected, point_index, color in STATE_COLORS:
                    pixels.fill(200)
                    x, y = window.screen_point(*STATE_POINTS[point_index])
                    x -= rect[0]
                    y -= rect[1]
                    pixels[y - 1:y + 2, x - 1:x + 2] = color
                    self.assertEqual(classify_game_state(pixels, window), expected)

    def test_panel_can_scale_with_the_client_or_keep_its_own_width(self):
        for rect, dpi in MODES:
            with self.subTest(rect=rect, dpi=dpi):
                window = WindowGeometry(1, rect, dpi)
                width, height = window.size
                panel_width = min(271, round(width * 0.17))
                panel_top = round(height * 0.03)
                header_height = max(3, round(height * 0.02))

                def grab(bounds):
                    self.assertEqual(bounds[:2], rect[:2])
                    self.assertEqual(bounds[3], rect[3])
                    pixels = np.full((height, bounds[2] - bounds[0], 3), 175, np.uint8)
                    pixels[panel_top:, :panel_width] = (32, 26, 37)
                    pixels[panel_top:panel_top + header_height, :panel_width] = (26, 29, 84)
                    return pixels

                capture = DesktopCapture(screen_grabber=grab, window_reader=lambda: window)
                evidence = capture.capture()
                self.assertEqual(evidence.window_geometry, window)
                roi = capture.crop_recommendation(evidence)
                self.assertGreaterEqual(roi.shape[1], panel_width)
                self.assertLess(roi.shape[1], panel_width * 1.1)
                self.assertTrue(np.any(roi[:, :, 2] == 84))

    def test_capture_rejects_window_motion(self):
        old = WindowGeometry(1, (0, 0, 1000, 600), 96)
        new = WindowGeometry(1, (-30, 0, 970, 600), 120)
        capture = DesktopCapture(
            screen_grabber=lambda bounds: None, window_reader=iter((old, new)).__next__)
        with self.assertRaisesRegex(CaptureEnvironmentError, "window_geometry_changed"):
            capture.capture()

    def test_validator_allows_custom_dpi_but_requires_same_window_geometry(self):
        window = WindowGeometry(8, (-1200, 10, -5, 740), 168)
        current = SimpleNamespace(frame_id="current", window_geometry=window)
        stable = SimpleNamespace(frame_id="stable", window_geometry=window)
        text = "结束回合"
        proposed = SimpleNamespace(
            frame_id=stable.frame_id, turn_number=2, log_revision=4,
            normalized_instruction=text, ocr_confidence=0.95, semantic_confidence=1.0)
        adapted = SimpleNamespace(source_entity_id=None, target_entity_id=None)
        evidence = SimpleNamespace(frame_id=current.frame_id, normalized_text=text)
        state = SimpleNamespace(game_num_turns_in_play=2, is_my_turn=True)
        validator = RecommendationValidator()
        consumed = ConsumedActionStore()

        def validate():
            return validator.validate(proposed, adapted, stable, current,
                                      evidence, state, 4, "PLAYER_TURN", consumed, False)

        self.assertTrue(validate().accepted)
        current.window_geometry = WindowGeometry(8, (10, 10, 1205, 740), 144)
        self.assertEqual(validate().code, "window_geometry_changed")

    def test_high_dpi_panel_can_cover_most_of_a_small_client(self):
        window = WindowGeometry(1, (10, 20, 330, 260), 192)
        pixels = np.full((240, 320, 3), 175, np.uint8)
        pixels[15:, :250] = (32, 26, 37)
        pixels[15:23, :250] = (26, 29, 84)
        grab = Mock(return_value=pixels)
        capture = DesktopCapture(screen_grabber=grab, window_reader=lambda: window)
        evidence = capture.capture()
        grab.assert_called_once_with(window.rect)
        self.assertGreaterEqual(capture.crop_recommendation(evidence).shape[1], 250)

    def test_physical_click_uses_client_position(self):
        window = WindowGeometry(123, (-1280, 48, 0, 768), 144)
        mouse = Mock()
        with patch.object(click, "get_HS_hwnd", return_value=window.handle), \
                patch.object(click, "read_window_geometry", return_value=window), \
                patch.object(click.win32gui, "GetForegroundWindow", return_value=window.handle), \
                patch.object(click, "point_targets_hearthstone", return_value=True), \
                patch.object(click, "Controller", return_value=mouse), \
                patch.object(click, "rand_sleep"):
            click.click_button(960, 540, click.Button.left)
        self.assertEqual(mouse.position, (-640, 408))
        mouse.press.assert_called_once_with(click.Button.left)
        mouse.release.assert_called_once_with(click.Button.left)

    def test_message_click_keeps_foreground_and_system_cursor_untouched(self):
        window = WindowGeometry(123, (1208, 858, 2510, 1536), 120)
        backend = Mock()
        with patch.object(click, "message_input", backend), \
                patch.object(click, "get_HS_hwnd", return_value=window.handle), \
                patch.object(click, "read_window_geometry", return_value=window), \
                patch.object(click.win32gui, "GetForegroundWindow",
                             side_effect=AssertionError("foreground queried")), \
                patch.object(click, "Controller",
                             side_effect=AssertionError("physical mouse used")):
            click.click_button(1550, 500, click.Button.left)
            click.center_mouse()
        backend.click.assert_called_once_with(
            window.handle, window.client_point(1550, 500), "left")

    def test_click_stops_before_press_if_window_changes(self):
        old = WindowGeometry(123, (0, 0, 1920, 1080), 96)
        moved = WindowGeometry(123, (-1920, 0, 0, 1080), 96)
        mouse = Mock()
        with patch.object(click, "get_HS_hwnd", return_value=old.handle), \
                patch.object(click, "read_window_geometry", side_effect=(old, old, moved)), \
                patch.object(click.win32gui, "GetForegroundWindow", return_value=old.handle), \
                patch.object(click, "point_targets_hearthstone", return_value=True), \
                patch.object(click, "Controller", return_value=mouse), \
                patch.object(click, "rand_sleep"):
            with self.assertRaises(WindowUnavailable):
                click.click_button(960, 540, click.Button.left)
        mouse.press.assert_not_called()

    def test_click_stops_if_point_is_covered(self):
        window = WindowGeometry(123, (0, 0, 1000, 600), 96)
        mouse = Mock()
        with patch.object(click, "get_HS_hwnd", return_value=window.handle), \
                patch.object(click, "read_window_geometry", return_value=window), \
                patch.object(click.win32gui, "GetForegroundWindow", return_value=window.handle), \
                patch.object(click, "point_targets_hearthstone", return_value=False), \
                patch.object(click, "Controller", return_value=mouse):
            with self.assertRaises(WindowUnavailable):
                click.click_button(960, 540, click.Button.left)
        mouse.press.assert_not_called()

    def test_click_stops_if_windows_did_not_move_the_pointer(self):
        mouse = Mock()
        with patch.object(type(mouse), "position",
                          new_callable=PropertyMock, create=True) as position:
            position.return_value = (50, 50)
            with patch.object(click, "rand_sleep"):
                with self.assertRaises(WindowUnavailable):
                    click._send_physical_click(mouse, (500, 500), click.Button.left,
                                               lambda: None)
        mouse.press.assert_not_called()

    def test_unreadable_placement_does_not_default_to_a_different_slot(self):
        evidence = SimpleNamespace(normalized_text="打出5号位随从\n放置于装方7号位")
        with self.assertRaisesRegex(RecommendationParseError, "unreadable_destination"):
            RecommendationParser().parse(evidence, turn_number=2, log_revision=4)


if __name__ == "__main__":
    unittest.main()
