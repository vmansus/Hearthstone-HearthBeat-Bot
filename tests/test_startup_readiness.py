import json
from pathlib import Path
import tempfile
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock,patch

from src.scheduled_client import wait_for_client_ready
from src.startup_diagnostics import StartupDiagnostics,startup_message


class StartupReadinessTests(unittest.TestCase):
    def test_desktop_binds_existing_lobby_using_lightweight_query_without_launch_or_input(self):
        import queue
        import desktop_app
        client=NS(pid=44,executable='game.exe',is_alive=lambda:True)
        app=NS(closing=False,launch_generation=7,_update_resume_client=None,
            recovery_health=None,events=queue.Queue())
        reader=NS(startup_update_hook='SceneMgr',last_result=None,close=Mock())
        def execute():reader.last_result=dict(scene='HUB');return reader.last_result
        reader.execute=Mock(side_effect=execute)
        with tempfile.TemporaryDirectory() as directory, \
                patch('src.app_paths.user_data_dir',return_value=Path(directory)), \
                patch('src.client_binding.clients_for_executable',return_value=[client]), \
                patch('src.scheduled_client.wait_for_client',return_value=client), \
                patch('src.scheduled_client.launch_game') as launch, \
                patch('src.client_session_tools.ClientSessionTools',return_value=reader) as factory, \
                patch('src.startup_ui.continue_startup') as startup_input, \
                patch('src.queue_mode.configured_queue_mode',return_value='wild_ranked'):
            desktop_app.DesktopApp._locate_client(app,7,'game.exe','launcher.exe','battlenet')
            events=[]
            while not app.events.empty():events.append(app.events.get())
            self.assertIn(('client_ready',(7,client)),events)
            rows=list(Path(directory).rglob('startup-*.jsonl'))
            self.assertEqual(len(rows),1)
            self.assertIn('"phase": "ready"',rows[0].read_text(encoding='utf8'))
        self.assertEqual(factory.call_args.args[-1],'startup_state')
        reader.execute.assert_called_once();reader.close.assert_called_once()
        launch.assert_not_called();startup_input.assert_not_called()

    def test_frozen_direct_entry_and_launcher_use_same_config(self):
        from src.app_paths import config_path
        with patch('sys.frozen',True,create=True),patch.dict('os.environ',{'EMBERARK_DATA_DIR':'test-user-data','EMBERARK_CONFIG_PATH':''}):
            self.assertEqual(config_path('runtime'),Path('test-user-data/ui_config.json'))
        with patch('sys.frozen',False,create=True),patch.dict('os.environ',{'EMBERARK_CONFIG_PATH':'explicit-config.json'}):
            self.assertEqual(config_path('runtime'),Path('explicit-config.json'))

    def test_lobby_after_transient_rpc_failure_does_not_wait_out_timeout(self):
        client=NS(pid=44,is_alive=lambda:True);reader=Mock(startup_update_hook='SceneMgr')
        reader.execute.side_effect=[RuntimeError('ui_main_thread_timeout'),dict(scene='HUB')]
        events=[]
        with patch('src.scheduled_client.time.sleep'):
            self.assertTrue(wait_for_client_ready(client,reader,on_status=events.append))
        self.assertEqual(reader.execute.call_count,2)
        failed=next(e for e in events if e['phase']=='read_error')
        self.assertIn('ui_main_thread_timeout',failed['error']);self.assertIn('RuntimeError',failed['traceback'])
        self.assertEqual(events[-1]['phase'],'ready');self.assertEqual(events[-1]['scene'],'HUB')

    def test_unreadable_state_is_not_called_loading_and_keeps_exact_cause(self):
        now=[0.];reader=Mock();reader.execute.side_effect=RuntimeError('ui_read_invoke_failed')
        events=[]
        def sleep(seconds):now[0]+=seconds
        with patch('src.scheduled_client.time.monotonic',side_effect=lambda:now[0]),patch('src.scheduled_client.time.sleep',side_effect=sleep):
            with self.assertRaisesRegex(TimeoutError,'ui_read_invoke_failed') as failure:
                wait_for_client_ready(NS(pid=44,is_alive=lambda:True),reader,timeout=1,on_status=events.append)
        self.assertNotIn('未完成加载',str(failure.exception))
        self.assertEqual(events[-1]['phase'],'timeout');self.assertGreater(events[-1]['read_failures'],0)

    def test_unrecognised_login_popup_has_bounded_attempts_and_reports_errors(self):
        now=[0.];reader=Mock();reader.execute.return_value=dict(scene='LOGIN')
        login=Mock(side_effect=RuntimeError('startup_control_missing'));events=[]
        with patch('src.scheduled_client.time.monotonic',side_effect=lambda:now[0]), \
                patch('src.scheduled_client.time.sleep',side_effect=lambda seconds:now.__setitem__(0,now[0]+seconds)):
            with self.assertRaises(TimeoutError):wait_for_client_ready(NS(is_alive=lambda:True),reader,timeout=5,on_login=login,on_status=events.append)
        self.assertEqual(login.call_count,2)
        self.assertTrue(any(e['phase']=='login_error' and 'startup_control_missing' in e['error'] for e in events))

    def test_cancelled_or_fatal_client_never_reported_ready(self):
        reader=Mock();events=[];client=NS(is_alive=lambda:True)
        self.assertFalse(wait_for_client_ready(client,reader,cancelled=lambda:True,on_status=events.append))
        reader.execute.assert_not_called()
        reader.execute.return_value=dict(scene='FATAL_ERROR')
        with self.assertRaisesRegex(ValueError,'断线'):wait_for_client_ready(client,reader,on_status=events.append)
        self.assertFalse(any(e['phase']=='ready' for e in events))

    def test_popup_appearing_late_retains_its_confirmation_budget(self):
        now=[0.];reader=Mock();login=Mock(side_effect=[False,False,True])
        reader.execute.side_effect=lambda:dict(scene='LOGIN' if login.call_count<3 else 'HUB')
        with patch('src.scheduled_client.time.monotonic',side_effect=lambda:now[0]), \
                patch('src.scheduled_client.time.sleep',side_effect=lambda seconds:now.__setitem__(0,now[0]+seconds)):
            self.assertTrue(wait_for_client_ready(NS(is_alive=lambda:True),reader,timeout=8,on_login=login))
        self.assertEqual(login.call_count,3)

    def test_local_diagnostic_preserves_traceback_and_throttles_identical_errors(self):
        with tempfile.TemporaryDirectory() as directory:
            now=[0.];events=[];record=StartupDiagnostics(directory,44,7,events.append,clock=lambda:now[0])
            for second in (0,1,2,9,10):
                now[0]=second;record(dict(phase='read_error',scene=None,error='rpc failure',traceback='full stack'))
            now[0]=11;record(dict(phase='ready',scene='HUB'))
            rows=[json.loads(line) for line in record.path.read_text(encoding='utf8').splitlines()]
            self.assertEqual(len(rows),3);self.assertEqual(rows[0]['traceback'],'full stack')
            self.assertNotIn('traceback',events[0]);self.assertEqual(rows[-1]['generation'],7)
            self.assertNotEqual(startup_message(events[0]),startup_message(events[-1]))

    def test_read_only_startup_timeout_keeps_one_subscription_until_explicit_close(self):
        from src.client_session_tools import ClientSessionTools
        for operation in ('startup_state','game_info'):
            reader=ClientSessionTools(44,'game.exe','component.dll',operation)
            session=reader.session=Mock();script=reader.script=Mock()
            script.exports_sync.snapshot.side_effect=[RuntimeError('ui_main_thread_timeout')]*3+[
                dict(game_pid=44,operation=operation,scene='HUB')]
            with patch('psutil.Process',return_value=NS(exe=lambda:str(reader.executable))):
                for _ in range(3):
                    with self.assertRaisesRegex(RuntimeError,'ui_main_thread_timeout'):reader.execute()
                self.assertEqual(reader.execute()['scene'],'HUB')
            self.assertEqual(reader.startup_update_hook,'mono_runtime_invoke')
            self.assertIs(reader.script,script);session.detach.assert_not_called()
            reader.close();session.detach.assert_called_once()
