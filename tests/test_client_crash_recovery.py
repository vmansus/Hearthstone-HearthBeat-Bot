import ast,json,time,unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS
from unittest.mock import Mock,patch
from src.client_recovery import ClientExitProbe,RecoveryBudget,rebind_validation_plan

class RecoveryTests(unittest.TestCase):
    def probe(self,pid=42,created=None):
        p=object.__new__(ClientExitProbe);p.client=NS(pid=pid,created_at=time.time() if created is None else created);p.handle=None;return p
    def test_only_matching_fresh_crash_dump_is_evidence(self):
        with TemporaryDirectory() as d:
            p=self.probe(created=time.time()-10)
            Path(d,'Hearthstone.exe.43.dmp').touch();self.assertIsNone(p.evidence(d))
            Path(d,'Hearthstone.exe.42.dmp').touch();self.assertTrue(p.evidence(d).startswith('crash_dump:'))
            p.client.created_at=time.time()+10;self.assertIsNone(p.evidence(d))
    def test_normal_exit_is_not_crash_without_dump(self):
        with TemporaryDirectory() as d,patch('win32process.GetExitCodeProcess',return_value=0):
            p=self.probe();p.handle=Mock();self.assertIsNone(p.evidence(d))
    def test_fault_exit_code_is_evidence(self):
        with patch('win32process.GetExitCodeProcess',return_value=0xc0000005):
            p=self.probe();p.handle=Mock();self.assertEqual(p.evidence(),'exit_code:0xc0000005')
    def test_crash_loop_budget_survives_rebinding_and_expires(self):
        now=[0];b=RecoveryBudget(clock=lambda:now[0])
        self.assertTrue(all(b.reserve() for _ in range(3)));self.assertFalse(b.reserve())
        now[0]=1800;self.assertTrue(b.reserve());self.assertEqual(b.retry_delay(),15)
    def test_validation_plan_rebind_preserves_casual_deck_and_hold(self):
        with TemporaryDirectory() as d:
            p=Path(d,'plan.json');v=dict(state='active',game_pid=42,worker_pid=5,casual_required=True,pause_for_deck_setup=True,stages=[dict(deck='test')])
            p.write_text(json.dumps(v));self.assertFalse(rebind_validation_plan(p,42,43,6))
            self.assertTrue(rebind_validation_plan(p,42,43,5));new=json.loads(p.read_text());self.assertEqual(new['game_pid'],43);self.assertIsNone(new['worker_pid']);self.assertTrue(new['casual_required']);self.assertTrue(new['pause_for_deck_setup']);self.assertEqual(new['stages'],v['stages'])

