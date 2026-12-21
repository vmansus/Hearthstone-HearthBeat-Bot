import unittest
from types import SimpleNamespace as NS
from unittest.mock import Mock,patch
from src.isolated_input import IsolatedClientInput
from src.window_geometry import WindowGeometry,WindowUnavailable

class IsolatedInputTests(unittest.TestCase):
 def setUp(self):
  self.client=NS(pid=44,is_alive=lambda:True)
  self.bridge=IsolatedClientInput(self.client,'input.dll')
  self.g=WindowGeometry(10,(100,100,1100,700),144)
  self.bridge._geometry=Mock(return_value=self.g)
  self.bridge._request=Mock(return_value=dict(handled=True))
 def commands(self):return [c.args[0] for c in self.bridge._request.call_args_list]
 def test_click_releases_even_when_wait_interrupted(self):
  with patch('src.isolated_input.time.sleep',side_effect=RuntimeError('interrupted')):
   with self.assertRaises(RuntimeError):self.bridge.click(10,(200,300),'left')
  self.assertEqual([x.split('|')[0] for x in self.commands()],['move','down','up'])
  self.assertTrue(all('|1000|600|200|300' in x for x in self.commands()))
 def test_invalid_button_or_outside_point_never_sends_input(self):
  for point,button in [((200,300),'unknown'),((1000,20),'left'),((-1,30),'right')]:
   with self.assertRaises(WindowUnavailable):self.bridge.click(10,point,button)
  self.bridge._request.assert_not_called()
 def test_rebound_window_blocks_input(self):
  self.bridge._geometry=IsolatedClientInput._geometry.__get__(self.bridge)
  with patch('win32process.GetWindowThreadProcessId',return_value=(1,99)):
   with self.assertRaises(WindowUnavailable):self.bridge.move(10,(200,300))
  self.bridge._request.assert_not_called()
 def test_resize_before_press_blocks_old_coordinates(self):
  changed=WindowGeometry(10,(100,100,1200,800),144)
  self.bridge._geometry.side_effect=[self.g,self.g,changed]
  with self.assertRaises(WindowUnavailable):self.bridge.click(10,(200,300),'left')
  self.assertEqual([x.split('|')[0] for x in self.commands()],['move'])
 def test_rpc_failure_is_not_blindly_replayed(self):
  self.bridge._request=IsolatedClientInput._request.__get__(self.bridge)
  session=self.bridge.session=Mock();script=self.bridge.script=Mock()
  script.exports_sync.snapshot.side_effect=RuntimeError('disconnected')
  with self.assertRaises(RuntimeError):self.bridge._request('down|1000|600|200|300|0')
  script.exports_sync.snapshot.assert_called_once()
  session.detach.assert_called_once();self.assertIsNone(self.bridge.script)

 def test_expired_request_does_not_replay_or_reinstall_transport(self):
  self.bridge._request=IsolatedClientInput._request.__get__(self.bridge)
  session=self.bridge.session=Mock();script=self.bridge.script=Mock()
  script.exports_sync.snapshot.side_effect=RuntimeError('ui_main_thread_timeout')
  with self.assertRaisesRegex(RuntimeError,'ui_main_thread_timeout'):self.bridge._request('down|1000|600|200|300|0')
  script.exports_sync.snapshot.assert_called_once();session.detach.assert_not_called()
  self.assertIs(self.bridge.script,script)

 def test_disabled_natural_timing_keeps_original_exact_input_and_hold(self):
  with patch('src.isolated_input.time.sleep') as sleep,patch('src.isolated_input.random.uniform') as rng:
   self.bridge.click(10,(200,300),'left')
  sleep.assert_called_once_with(.065);rng.assert_not_called()
  self.assertEqual([x.split('|')[0] for x in self.commands()],['move','down','up'])
 def test_enabled_timing_is_bounded_and_preserves_release(self):
  self.bridge.natural_timing=True
  with patch('src.isolated_input.time.sleep') as sleep,patch('src.isolated_input.random.uniform',return_value=.07) as rng:
   self.bridge.click(10,(200,300),'left')
  rng.assert_called_once_with(.05,.085);sleep.assert_called_once_with(.07)
  self.assertEqual([x.split('|')[0] for x in self.commands()],['move','down','up'])
 def test_drag_easing_keeps_endpoint_step_count_and_duration(self):
  for enabled in (False,True):
   self.bridge.natural_timing=enabled;self.bridge._request.reset_mock()
   with patch('src.isolated_input.time.sleep') as sleep:self.bridge.drag(10,(100,100),(800,400))
   commands=self.commands();self.assertEqual(len(commands),11)
   self.assertEqual(commands[-1],'up|1000|600|800|400|0')
   self.assertEqual(sleep.call_count,9)
   self.assertEqual(sleep.call_args_list[0].args,(.065,))
   self.assertTrue(all(c.args==(.02,) for c in sleep.call_args_list[1:]))
 def test_drag_keeps_source_until_down_edge_can_be_consumed(self):
  observed=[]
  def consume_frame(delay):
   if not observed:observed.extend(self.commands())
  with patch('src.isolated_input.time.sleep',side_effect=consume_frame):self.bridge.drag(10,(100,100),(800,400))
  self.assertEqual(observed,['move|1000|600|100|100','down|1000|600|100|100|0'])
 def test_drag_releases_source_when_initial_hold_is_interrupted(self):
  with patch('src.isolated_input.time.sleep',side_effect=RuntimeError('interrupted')):
   with self.assertRaises(RuntimeError):self.bridge.drag(10,(100,100),(800,400))
  self.assertEqual(self.commands(),['move|1000|600|100|100','down|1000|600|100|100|0','up|1000|600|100|100|0'])
