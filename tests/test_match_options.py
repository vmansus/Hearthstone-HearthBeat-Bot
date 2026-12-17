import unittest
from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np

from src.box_winrate import BoxWinrateMonitor, parse_ai_winrate
from src.match_options import MatchOptions


class MatchOptionsTests(unittest.TestCase):
    def test_range_and_emote_names_are_validated(self):
        options = MatchOptions.from_dict({
            "auto_concede_enabled": True, "auto_concede_threshold": 0,
            "start_emote": "hello", "end_emote": "wow"})
        self.assertEqual(options.auto_concede_threshold, 0)
        self.assertTrue(options.auto_concede_enabled)
        for bad in (-1, 101, 10.5, True):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                MatchOptions.from_dict({"auto_concede_threshold": bad})
        with self.assertRaises(ValueError):
            MatchOptions.from_dict({"start_emote": "unknown"})

    def test_ai_winrate_requires_ai_label_and_confident_percent(self):
        def evidence(text, confidence=0.98):
            return SimpleNamespace(lines=[SimpleNamespace(
                text=text, confidence=confidence)])
        self.assertEqual(parse_ai_winrate(evidence("AI胜率 10%盒子")), 10)
        self.assertIsNone(parse_ai_winrate(evidence("对手胜率 10%")))
        self.assertIsNone(parse_ai_winrate(evidence("AI胜率 101%")))
        self.assertIsNone(parse_ai_winrate(evidence("AI胜率 10%", 0.7)))

    def test_monitor_publishes_fresh_readings_for_threshold_confirmation(self):
        evidence = SimpleNamespace(lines=[SimpleNamespace(
            text="AI胜率 10%", confidence=0.98)])
        backend = SimpleNamespace(recognize=lambda *_: evidence)
        capture = SimpleNamespace(capture_winrate=lambda: np.zeros(
            (28, 90, 3), dtype=np.uint8))
        clock = [0.0]
        monitor = BoxWinrateMonitor(capture, backend, interval=1,
                                    clock=lambda: clock[0])
        self.assertEqual(monitor.sample(), 10)
        self.assertIsNone(monitor.sample())
        clock[0] = 1.0
        self.assertEqual(monitor.sample(), 10)

    def test_unchanged_banner_does_not_repeat_ocr_but_changed_value_is_read(self):
        clock=[0.0]
        pixels=np.zeros((28,90,3),dtype=np.uint8)
        evidence=lambda value:SimpleNamespace(lines=[SimpleNamespace(text=f'AI胜率 {value}%',confidence=.98)])
        backend=SimpleNamespace(recognize=Mock(side_effect=[evidence(15),evidence(11)]))
        monitor=BoxWinrateMonitor(SimpleNamespace(capture_winrate=lambda:pixels),backend,
            interval=.75,clock=lambda:clock[0])
        self.assertEqual(monitor.sample(),15)
        for moment in (.75,1.5,2.25,3.0):
            clock[0]=moment
            self.assertEqual(monitor.sample(),15)
        self.assertEqual(backend.recognize.call_count,1)
        pixels[0,0,0]=255
        clock[0]=3.75
        self.assertEqual(monitor.sample(),11)
        self.assertEqual(backend.recognize.call_count,2)
