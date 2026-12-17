import json,tempfile,unittest
from pathlib import Path
from types import SimpleNamespace as NS
from concurrent.futures import Future
from unittest.mock import patch,Mock
from src.rank_hold import decide,RankHoldRuntime,RankHoldPending,RankHoldBlocked
from src.match_options import MatchOptions

def rank(**kw):
 d=dict(star_level=50,stars=0,max_stars=3,stars_per_win=1,win_streak=0,win_streak_threshold=0,season_games=10,season_id=158,account_key='account-A');d.update(kw);return d
class InlineExecutor:
 def submit(self,fn,*a):
  f=Future()
  try:f.set_result(fn(*a))
  except Exception as e:f.set_exception(e)
  return f
 def shutdown(self,**kw):pass
class RankHoldPolicyTests(unittest.TestCase):
 def test_default_disabled_and_boolean_validated(self):
  self.assertFalse(MatchOptions().rank_hold_enabled)
  self.assertTrue(MatchOptions.from_dict({'rank_hold_enabled':True}).rank_hold_enabled)
  with self.assertRaises(ValueError):MatchOptions.from_dict({'rank_hold_enabled':1})
 def test_diamond_one_can_play_then_must_concede_after_win(self):
  self.assertEqual(decide(rank()).action,'play');self.assertEqual(decide(rank(stars=1),True).action,'concede')
 def test_promotion_boundary_has_priority_over_alternation(self):
  self.assertEqual(decide(rank(stars=2)).action,'concede')
 def test_two_star_bonus_is_used_instead_of_assuming_one(self):
  self.assertEqual(decide(rank(stars=0,stars_per_win=2)).action,'play')
  self.assertEqual(decide(rank(stars=1,stars_per_win=2)).action,'concede')
 def test_win_streak_bonus_is_part_of_prediction(self):
  self.assertEqual(decide(rank(stars=1,win_streak=2,win_streak_threshold=3)).action,'concede')
 def test_large_bonus_from_below_diamond_one_cannot_skip_into_legend(self):
  self.assertEqual(decide(rank(star_level=49,stars=2,stars_per_win=4)).action,'concede')
 def test_already_legend_is_blocked_instead_of_repeatedly_conceded(self):
  with self.assertRaisesRegex(RankHoldBlocked,'传说'):decide(rank(star_level=51,max_stars=0))
 def test_missing_or_inconsistent_star_data_blocks_queue(self):
  for kw in ({'stars':None},{'stars':3},{'stars_per_win':None},{'win_streak_threshold':None}):
   with self.assertRaises(RankHoldBlocked):decide(rank(**kw))
 def test_disabled_or_casual_never_constructs_runtime_or_queries_game(self):
  from src.rank_hold import prepare_queue
  with patch('src.match_options.load_match_options',return_value=MatchOptions()),patch('src.rank_hold.runtime') as rt:
   self.assertIsNone(prepare_queue(NS(),'standard_ranked'));rt.assert_not_called()
  with patch('src.match_options.load_match_options',return_value=MatchOptions(rank_hold_enabled=True)),patch('src.rank_hold.runtime') as rt:
   self.assertIsNone(prepare_queue(NS(),'casual'));rt.assert_not_called()
class RankHoldReceiptTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.path=Path(self.tmp.name)/'rank-hold.json'
  self.r=rank();self.client=NS(pid=1,executable='C:/game/Hearthstone.exe');self.rt=self.make()
 def make(self):
  rt=RankHoldRuntime(self.path,reader=lambda *_:dict(standard=dict(self.r),wild=dict(self.r)))
  rt.executor.shutdown();rt.executor=InlineExecutor();self.addCleanup(rt.close);return rt
 def prepare(self,mode='standard'):
  with self.assertRaises(RankHoldPending):self.rt.prepare(self.client,mode)
  return self.rt.prepare(self.client,mode)
 def event(self,key='m',result=None,mode='standard',game_type='GT_RANKED'):
  client=str(Path(self.client.executable).resolve()).replace('\\','/').casefold()
  return dict(match_key=client+'|session|'+key,mode=mode,game_type=game_type,result=result)
 def test_win_followed_by_one_real_loss_then_play_again(self):
  self.assertEqual(self.prepare().action,'play')
  e=self.event();self.rt.observe(e);self.rt.observe(dict(e,result='win'))
  self.r.update(stars=1,season_games=11);self.assertEqual(self.prepare().action,'concede')
  e=self.event('next');self.rt.observe(e);self.assertIsNotNone(self.rt.concession(e['match_key']))
  self.rt.observe(dict(e,result='loss'));self.r.update(stars=0,season_games=12)
  self.assertEqual(self.prepare().action,'play')
 def test_click_submission_is_not_a_loss_receipt(self):
  self.prepare();e=self.event();self.rt.observe(e);self.rt.observe(dict(e,result='win'))
  self.r.update(stars=1,season_games=11);self.prepare();e=self.event('loss');self.rt.observe(e)
  with self.assertRaises(RankHoldPending):
   self.prepare()
 def test_pending_loss_survives_worker_restart(self):
  self.prepare();e=self.event();self.rt.observe(e);self.rt.observe(dict(e,result='win'))
  self.r.update(stars=1,season_games=11);self.rt=self.make()
  self.assertEqual(self.prepare().action,'concede')
 def test_duplicate_result_does_not_toggle_or_consume_pending_loss(self):
  self.prepare();e=self.event(result='win');self.rt.observe(e);self.rt.observe(e)
  self.r.update(stars=1,season_games=11);self.assertEqual(self.prepare().action,'concede')
 def test_old_rank_cache_cannot_start_next_game_before_update(self):
  self.prepare();e=self.event(result='win');self.rt.observe(e)
  with self.assertRaisesRegex(RankHoldPending,'更新'):self.prepare()
 def test_other_account_mode_and_new_season_do_not_inherit_pending_loss(self):
  self.prepare();self.rt.observe(self.event(result='win'))
  self.r.update(season_games=11)
  self.assertEqual(self.prepare('wild').action,'play')
  self.r['account_key']='other';self.assertEqual(self.prepare().action,'play')
  self.r.update(account_key='account-A',season_id=159,season_games=0)
  self.assertEqual(self.prepare().action,'play')
 def test_casual_event_cannot_bind_or_request_surrender(self):
  self.prepare();e=self.event(game_type='GT_CASUAL');self.rt.observe(e)
  self.assertIsNone(self.rt.concession(e['match_key']))
 def test_draw_does_not_consume_owed_loss(self):
  self.prepare();self.rt.observe(self.event(result='win'));self.r.update(stars=1,season_games=11)
  self.prepare();self.rt.observe(self.event('draw',result='draw'));self.r['season_games']=12
  self.assertEqual(self.prepare().action,'concede')
 def test_corrupt_state_does_not_silently_forget_pending_loss(self):
  self.path.write_text('not json')
  with self.assertRaises(RankHoldBlocked):RankHoldRuntime(self.path)
class RankHoldConcessionIntegrationTests(unittest.TestCase):
 def test_rank_hold_concedes_during_mulligan_without_winrate_ocr(self):
  import FSM_action as fsm
  from src.auto_concede import AutoConcede
  flow=AutoConcede();flow.bind(fsm.log_state.game_generation)
  with patch.object(fsm,'_auto_concede',flow),patch.object(fsm,'_current_match_options',return_value=MatchOptions(rank_hold_enabled=True)),patch('src.rank_hold.current_concession',return_value='test pending loss'),patch.object(fsm.click,'message_input',Mock()),patch.object(fsm,'winrate_monitor',None),patch.object(fsm,'recommendation_reader',NS(backend=Mock())),patch.object(fsm,'_concede_receipts',Mock(poll=lambda:NS(match_key='m',complete=False))),patch.object(fsm.click,'run_hearthstone_action',return_value=True) as act,patch.object(fsm,'start_emote_sent',False),patch.object(fsm,'concede_attempted_at',None):
   fsm._tick_match_features(NS(is_end=False,is_my_turn=False,game_num_turns_in_play=0))
   act.assert_called_once();self.assertEqual(flow.reason,'rank_hold');self.assertTrue(flow.submitted)
