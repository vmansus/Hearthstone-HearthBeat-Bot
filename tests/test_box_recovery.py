import json,tempfile,time,unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import Mock,patch
from src.box_recovery import BoxRecoveryController,BoundBoxRestarter,GuardedBoxLaunch
from src.box_component_data import BoxComponentCapture,BoxDataUnavailable

class RecoveryPolicyTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.now=1000
  self.path=Path(self.tmp.name)/'state.json';self.policy=BoxRecoveryController(5,self.path,lambda:self.now)
  self.match=NS(match_id='m',session_id='s',phase='player_turn')
  self.req=dict(state='requested',game_pid=5,session_id='s',match_id='m',updated_at=self.now)
  self.health=dict(game_pid=5,at=self.now,scene='GAMEPLAY',action_ui=dict(available=True,game_busy=False,input_enabled=True))
 def reserve(self):return self.policy.reserve(self.req,self.match,self.health)
 def test_actionable_missing_feed_reserves_only_one_restart_per_match(self):
  self.assertTrue(self.reserve());self.now+=150;self.req['updated_at']=self.now;self.health['at']=self.now
  self.assertFalse(self.reserve())
 def test_cancelled_request_never_restarts(self):
  self.req['state']='cancelled';self.assertFalse(self.reserve())
 def test_opponent_turn_does_not_restart(self):
  self.match.phase='opponent_turn';self.assertFalse(self.reserve())
 def test_old_request_from_a_stopped_worker_does_not_restart(self):
  self.req['updated_at']-=5;self.assertFalse(self.reserve())
 def test_other_client_and_other_match_are_rejected(self):
  for key,value in [('game_pid',9),('match_id','old'),('session_id','old')]:
   old=self.req[key];self.req[key]=value;self.assertFalse(self.reserve());self.req[key]=old
 def test_loading_or_stale_client_health_is_not_actionable(self):
  self.health['scene']='LOGIN';self.assertFalse(self.reserve())
  self.health['scene']='GAMEPLAY';self.health['at']-=9;self.assertFalse(self.reserve())
 def test_busy_animation_and_missing_ui_evidence_cannot_trigger_restart(self):
  self.health['action_ui']['game_busy']=True;self.assertFalse(self.reserve())
  self.health['action_ui']={};self.assertFalse(self.reserve())
 def test_actionable_choice_can_recover_while_ordinary_input_is_disabled(self):
  self.health['action_ui'].update(input_enabled=False,choice_ready=True);self.assertTrue(self.reserve())
 def test_budget_and_match_keys_survive_collector_restart(self):
  self.assertTrue(self.reserve());self.policy=BoxRecoveryController(5,self.path,lambda:self.now)
  self.assertFalse(self.reserve())
  for i in (2,3):
   self.now+=130;self.req.update(match_id=str(i),updated_at=self.now);self.match.match_id=str(i);self.health['at']=self.now
   self.assertEqual(self.reserve(),i==2)
  self.assertEqual(self.policy.status,'exhausted')
 def test_fresh_valid_recommendation_marks_recovery_only_after_restart(self):
  self.policy.finished();self.policy.recovered();self.assertEqual(self.policy.status,'recovered')

class CaptureRecoveryRequestTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.path=Path(self.tmp.name)/'packet.json'
  self.match=NS(session_id='s',match_id='m',turn=1,phase='player_turn',option_id=4)
  self.capture=BoxComponentCapture(self.path,5,self.tmp.name,lambda:None);self.capture.matches=NS(snapshot=lambda:self.match)
 def fail(self):
  with self.assertRaises(BoxDataUnavailable):self.capture.capture()
 def test_missing_feed_requests_restart_then_valid_packet_cancels_it(self):
  with patch('src.box_component_data.time.monotonic',return_value=100):self.fail()
  self.assertFalse(self.path.with_suffix('.recovery.json').exists())
  with patch('src.box_component_data.time.monotonic',return_value=116):self.fail()
  request=json.loads(self.path.with_suffix('.recovery.json').read_text());self.assertEqual(request['state'],'requested')
  self.path.write_text(json.dumps(dict(game_pid=5,match_id='m',received_at=time.time(),sequence=1,payload=dict(status=2,optionId=4,choiceId=-1,data=[dict(actionName='end_turn')]))))
  self.capture.capture();self.assertEqual(json.loads(self.path.with_suffix('.recovery.json').read_text())['state'],'cancelled')
 def test_opponent_time_does_not_age_the_next_turn_wait(self):
  with patch('src.box_component_data.time.monotonic',return_value=100):self.fail()
  self.match.phase='opponent_turn'
  with patch('src.box_component_data.time.monotonic',return_value=130):self.fail()
  self.match.phase='player_turn';self.match.turn=3
  with patch('src.box_component_data.time.monotonic',return_value=150):self.fail()
  self.assertFalse(self.path.with_suffix('.recovery.json').exists())
 def test_unsupported_action_is_not_mistaken_for_feed_loss(self):
  self.path.write_text(json.dumps(dict(game_pid=5,match_id='m',received_at=time.time(),sequence=1,payload=dict(status=2,data=[dict(actionName='unknown')]))))
  with patch('src.box_component_data.time.monotonic',return_value=100):self.fail()
  with patch('src.box_component_data.time.monotonic',return_value=200):self.fail()
  self.assertFalse(self.path.with_suffix('.recovery.json').exists())

