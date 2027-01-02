import unittest
from unittest.mock import Mock, patch
from types import SimpleNamespace as NS

from src.box_startup import ensure_box
from src.source_switch import after_exit, finish_change, request_switch
from src.startup_dependencies import StartupDependencyError


class BoxStartupTests(unittest.TestCase):
    def test_reuse_and_ambiguity_do_not_start_box(self):
        with patch("psutil.process_iter") as items, patch("src.box_startup.signed_box") as locate:
            items.return_value = [NS(pid=7, info=dict(name="HSAng.exe"))]
            self.assertEqual(ensure_box(lambda: False), 7)
            items.return_value += [NS(pid=9, info=dict(name="HSAng.exe"))]
            with self.assertRaises(StartupDependencyError):
                ensure_box(lambda: False)
            locate.assert_not_called()

    def test_launch_once_and_wait_for_stable_pid(self):
        with patch("src.box_startup.box_processes", side_effect=[[], [], []]+[[4]]*6), \
                patch("src.box_startup.signed_box", return_value="verified"), \
                patch("src.box_startup.launch") as launch, patch("src.box_startup.time.sleep"):
            launch.return_value.pid = 4
            launch.return_value.poll.return_value = None
            self.assertEqual(ensure_box(lambda: False), 4)
            launch.assert_called_once_with("verified")

    def test_unverified_or_cancelled_never_launch(self):
        with patch("src.box_startup.box_processes", return_value=[]), \
                patch("src.box_startup.signed_box") as verify, patch("src.box_startup.launch") as launch:
            with self.assertRaises(StartupDependencyError):
                ensure_box(lambda: True)
            verify.side_effect = StartupDependencyError("signature")
            with self.assertRaises(StartupDependencyError):
                ensure_box(lambda: False)
            launch.assert_not_called()


class SourceSwitchTests(unittest.TestCase):
    def setUp(self):
        self.worker = Mock()
        self.worker.poll.return_value = None
        self.app = NS(process=self.worker, active_source="hearthmagician",
                      recommendation_source=Mock(), status=Mock(), _send_control=Mock(),
                      _save=Mock(return_value=True), _start_worker=Mock(), _append=Mock(),
                      events=Mock(), _set_buttons=Mock(), launch_generation=3,
                      updates=NS(armed=False), launch_pending=False, closing=False,
                      stop_for_schedule=False, automation_requested=True, bound_client=Mock())
        self.app.recommendation_source.get.return_value="本地 AI"

    def queue(self):
        request_switch(self.app,"盒子通讯直读")
        request_switch(self.app,"盒子通讯直读")
        self.app._send_control.assert_called_once_with("stop_after_game")
        self.app._save.assert_not_called()
        self.app._start_worker.assert_not_called()

    def test_completion_restarts_same_client_after_preflight(self):
        self.queue()
        self.app.process=None
        with patch("src.source_switch.threading.Thread") as thread, patch("src.source_switch.prepare_source"):
            after_exit(self.app,self.worker,0)
            thread.call_args.kwargs["target"]()
        result=self.app.events.put.call_args.args[0][1]
        finish_change(self.app,result)
        finish_change(self.app,result)
        self.assertEqual(self.app.start_source,"component")
        self.app._save.assert_called_once_with(remote=True)
        self.app._start_worker.assert_called_once_with(self.app.bound_client)

    def test_failed_preparation_keeps_local_ai(self):
        self.queue()
        self.app.process=None
        self.app.launch_pending=True
        finish_change(self.app,(3,True,"盒子通讯直读","本地 AI","error 740"))
        self.app._save.assert_not_called()
        self.assertEqual(self.app.start_source,"hearthmagician")
        self.app._start_worker.assert_called_once_with(self.app.bound_client)

    def test_stopped_or_updated_never_restarts(self):
        for reason in ("stop","update","exit"):
            with self.subTest(reason):
                self.setUp()
                self.queue()
                self.app.automation_requested=reason!="stop"
                self.app.updates.armed=reason=="update"
                after_exit(self.app,self.worker,int(reason=="exit"))
                self.assertIsNone(self.app._source_change)
                self.assertFalse(self.app.launch_pending)

    def test_idle_change_never_queues(self):
        self.app.process=None
        with patch("src.source_switch.threading.Thread"):
            request_switch(self.app,"盒子通讯直读")
        finish_change(self.app,(4,False,"盒子通讯直读","本地 AI",""))
        self.app._save.assert_called_once_with(remote=True)
        self.app._start_worker.assert_not_called()
