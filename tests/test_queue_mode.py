import json,os,tempfile,unittest
from pathlib import Path
from unittest.mock import patch,Mock
from src.queue_mode import effective_queue_mode,configured_queue_mode
class QueueModeTests(unittest.TestCase):
 def test_completed_validation_cannot_override_saved_wild_ranked(self):
  with tempfile.TemporaryDirectory() as d:
   cfg=Path(d)/'config';plan=Path(d)/'plan';cfg.write_text(json.dumps({'queue_mode':'wild_ranked'}));plan.write_text(json.dumps(dict(state='completed',game_pid=10,worker_pid=os.getpid(),casual_required=True)))
   with patch.dict(os.environ,{'HS_BOX_GAME_PID':'10'}):self.assertEqual(effective_queue_mode(plan,cfg),'wild_ranked')
 def test_active_owned_test_stays_casual_without_changing_saved_mode(self):
  with tempfile.TemporaryDirectory() as d:
   cfg=Path(d)/'config';plan=Path(d)/'plan';cfg.write_text(json.dumps({'queue_mode':'wild_ranked'}));plan.write_text(json.dumps(dict(state='active',game_pid=10,worker_pid=os.getpid(),casual_required=True)))
   with patch.dict(os.environ,{'HS_BOX_GAME_PID':'10'}):self.assertEqual(effective_queue_mode(plan,cfg),'casual')
   self.assertEqual(configured_queue_mode(cfg),'wild_ranked')
 def test_other_client_test_does_not_override_standard_ranked(self):
  with tempfile.TemporaryDirectory() as d:
   cfg=Path(d)/'config';plan=Path(d)/'plan';cfg.write_text(json.dumps({'queue_mode':'standard_ranked'}));plan.write_text(json.dumps(dict(state='active',game_pid=11,casual_required=True)))
   with patch.dict(os.environ,{'HS_BOX_GAME_PID':'10'}):self.assertEqual(effective_queue_mode(plan,cfg),'standard_ranked')
 def test_mode_and_visuals_must_both_match_before_start(self):
  import src.special_validation_plan as module
  with tempfile.TemporaryDirectory() as d:
   plan=Path(d)/'missing';r=Mock(pid=10,operation='ensure_wild_ranked');r.execute.return_value=dict(confirmed=True,ranked=True,visuals='VFT_STANDARD')
   with patch.dict(os.environ,{'HS_BOX_GAME_PID':'10'}),patch('src.queue_mode.effective_queue_mode',return_value='wild_ranked'),patch.object(module,'_session_tools',r):
    self.assertFalse(module.ensure_validation_queue(plan));r.execute.return_value['visuals']='VFT_WILD';self.assertTrue(module.ensure_validation_queue(plan))
 def test_invalid_saved_mode_blocks_queue(self):
  import src.special_validation_plan as module
  with patch('src.queue_mode.effective_queue_mode',side_effect=ValueError('invalid')):self.assertFalse(module.ensure_validation_queue('missing'))

class ActiveModeGuardTests(unittest.TestCase):
 def test_constructed_rejects_live_battlegrounds(self):
  from src.queue_mode import validate_active_game_mode
  with self.assertRaisesRegex(ValueError,'酒馆战棋'):
   validate_active_game_mode(dict(scene='GAMEPLAY',game_type='GT_BATTLEGROUNDS'),'standard_ranked')
 def test_old_battlegrounds_type_in_hub_does_not_block_ranked(self):
  from src.queue_mode import validate_active_game_mode
  validate_active_game_mode(dict(scene='HUB',game_type='GT_BATTLEGROUNDS'),'wild_ranked')
 def test_constructed_game_remains_allowed(self):
  from src.queue_mode import validate_active_game_mode
  validate_active_game_mode(dict(scene='GAMEPLAY',game_type='GT_RANKED'),'standard_ranked')