class BoundRestarterTests(unittest.TestCase):
 def setUp(self):
  self.exe=Path('C:/box/HSAng.exe').resolve();self.old=Mock(pid=10);self.old.exe.return_value=str(self.exe);self.old.name.return_value='HSAng.exe';self.old.create_time.return_value=1;self.old.cmdline.return_value=[str(self.exe)]
  self.new=Mock(pid=20);self.new.exe.return_value=str(self.exe);self.new.create_time.return_value=2;self.new.cmdline.return_value=[str(self.exe)]
  self.get=patch('psutil.Process',side_effect=lambda pid:self.old if pid==10 else self.new);self.get.start();self.addCleanup(self.get.stop)
  self.iter=patch('psutil.process_iter',return_value=[NS(pid=5,info={'name':'Hearthstone.exe'})]);self.iter.start();self.addCleanup(self.iter.stop)
  self.resolve=patch('src.box_component_collector.resolve_box_process',return_value=(10,self.exe));self.resolve.start();self.addCleanup(self.resolve.stop)
 def test_restart_only_bound_box_and_uses_guarded_launch(self):
  r=BoundBoxRestarter(10,self.exe,5)
  with patch('src.box_recovery.GuardedBoxLaunch',return_value=Mock(pid=20)) as launch:
   self.assertEqual(r.restart(),(20,True));launch.assert_called_once()
  self.old.terminate.assert_called_once();self.new.terminate.assert_not_called();r.close()
 def test_multiple_game_clients_block_box_shutdown(self):
  r=BoundBoxRestarter(10,self.exe,5)
  with patch('psutil.process_iter',return_value=[NS(pid=5,info={'name':'Hearthstone.exe'}),NS(pid=6,info={'name':'Hearthstone.exe'})]):
   with self.assertRaisesRegex(RuntimeError,'shared'):r.restart()
  self.old.terminate.assert_not_called()
 def test_manual_box_restart_is_adopted_without_terminating_it(self):
  r=BoundBoxRestarter(10,self.exe,5)
  with patch('src.box_component_collector.resolve_box_process',return_value=(20,self.exe)):
   self.assertEqual(r.restart(),(20,False))
  self.old.terminate.assert_not_called();self.new.terminate.assert_not_called()
 def test_cancelled_recovery_never_terminates_box(self):
  r=BoundBoxRestarter(10,self.exe,5,cancelled=lambda:True)
  with self.assertRaisesRegex(RuntimeError,'cancelled'):r.restart()
  self.old.terminate.assert_not_called()
 def test_user_stop_after_box_exit_cancels_new_launch(self):
  stopped=[False];r=BoundBoxRestarter(10,self.exe,5,cancelled=lambda:stopped[0])
  self.old.wait.side_effect=lambda _:stopped.__setitem__(0,True)
  with patch('src.box_recovery.GuardedBoxLaunch') as launch:
   with self.assertRaisesRegex(RuntimeError,'cancelled'):r.restart()
   launch.assert_not_called()

class GuardedBoxLaunchTests(unittest.TestCase):
 def test_guard_must_be_armed_before_process_resume(self):
  device=Mock();device.spawn.return_value=20;script=device.attach.return_value.create_script.return_value
  script.exports_sync.status.return_value={'armed':False}
  with patch('psutil.Process',return_value=NS(exe=lambda:'C:/box/HSAng.exe')):
   with self.assertRaisesRegex(RuntimeError,'not_armed'):GuardedBoxLaunch('C:/box/HSAng.exe',device=device)
  device.resume.assert_not_called();device.kill.assert_called_once_with(20)
