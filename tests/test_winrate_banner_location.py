import unittest
from types import SimpleNamespace as NS
from unittest.mock import Mock,patch
import numpy as np
from src.box_winrate import BoxWinrateMonitor
from src.capture.box_window_capture import BoxWindowCapture
from src.window_geometry import WindowGeometry

def evidence(image):
    # Model a detector which cannot resolve text on an extremely wide strip.
    if image.shape[1]>1600 or not np.any(image[:,:,0]>250):return NS(lines=[])
    y,x=np.where(image[:,:,0]>250)
    return NS(lines=[NS(text='AI胜率 7%',confidence=.99,box=((x.min(),y.min()),(x.max()+1,y.min()),(x.max()+1,y.max()+1),(x.min(),y.max()+1)))])

class BannerLocationTests(unittest.TestCase):
 def test_capture_keeps_percent_outside_old_dpi_crop(self):
  pixels=np.zeros((900,1600,3),dtype=np.uint8);pixels[10:20,125:140]=255
  capture=BoxWindowCapture.__new__(BoxWindowCapture);capture.frames=Mock()
  with patch('get_screen.get_HS_hwnd',return_value=1),patch('src.capture.box_window_capture.read_client_pixels',return_value=(WindowGeometry(1,(0,0,1600,900),96),pixels)):
   strip=capture.capture_winrate()
  self.assertEqual(strip.shape[1],1600);self.assertTrue(np.any(strip[:,125:140]))

 def make_monitor(self):
  self.pixels=np.zeros((54,1600,3),dtype=np.uint8);self.pixels[10:20,125:140]=255
  self.now=0;self.backend=NS(recognize=Mock(side_effect=lambda image,*_:evidence(image)))
  monitor=BoxWinrateMonitor(NS(capture_winrate=lambda:self.pixels),self.backend,clock=lambda:self.now)
  monitor._audit=Mock();return monitor

 def test_tiles_find_small_label_and_cache_only_its_pixels(self):
  monitor=self.make_monitor();self.assertEqual(monitor.sample(),7)
  self.assertIsNotNone(monitor.banner_region)
  self.now=1;self.assertEqual(monitor.sample(),7);calls=self.backend.recognize.call_count
  self.pixels[:,1000:1100]=120;self.now=2;self.assertEqual(monitor.sample(),7)
  self.assertEqual(self.backend.recognize.call_count,calls)

 def test_moved_banner_is_reacquired_in_same_window_size(self):
  monitor=self.make_monitor();monitor.sample();self.now=1;monitor.sample()
  self.pixels[:]=0;self.pixels[10:20,1000:1015]=255
  self.now=2;self.assertIsNone(monitor.sample());self.assertIsNone(monitor.banner_region)
  self.now=3;self.assertEqual(monitor.sample(),7);self.assertGreater(monitor.banner_region[0],900)

 def test_resize_discards_old_label_geometry(self):
  monitor=self.make_monitor();monitor.sample()
  self.pixels=np.zeros((48,800,3),dtype=np.uint8);self.pixels[8:18,500:515]=255
  self.now=1;self.assertEqual(monitor.sample(),7)
  self.assertEqual(monitor.banner_shape,(48,800));self.assertGreater(monitor.banner_region[0],400)
