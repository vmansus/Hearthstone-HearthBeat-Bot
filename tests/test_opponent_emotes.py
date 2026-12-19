import unittest
from src.opponent_emotes import OpponentEmoteTracker
from src.match_options import MatchOptions

class OpponentEmoteTests(unittest.TestCase):
 def packet(self,clock,ages,instance='match'):return dict(instance=instance,clock=clock,ages=ages)
 def test_initial_history_is_not_replied_to_and_clock_drift_is_not_an_event(self):
  tracker=OpponentEmoteTracker()
  self.assertIsNone(tracker.observe(self.packet(100,{'GREETINGS':2})))
  self.assertIsNone(tracker.observe(self.packet(105,{'GREETINGS':7.01})))
  self.assertEqual(tracker.observe(self.packet(110,{'GREETINGS':0}))['emote'],'hello')
  self.assertIsNone(tracker.observe(self.packet(111,{'GREETINGS':1})))
 def test_same_emote_after_pruning_is_a_new_message(self):
  tracker=OpponentEmoteTracker();tracker.observe(self.packet(100,{}))
  self.assertEqual(tracker.observe(self.packet(101,{'THANKS':0}))['emote'],'thanks')
  tracker.observe(self.packet(120,{}))
  self.assertEqual(tracker.observe(self.packet(125,{'THANKS':0}))['emote'],'thanks')
 def test_playing_voice_zero_timer_is_one_episode(self):
  tracker=OpponentEmoteTracker();tracker.observe(self.packet(100,{}))
  self.assertEqual(tracker.observe(self.packet(101,{'WOW':0}))['emote'],'wow')
  for clock,age in ((102,0),(103,0),(105,2)):
   self.assertIsNone(tracker.observe(self.packet(clock,{'WOW':age})))
  self.assertEqual(tracker.observe(self.packet(109,{'WOW':0}))['emote'],'wow')
 def test_new_client_or_match_discards_history(self):
  tracker=OpponentEmoteTracker();tracker.observe(self.packet(100,{}))
  self.assertIsNone(tracker.observe(self.packet(101,{'WOW':0},'another-match')))
 def test_automatic_speech_invalid_times_and_out_of_order_snapshots_are_ignored(self):
  tracker=OpponentEmoteTracker();tracker.observe(self.packet(100,{}))
  for ages in ({'START':0},{'ERROR_NEED_MANA':0},{'THINK1':0},{'THANKS':float('nan')},{'THANKS':-1}):
   self.assertIsNone(tracker.observe(self.packet(101,ages)))
  self.assertIsNone(tracker.observe(self.packet(99,{'THANKS':0})))
 def test_interaction_settings_validate_and_round_trip(self):
  value=MatchOptions.from_dict(dict(natural_emote_max_per_game=20,natural_emote_interval_seconds=10,
      natural_reply_enabled=True,natural_reply_emote='same',natural_reply_delay_seconds=2))
  self.assertEqual(MatchOptions.from_dict(value.as_dict()),value)
  for key,bad in (('natural_emote_max_per_game',0),('natural_emote_max_per_game',True),
                  ('natural_emote_interval_seconds',4),('natural_reply_delay_seconds',20),
                  ('natural_reply_enabled',1),('natural_reply_emote','invalid')):
   with self.assertRaises(ValueError):MatchOptions.from_dict({key:bad})
