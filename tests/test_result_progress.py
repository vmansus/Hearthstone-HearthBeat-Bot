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
 def test_pooled_reward_page_receipts_reset_progress_without_new_object(self):
  p=ResultProgress()
  for sequence in range(1,6):
   state=p.observe(dict(scene='GAMEPLAY',game_over=True,stage='reward_scroll',screen_instance=7,reward_close_sequence=sequence,reward_close_confirmed=True),sequence*30)
   self.assertTrue(state['state_changed']);self.assertFalse(state['stalled'])
 def test_close_waits_for_following_reward_before_releasing_menu(self):
  p=ResultProgress();closed=dict(reward_close_submitted=True,reward_pending=False)
  p.wait_for_rewards(closed,0);self.assertTrue(closed['reward_pending'])
  gap=dict(scene='TOURNAMENT',click_required=True);p.wait_for_rewards(gap,1)
  self.assertTrue(gap['reward_pending']);self.assertFalse(gap['click_required'])
  second=dict(reward_close_submitted=True);p.wait_for_rewards(second,1.5)
  gap=dict(scene='TOURNAMENT');p.wait_for_rewards(gap,3)
  self.assertTrue(gap['reward_pending'])
  clean=dict(scene='TOURNAMENT');p.wait_for_rewards(clean,3.5)
  self.assertFalse(clean.get('reward_pending',False))
 def test_repeated_unconfirmed_reward_submissions_cannot_hide_stall(self):
  p=ResultProgress()
  for now in (0,30,60,90):
   state=p.observe(dict(scene='GAMEPLAY',game_over=True,stage='reward_scroll',screen_instance=7,reward_close_sequence=now+1,reward_close_confirmed=False),now)
  self.assertTrue(state['result_timed_out'])
 def test_dialog_chain_holds_parent_input_until_last_transition_finishes(self):
  p=ResultProgress()
  for now,packet in enumerate([dict(dialog_confirm_submitted=True),dict(stage='dialog_transition'),
                              dict(dialog_confirmation_pending=True),dict(click_required=True)]):
   p.wait_for_rewards(packet,now)
   self.assertTrue(packet['reward_pending'])
   self.assertFalse(packet['click_required'])
  clean=dict(click_required=True)
  p.wait_for_rewards(clean,4)
  self.assertTrue(clean['click_required'])
 def test_fallback_request_is_not_proof_of_page_change(self):
  p=ResultProgress();packet=self.packet();p.observe(packet,0)
  for t in (0,1,2):p.submitted(t)
  packet.update(continue_owner='ResultChild',continue_release_submitted=True)
  self.assertFalse(p.observe(packet,5)['state_changed'])
  self.assertFalse(p.can_click(6))
  self.assertTrue(p.observe(packet,90)['result_timed_out'])
 def test_unchanged_blocked_reward_in_menu_still_times_out(self):
  p=ResultProgress();packet=dict(scene='TOURNAMENT',stage='reward_scroll',reward_pending=True)
  p.observe(packet,0);self.assertTrue(p.observe(packet,90)['result_timed_out'])
