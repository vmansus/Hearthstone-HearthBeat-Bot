import io,json,os,tempfile,unittest
from pathlib import Path
from threading import RLock
from unittest.mock import patch
from src.log_policy import LogFilter
from src.runtime_logging import StreamRelay


class ReleaseLoggingTests(unittest.TestCase):
 def test_info_keeps_actions_and_errors_but_drops_debug_and_idle_chatter(self):
  gate=LogFilter('INFO')
  for line in ('[20:00:00 DEBUG] 当前状态为：+Choosing Card','等待盒子更新当前可操作选项。','自动流程观察中：pending'):
   self.assertFalse(gate.accepts(line))
  for line in ('[20:00:00 INFO] 已选择卡组','[20:00:00 WARN] 暂不可执行','启动失败：error','统计已更新：Deck · win'):
   self.assertTrue(gate.accepts(line))
 def test_fragmented_stdout_does_not_leak_debug_prefix_or_lose_traceback(self):
  output=io.StringIO();file=io.StringIO();relay=StreamRelay(output,file,RLock())
  with patch.dict(os.environ,EMBERARK_LOG_LEVEL='ERROR'):
   for fragment in ('[20:00:00 DE','BUG] noise','\n','Traceback (most recent call last):','\n','  File "test.py", line 1\n','    value()\n','ValueError: broken\n','normal message\n'):
    relay.write(fragment)
   relay.finish()
  self.assertEqual(output.getvalue(),file.getvalue())
  self.assertNotIn('noise',file.getvalue());self.assertNotIn('normal message',file.getvalue())
  self.assertIn('test.py',file.getvalue());self.assertIn('ValueError: broken',file.getvalue())
 def test_live_level_change_affects_file_and_desktop_policy(self):
  file=io.StringIO();relay=StreamRelay(None,file,RLock())
  with patch.dict(os.environ,EMBERARK_LOG_LEVEL='INFO'):
   relay.write('正常动作\n');os.environ['EMBERARK_LOG_LEVEL']='ERROR'
   relay.write('另一动作\n');relay.write('启动失败：故障\n')
  self.assertIn('正常动作',file.getvalue());self.assertNotIn('另一动作',file.getvalue());self.assertIn('故障',file.getvalue())
 def test_old_name_is_removed_and_retired_mode_does_not_auto_start(self):
  import web_ui
  with tempfile.TemporaryDirectory() as directory:
   path=Path(directory)/'config.json';path.write_text(json.dumps(dict(name='Old#123',queue_mode='battlegrounds_solo',daily_schedule_enabled=True)),encoding='utf8')
   with patch.object(web_ui,'CONFIG_PATH',path):config=web_ui.load_config()
   self.assertNotIn('name',config);self.assertEqual(config['queue_mode'],'casual');self.assertFalse(config['daily_schedule_enabled'])
 def test_release_only_exposes_three_constructed_modes(self):
  from src.queue_mode import QUEUE_MODE_LABELS
  self.assertEqual(set(QUEUE_MODE_LABELS),{'casual','wild_ranked','standard_ranked'})
