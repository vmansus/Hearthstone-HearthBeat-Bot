import unittest
import numpy as np
from src.window_geometry import WindowGeometry
from src.mulligan_ui import end_turn_button_enabled


class TurnButtonStateTests(unittest.TestCase):
    def image(self,color,label=True):
        pixels=np.zeros((1080,1920,3),dtype=np.uint8)
        pixels[480:521,1490:1611]=color
        if label:pixels[495:506,1520:1581]=0
        return pixels

    def test_gold_and_green_buttons_are_both_clickable(self):
        geometry=WindowGeometry(1,(0,0,1920,1080),96)
        for color in ((20,170,220),(30,185,65)):
            self.assertTrue(end_turn_button_enabled(self.image(color),geometry))

    def test_opponent_gray_and_board_glow_are_rejected(self):
        geometry=WindowGeometry(1,(0,0,1920,1080),96)
        self.assertFalse(end_turn_button_enabled(self.image((120,120,120)),geometry))
        self.assertFalse(end_turn_button_enabled(self.image((20,170,220),False),geometry))
