import unittest
from src.result_progress import ResultProgress
class ResultProgressTests(unittest.TestCase):
 def packet(self,**fields):return dict(scene='GAMEPLAY',stage='end_game',game_over=True,ready=True,panels=fields)
 def test_unchanged_page_cannot_turn_clicks_into_idle_keepalive(self):
  p=ResultProgress();packet=self.packet(reward_instance=1);p.observe(packet,0)
  for t in (1,2,3):self.assertTrue(p.can_click(t));p.submitted(t)
  self.assertFalse(p.can_click(30));self.assertTrue(p.observe(packet,30)['stalled']);self.assertTrue(p.observe(packet,90)['result_timed_out'])
 def test_actual_page_change_opens_next_click_budget(self):
  p=ResultProgress();p.observe(self.packet(m_isShowingRankChange=True),0)
  for t in (1,2,3):p.submitted(t)
  state=p.observe(self.packet(m_isShowingRankChange=False,m_isShowingRankedReward=True),30)
  self.assertTrue(p.can_click(30));self.assertFalse(state['stalled'])
 def test_consecutive_rewards_of_same_type_are_distinct_pages(self):
  p=ResultProgress();p.observe(self.packet(reward_type='reward',reward_instance=1),0);p.submitted(1)
  state=p.observe(self.packet(reward_type='reward',reward_instance=2),30)
  self.assertEqual(state['click_attempts'],0);self.assertFalse(state['stalled'])
 def test_waiting_for_new_game_never_triggers_result_timeout(self):
  p=ResultProgress();packet=dict(scene='GAMEPLAY',game_over=False,ready=False);p.observe(packet,0)
  self.assertFalse(p.observe(packet,120)['result_timed_out'])
