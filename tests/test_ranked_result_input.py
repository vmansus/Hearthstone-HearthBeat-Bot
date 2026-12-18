import copy,unittest
from types import SimpleNamespace as NS
from contextlib import nullcontext
from unittest.mock import Mock,patch
import src.client_session_tools as m
from src.window_geometry import WindowGeometry,WindowUnavailable
class RankedResultInputTests(unittest.TestCase):
 def setUp(self):
  self.client=NS(pid=10,is_alive=lambda:True)
  self.result=dict(click_required=True,ready=True,game_over=True,scene='GAMEPLAY',stage='rank_change',width=2133,height=999,continue_point=dict(x=1066.5,y=500,z=10))
  self.reader=NS(pid=10,execute=lambda:copy.deepcopy(self.result))
  self.geometry=WindowGeometry(5,(120,80,2253,1079),144)
 def call(self,input_backend,now=100):
  with patch('get_screen.get_bound_client',return_value=self.client),patch('get_screen.get_HS_hwnd',return_value=5),patch.object(m,'_bound_result_reader',self.reader),patch('click.message_input',input_backend),patch('src.window_geometry.read_window_geometry',return_value=self.geometry),patch('click.hearthstone_action_session',side_effect=lambda *_:nullcontext()),patch('time.monotonic',return_value=now):return m.continue_bound_result()
 def test_uses_actual_pixel_geometry_and_throttles_pending_rank_transition(self):
  backend=Mock();self.assertTrue(self.call(backend)['input_submitted']);self.call(backend,100.1)
  backend.click.assert_called_once_with(5,(1066,500),'left')
 def test_animation_or_live_game_cannot_receive_result_click(self):
  for field in ('ready','game_over'):
   self.setUp();self.result[field]=False;backend=Mock();self.call(backend);backend.click.assert_not_called()
 def test_resize_invalidates_old_continue_coordinates(self):
  self.result['width']=1000;backend=Mock()
  with self.assertRaises(WindowUnavailable):self.call(backend)
  backend.click.assert_not_called()
 def test_no_system_mouse_fallback(self):
  with self.assertRaises(WindowUnavailable):self.call(None)
 def test_general_reward_page_uses_same_normal_isolated_click(self):
  self.result['stage']='end_game';self.result['panels']={'m_isShowingRankedReward':True}
  backend=Mock();self.assertTrue(self.call(backend)['input_submitted'])
  backend.click.assert_called_once_with(5,(1066,500),'left')
 def test_result_to_menu_transition_is_audited_without_two_second_delay(self):
  backend=Mock()
  with patch('src.component_packet_store.PacketPublisher') as publisher:
   self.call(backend,100)
   self.result.update(scene='TOURNAMENT',click_required=False)
   self.call(backend,100.1)
  self.assertEqual(publisher.call_count,2)
  self.assertEqual(publisher.return_value.publish.call_args.args[0]['scene'],'TOURNAMENT')
 def test_reward_close_and_next_page_gap_never_click_parent(self):
  backend=Mock();self.result.update(stage='reward_scroll',reward_close_submitted=True,reward_pending=False)
  self.assertTrue(self.call(backend,100)['reward_pending'])
  self.result=dict(scene='TOURNAMENT',click_required=False)
  self.assertTrue(self.call(backend,101)['reward_pending'])
  self.assertFalse(self.call(backend,102).get('reward_pending',False))
  backend.click.assert_not_called()
