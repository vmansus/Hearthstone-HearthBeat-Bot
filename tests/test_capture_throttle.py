import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock,patch

from src.capture.box_window_capture import WindowFrames


class CaptureThrottleTests(unittest.TestCase):
    def test_idle_frames_are_not_copied_at_game_fps_but_consumer_gets_next_frame(self):
        capture=Mock()
        callbacks={}
        def register(function):
            callbacks[function.__name__]=function
            return function
        capture.event=register
        capture.start_free_threaded.return_value.is_finished.return_value=True
        factory=Mock(return_value=capture)
        now=[0.0]
        pixels=Mock();pixels.copy.return_value='frame'
        frame=SimpleNamespace(frame_buffer=pixels)
        with patch.dict(sys.modules,{'windows_capture':SimpleNamespace(WindowsCapture=factory)}), \
             patch('src.capture.box_window_capture.monotonic',side_effect=lambda:now[0]):
            frames=WindowFrames();frames._open(1)
            arrive=callbacks['on_frame_arrived']
            for stamp in (0,.008,.016,.024,.032,.040):
                now[0]=stamp;arrive(frame,None)
            self.assertEqual(pixels.copy.call_count,1)
            self.assertEqual(frames.read(1),'frame')
            now[0]=.041;arrive(frame,None)
            self.assertEqual(pixels.copy.call_count,2)
            now[0]=.100;arrive(frame,None)
            self.assertEqual(pixels.copy.call_count,3)
            frames.close()
