import copy
from dataclasses import replace
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock
from src.match_options import MatchOptions
from src.natural_behavior import NaturalBehavior
from src.window_geometry import WindowGeometry

class NaturalBehaviorTests(unittest.TestCase):
 def setUp(self):
  self.clock=0.
  self.ui=dict(width=1000,height=600,game_ready=True,is_my_turn=False,game_busy=False,
      hand=[dict(active=True,entity_id='hand',point=dict(x=200,y=540,z=20))],
      board=[],enemy_board=[],hero=dict(active=True,point=dict(x=500,y=500,z=20)),
      emotes=dict(shown=False),choice=dict(shown=False),target_mode=False)
  self.reader=Mock();self.reader.snapshot.side_effect=lambda _:copy.deepcopy(self.ui)
  self.inputs=Mock();self.inputs.is_isolated=True
  self.geometry=WindowGeometry(5,(100,100,1100,700),144)
  self.rng=Mock();self.rng.uniform.return_value=.5;self.rng.random.return_value=.9;self.rng.choice.side_effect=lambda values:values[0]
  self.behavior=NaturalBehavior(self.reader,self.inputs,lambda:self.geometry,clock=lambda:self.clock,rng=self.rng)
  self.options=replace(MatchOptions(),natural_enabled=True)
  self.state=NS(is_my_turn=False,is_end=False,game_generation=1,game_num_turns_in_play=4)
 def due(self):
  self.behavior.tick(self.state,self.options);self.clock=20
  self.behavior.tick(self.state,self.options)
 def test_disabled_performs_no_ui_read_rng_or_input(self):
  self.behavior.tick(self.state,MatchOptions())
  self.reader.snapshot.assert_not_called();self.rng.uniform.assert_not_called()
  self.inputs.move.assert_not_called();self.inputs.click.assert_not_called()
 def test_player_turn_or_pending_action_never_gets_idle_input(self):
  for busy,own in ((True,False),(False,True)):
   self.setUp();self.state.is_my_turn=own
   self.behavior.tick(self.state,self.options,busy=busy)
   self.reader.snapshot.assert_not_called();self.inputs.move.assert_not_called();self.inputs.click.assert_not_called()
 def test_hover_only_moves_without_clicking_cards(self):
  self.due();self.inputs.move.assert_called_once_with(5,(200,540))
  self.inputs.click.assert_not_called()
  self.clock=21;self.behavior.tick(self.state,self.options)
  self.inputs.move.assert_called_with(5,(500,200))
 def test_live_client_turn_overrides_stale_log_turn(self):
  self.ui['is_my_turn']=True;self.due()
  self.inputs.move.assert_not_called();self.inputs.click.assert_not_called()
 def test_choice_held_card_target_mode_and_animation_prevent_idle(self):
  for extra in (dict(choice=dict(shown=True)),dict(held_card=dict(entity_id='x')),
                dict(target_mode=True),dict(game_busy=True),dict(selected_source='x'),
                dict(assemble=dict(shown=True)),dict(rewind=dict(shown=True))):
   self.setUp();self.ui.update(extra);self.due()
   self.inputs.move.assert_not_called();self.inputs.click.assert_not_called()
 def test_only_isolated_backend_can_receive_input(self):
  self.inputs.is_isolated=False;self.due();self.reader.snapshot.assert_not_called()
 def test_resize_skips_stale_ui_and_uses_fresh_projection(self):
  self.ui['width']=900;self.due();self.inputs.move.assert_not_called()
  self.ui['width']=1000;self.ui['hand'][0]['point']['x']=350
  self.behavior.tick(self.state,self.options);self.inputs.move.assert_called_once_with(5,(350,540))
 def test_missing_or_offscreen_points_never_produce_clicks(self):
  self.options=replace(self.options,natural_board=False,natural_idle=False)
  self.ui['hand'][0]['point']['x']=1001;self.due()
  self.inputs.move.assert_not_called();self.inputs.click.assert_not_called()
 def test_no_selected_idle_behaviors_produces_no_input(self):
  self.options=replace(self.options,natural_hand=False,natural_board=False,natural_idle=False)
  self.due();self.inputs.move.assert_not_called();self.inputs.click.assert_not_called()
 def open_emote(self):
  self.options=replace(self.options,natural_emote_enabled=True)
  self.rng.random.return_value=.0;self.due()
  self.inputs.click.assert_called_once_with(5,(500,500),'right')
  self.ui['emotes']=dict(shown=True,blocked=False,options=[dict(type='THANKS',active=True,point=dict(x=300,y=350,z=20))])
 def test_emote_uses_live_button_and_honors_a_configured_single_send(self):
  self.options=replace(self.options,natural_emote_max_per_game=1)
  self.open_emote();self.clock=20.2;self.behavior.tick(self.state,self.options)
  self.inputs.click.assert_called_with(5,(300,350),'left')
  self.ui['emotes']['shown']=False
  self.clock=60;self.behavior.tick(self.state,self.options)
  self.assertEqual(self.inputs.click.call_count,2)
 def test_turn_start_cancels_owned_menu_before_play_and_does_not_send_emote(self):
  self.open_emote();self.state.is_my_turn=True;self.behavior.tick(self.state,self.options)
  self.inputs.click.assert_called_with(5,(500,200),'right')
  self.assertIsNone(self.behavior.phase)
  self.assertFalse(self.behavior.sent_emote)

 def test_multiple_emotes_use_independent_interval_and_shared_cap(self):
  self.options=replace(self.options,natural_emote_max_per_game=2,natural_emote_interval_seconds=10)
  self.open_emote();self.clock=20.2;self.behavior.tick(self.state,self.options)
  self.ui['emotes']['shown']=False;self.clock=25;self.behavior.tick(self.state,self.options)
  self.assertEqual(self.inputs.click.call_count,2)
  self.clock=31;self.behavior.tick(self.state,self.options)
  self.assertEqual(self.inputs.click.call_count,2)
  self.state.game_num_turns_in_play=6
  self.clock=32;self.behavior.tick(self.state,self.options)
  self.clock=50;self.behavior.tick(self.state,self.options)
  self.assertEqual(self.inputs.click.call_count,2)
  self.state.game_num_turns_in_play=8
  self.clock=51;self.behavior.tick(self.state,self.options)
  self.clock=58;self.behavior.tick(self.state,self.options)
  self.assertEqual(self.inputs.click.call_count,3)
  self.ui['emotes']['shown']=True;self.clock=58.2;self.behavior.tick(self.state,self.options)
  self.assertEqual(self.behavior.emote_count,2)
  self.ui['emotes']['shown']=False;self.clock=100;self.behavior.tick(self.state,self.options)
  self.assertEqual(self.inputs.click.call_count,4)

 def test_low_frequency_skips_whole_turn_with_no_reroll(self):
  self.options=replace(self.options,natural_emote_enabled=True,natural_idle=False)
  self.rng.random.return_value=.3
  for now in range(60):
   self.clock=now;self.behavior.tick(self.state,self.options)
  self.inputs.click.assert_not_called()
  self.rng.random.assert_called_once()
  self.options=replace(self.options,natural_frequency='medium')
  self.state.game_num_turns_in_play=6
  self.rng.uniform.return_value=13
  for now in range(60,73):
   self.clock=now;self.behavior.tick(self.state,self.options)
  self.inputs.click.assert_not_called()
  self.clock=73;self.behavior.tick(self.state,self.options)
  self.inputs.click.assert_called_once_with(5,(500,500),'right')

 def test_no_catch_up_send_when_cooldown_expires(self):
  self.open_emote();self.clock=20.2;self.behavior.tick(self.state,self.options)
  self.ui['emotes']['shown']=False
  self.state.game_num_turns_in_play=8
  for now in range(25,60):
   self.clock=now;self.behavior.tick(self.state,self.options)
  self.assertEqual(self.inputs.click.call_count,2)

 def observe_reply(self):
  self.options=replace(self.options,natural_reply_enabled=True,natural_emote_enabled=False)
  self.ui['opponent_emotes']=dict(instance='game',clock=100,ages={})
  self.behavior.tick(self.state,self.options)
  self.clock=1;self.ui['opponent_emotes']=dict(instance='game',clock=101,ages={'THANKS':0})
  self.behavior.tick(self.state,self.options)
  self.inputs.click.assert_not_called()

 def test_reply_can_follow_opponent_without_proactive_emotes(self):
  self.observe_reply();self.clock=4
  self.ui['opponent_emotes']=dict(instance='game',clock=104,ages={'THANKS':3})
  self.behavior.tick(self.state,self.options)
  self.inputs.click.assert_not_called()
  self.clock=7;self.ui['opponent_emotes']=dict(instance='game',clock=107,ages={'THANKS':6})
  self.behavior.tick(self.state,self.options)
  self.inputs.click.assert_called_once_with(5,(500,500),'right')
  self.ui['emotes']=dict(shown=True,blocked=False,options=[dict(type='THANKS',active=True,point=dict(x=300,y=350,z=20))])
  self.clock=7.1;self.behavior.tick(self.state,self.options)
  self.assertEqual(self.behavior.emote_count,1)
  self.ui['emotes']['shown']=False;self.clock=20
  self.ui['opponent_emotes']=dict(instance='game',clock=120,ages={'THANKS':19})
  self.behavior.tick(self.state,self.options)
  self.assertEqual(self.inputs.click.call_count,2)

 def test_our_turn_observes_existing_cache_without_querying_or_sending(self):
  self.observe_reply();self.state.is_my_turn=True;self.inputs.reset_mock();self.reader.reset_mock()
  self.reader.cached=self.ui;self.reader.cached_at=self.clock
  self.behavior.tick(self.state,self.options)
  self.reader.snapshot.assert_not_called();self.inputs.click.assert_not_called();self.inputs.move.assert_not_called()
  self.clock=40;self.state.is_my_turn=False
  self.ui['opponent_emotes']=dict(instance='game',clock=140,ages={})
  self.behavior.tick(self.state,self.options)
  self.inputs.click.assert_not_called()

 def test_reply_disabled_does_not_poll_early(self):
  self.behavior.tick(self.state,self.options)
  self.clock=.1;self.behavior.tick(self.state,self.options)
  self.reader.snapshot.assert_not_called()

 def test_playing_zero_timer_never_triggers_reply_or_proactive_emote(self):
  self.observe_reply();self.options=replace(self.options,natural_emote_enabled=True)
  for now in (4,8,12):
   self.clock=now;self.ui['opponent_emotes']=dict(instance='game',clock=100+now,ages={'THANKS':0})
   self.behavior.tick(self.state,self.options)
  self.inputs.click.assert_not_called();self.assertIsNone(self.behavior.pending_reply['due'])
  self.clock=13;self.ui['opponent_emotes']=dict(instance='game',clock=113,ages={'THANKS':.5})
  self.behavior.tick(self.state,self.options)
  self.assertEqual(self.behavior.pending_reply['due'],16)
  self.inputs.click.assert_not_called()
  self.clock=16;self.ui['opponent_emotes']=dict(instance='game',clock=116,ages={'THANKS':3.5})
  self.behavior.tick(self.state,self.options)
  self.inputs.click.assert_called_once_with(5,(500,500),'right')
  self.assertEqual(self.behavior.emote_reason,'reply')

 def test_late_event_still_gets_full_configured_delay(self):
  self.options=replace(self.options,natural_reply_enabled=True)
  self.behavior._observe_opponent(dict(opponent_emotes=dict(instance='g',clock=100,ages={})),self.options,0)
  self.behavior._observe_opponent(dict(opponent_emotes=dict(instance='g',clock=110,ages={'THANKS':5})),self.options,10)
  self.assertEqual(self.behavior.pending_reply['due'],13)
  self.assertFalse(self.behavior._reply_due(12.9));self.assertTrue(self.behavior._reply_due(13))

 def test_opponent_event_cancels_unsent_proactive_menu_without_spending_budget(self):
  self.options=replace(self.options,natural_reply_enabled=True,natural_emote_enabled=True)
  self.ui['opponent_emotes']=dict(instance='game',clock=100,ages={})
  self.open_emote()
  self.clock=20.2;self.ui['opponent_emotes']=dict(instance='game',clock=101,ages={'WOW':0})
  self.behavior.tick(self.state,self.options)
  self.assertIsNone(self.behavior.phase)
  self.assertEqual(self.behavior.emote_count,0)
  self.assertEqual(self.behavior.next_emote_at,20.2)
  self.assertTrue(all(call.args[-1]=='right' for call in self.inputs.click.call_args_list))
  self.assertIsNotNone(self.behavior.pending_reply)

 def test_invalid_cached_emote_packet_does_not_break_pending_reply(self):
  self.observe_reply()
  for packet in ('invalid',dict(instance='game',clock=101,ages=[])):
   self.behavior._observe_opponent(dict(opponent_emotes=packet),self.options,2)
  self.assertIsNone(self.behavior.pending_reply['due'])

 def test_budget_exhaustion_does_not_add_reply_queries(self):
  self.observe_reply();self.behavior.emote_count=self.options.natural_emote_max_per_game
  self.behavior.next_at=100;self.reader.reset_mock();self.clock=5
  self.behavior.tick(self.state,self.options);self.reader.snapshot.assert_not_called()
  self.assertFalse(self.behavior.sent_emote)
 def test_reply_ui_failure_backs_off_instead_of_retrying_every_tick(self):
  self.options=replace(self.options,natural_reply_enabled=True)
  self.reader.snapshot.side_effect=RuntimeError('unavailable')
  self.behavior.safe_tick(self.state,self.options)
  for now in (.1,.5,1,5,30):
   self.clock=now;self.behavior.safe_tick(self.state,self.options)
  self.assertEqual(self.reader.snapshot.call_count,1)
 def test_disabling_cleans_up_owned_menu_once(self):
  self.open_emote();self.behavior.tick(self.state,MatchOptions())
  self.inputs.click.assert_called_with(5,(500,200),'right')
  self.reader.reset_mock();self.inputs.reset_mock()
  self.behavior.tick(self.state,MatchOptions())
  self.reader.snapshot.assert_not_called();self.inputs.click.assert_not_called()
 def test_external_menu_is_not_closed_or_selected(self):
  self.ui['emotes']['shown']=True;self.due();self.inputs.click.assert_not_called()
 def test_optional_failures_do_not_escape_or_retry_every_tick(self):
  self.behavior.tick(self.state,self.options);self.clock=20
  self.reader.snapshot.side_effect=RuntimeError('ui unavailable')
  self.behavior.safe_tick(self.state,self.options)
  calls=self.reader.snapshot.call_count
  self.clock=21;self.behavior.safe_tick(self.state,self.options)
  self.assertEqual(self.reader.snapshot.call_count,calls)
 def test_option_validation_and_round_trip(self):
  self.assertEqual(MatchOptions.from_dict(self.options.as_dict()),self.options)
  for data in (dict(natural_enabled=1),dict(natural_frequency='invalid'),dict(natural_emote='invalid')):
   with self.assertRaises(ValueError):MatchOptions.from_dict(data)

 def test_failed_menu_cleanup_cannot_block_successive_player_ticks(self):
  self.open_emote();self.state.is_my_turn=True
  self.reader.snapshot.side_effect=RuntimeError('unavailable')
  self.behavior.safe_tick(self.state,self.options)
  calls=self.reader.snapshot.call_count
  for i in range(10):self.behavior.safe_tick(self.state,self.options)
  self.assertEqual(self.reader.snapshot.call_count,calls)
  self.assertIsNone(self.behavior.phase)
