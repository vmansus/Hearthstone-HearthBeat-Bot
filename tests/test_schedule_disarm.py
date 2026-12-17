import ast,unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import Mock,patch
class ScheduleDisarmTests(unittest.TestCase):
 def app(self,enabled,process,launch_pending=False):
  tree=ast.parse(Path('desktop_app.py').read_text(encoding='utf8'));cls=next(n for n in tree.body if isinstance(n,ast.ClassDef) and n.name=='DesktopApp');fn=next(n for n in cls.body if isinstance(n,ast.FunctionDef) and n.name=='_tick_schedule')
  ns=dict(datetime=Mock(),time=Mock());exec(compile(ast.Module(body=[fn],type_ignores=[]),'<schedule>','exec'),ns)
  a=NS(applied_schedule_enabled=enabled,applied_daily_start='00:00',applied_daily_end='08:00',schedule_running_key='active',stop_for_schedule=False,process=process,launch_pending=launch_pending,last_schedule_key='active',next_schedule_attempt=0,closing=False,root=Mock(),_append=Mock(),_stop_now=Mock(),_finish_scheduled_stop=Mock(),_start=Mock(),_tick_schedule=Mock())
  return a,ns['_tick_schedule']
 def test_disabling_timer_leaves_current_match_running(self):
  a,fn=self.app(False,Mock());fn(a)
  a._stop_now.assert_not_called();a._finish_scheduled_stop.assert_not_called();self.assertIsNone(a.schedule_running_key);self.assertFalse(a.stop_for_schedule)
 def test_upgrade_handoff_does_not_arm_client_shutdown_after_worker_exit(self):
  a,fn=self.app(False,None,True);fn(a)
  self.assertFalse(a.stop_for_schedule);a._finish_scheduled_stop.assert_not_called()
 def test_real_enabled_time_window_end_still_stops_scheduled_task(self):
  a,fn=self.app(True,Mock())
  with patch('src.daily_schedule.DailyWindow',return_value=NS(active_key=lambda _:None)):fn(a)
  a._stop_now.assert_called_once();self.assertTrue(a.stop_for_schedule)