class DesktopRecoveryTests(unittest.TestCase):
    def app(self):
        tree=ast.parse(Path('desktop_app.py').read_text(encoding='utf8'))
        cls=next(n for n in tree.body if isinstance(n,ast.ClassDef) and n.name=='DesktopApp')
        fn=next(n for n in cls.body if isinstance(n,ast.FunctionDef) and n.name=='_tick_recovery')
        ns=dict(time=NS(monotonic=lambda:100),threading=Mock());exec(compile(ast.Module(body=[fn],type_ignores=[]),'<recovery>','exec'),ns)
        a=NS(automation_requested=True,closing=False,stop_for_schedule=False,recovery_enabled=Mock(get=lambda:True),bound_client=NS(pid=42,executable='game',is_alive=lambda:False),launch_pending=False,recovery_request=None,recovery_probe=NS(evidence=lambda:'crash_dump:x'),recovery_health=NS(confirmed_fatal=lambda:False),recovery_due=0,recovery_budget=RecoveryBudget(clock=lambda:100),process=None,_append=Mock(),_send_control=Mock(),status=Mock(),launch_generation=1,launcher_exe=Mock(get=lambda:'launcher'),launch_mode=Mock(get=lambda:'battlenet'),_locate_client=Mock())
        return a,ns['_tick_recovery'],ns
    def test_live_game_never_stops_worker_or_launches(self):
        a,fn,ns=self.app();a.bound_client.is_alive=lambda:True;fn(a)
        a._send_control.assert_not_called();ns['threading'].Thread.assert_not_called()
    def test_manual_stop_disabled_setting_and_schedule_end_do_not_recover(self):
        for attr,value in [('automation_requested',False),('stop_for_schedule',True),('closing',True)]:
            a,fn,ns=self.app();setattr(a,attr,value);fn(a);ns['threading'].Thread.assert_not_called();self.assertIsNone(a.recovery_request)
        a,fn,ns=self.app();a.recovery_enabled.get=lambda:False;fn(a);self.assertIsNone(a.recovery_request)
    def test_unknown_exit_is_not_guessed_as_crash(self):
        a,fn,ns=self.app();a.recovery_probe.evidence=lambda:None;fn(a);self.assertIsNone(a.recovery_request)
    def test_old_worker_must_exit_before_new_launch(self):
        a,fn,ns=self.app();a.process=Mock(pid=5);a.process.poll.return_value=None;fn(a)
        a._send_control.assert_called_once_with('stop_now');ns['threading'].Thread.assert_not_called()
    def test_single_launch_after_delay_and_old_worker_exit(self):
        a,fn,ns=self.app();a.recovery_request=dict(executable='game');a.recovery_due=99
        fn(a);fn(a);self.assertTrue(a.recovery_pending);ns['threading'].Thread.assert_called_once()
    def test_retry_limit_stops_automatic_relaunch(self):
        a,fn,ns=self.app();a.recovery_request=dict(executable='game');a.recovery_due=99
        for _ in range(3):a.recovery_budget.reserve()
        fn(a);self.assertFalse(a.automation_requested);ns['threading'].Thread.assert_not_called()
    def test_confirmed_closed_screen_closes_only_bound_idle_client(self):
        a,fn,ns=self.app();alive=iter([True,False]);a.bound_client.is_alive=lambda:next(alive)
        a.bound_client.terminate=Mock(return_value=True);a.recovery_health=NS(confirmed_fatal=lambda:True,close=Mock())
        fn(a);a.bound_client.terminate.assert_called_once();self.assertEqual(a.recovery_request['proof'],'confirmed_fatal_error_screen')
    def test_fatal_screen_waits_for_worker_to_exit_before_closing_client(self):
        a,fn,ns=self.app();a.bound_client.is_alive=lambda:True;a.bound_client.terminate=Mock()
        a.recovery_health=NS(confirmed_fatal=lambda:True,in_worker=True,worker_pid=5);a.process=Mock(pid=5);a.process.poll.return_value=None
        fn(a);a._send_control.assert_called_once_with('stop_now');a.bound_client.terminate.assert_not_called()

class FatalHealthTests(unittest.TestCase):
    def test_worker_file_requires_owned_worker_and_two_fresh_distinct_packets(self):
        from src.client_recovery import WorkerHealthFile
        with TemporaryDirectory() as d:
            p=Path(d,'health.json');r=WorkerHealthFile(p,42,5,clock=lambda:100)
            def publish(seq,worker=5,at=100,scene='FATAL_ERROR'):
                p.write_text(json.dumps(dict(game_pid=42,worker_pid=worker,at=at,scene=scene,sequence=seq)))
            publish(1);self.assertFalse(r.confirmed_fatal());self.assertFalse(r.confirmed_fatal())
            publish(2,worker=6);self.assertFalse(r.confirmed_fatal())
            publish(2);self.assertTrue(r.confirmed_fatal())
            publish(3,at=80);self.assertFalse(r.confirmed_fatal())
            publish(4,scene='HUB');self.assertFalse(r.confirmed_fatal())
    def test_two_distinct_fatal_samples_required_and_healthy_state_resets(self):
        from src.client_recovery import ClientHealthPoller
        p=object.__new__(ClientHealthPoller);now=[0];p.clock=lambda:now[0];p.closed=False;p.next_at=999;p.fatal_count=0;p.last=None;p.executor=Mock()
        def sample(scene):
            f=Mock();f.done.return_value=True;f.result.return_value=dict(scene=scene);p.future=f
        sample('FATAL_ERROR');self.assertFalse(p.confirmed_fatal())
        now[0]=2;sample('FATAL_ERROR');self.assertTrue(p.confirmed_fatal())
        now[0]=4;sample('HUB');self.assertFalse(p.confirmed_fatal());self.assertEqual(p.fatal_count,0)
    def test_rpc_error_is_not_a_fatal_game_screen(self):
        from src.client_recovery import ClientHealthPoller
        p=object.__new__(ClientHealthPoller);p.clock=lambda:0;p.closed=False;p.next_at=999;p.fatal_count=1;p.last=None;p.executor=Mock()
        p.future=Mock();p.future.done.return_value=True;p.future.result.side_effect=RuntimeError('ui_main_thread_timeout')
        self.assertFalse(p.confirmed_fatal());self.assertEqual(p.fatal_count,0)
