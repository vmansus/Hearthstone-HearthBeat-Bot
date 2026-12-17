import unittest
from unittest.mock import Mock
from src.client_ui_reader import load_main_thread_script,ClientUiUnavailable

class SubscriptionTests(unittest.TestCase):
    def make_script(self,exports):
        script=Mock();script.list_exports_sync.return_value=exports;return script

    def test_failed_initial_hook_uses_fallback_before_any_rpc(self):
        failed=self.make_script([]);ready=self.make_script(['snapshot'])
        session=Mock();session.create_script.side_effect=[failed,ready]
        self.assertIs(load_main_thread_script(session,"utf('SceneMgr')"),ready)
        failed.unload.assert_called_once()
        self.assertEqual(session.create_script.call_args.args[0],"utf('OverlayUI')")
        failed.exports_sync.snapshot.assert_not_called();ready.exports_sync.snapshot.assert_not_called()

    def test_ready_hook_never_replaced(self):
        ready=self.make_script(['snapshot']);session=Mock();session.create_script.return_value=ready
        self.assertIs(load_main_thread_script(session,"utf('SceneMgr')"),ready)
        session.create_script.assert_called_once();ready.unload.assert_not_called()

    def test_both_failures_are_reported_without_sending_input(self):
        scripts=[self.make_script([]),self.make_script([])]
        session=Mock();session.create_script.side_effect=scripts
        with self.assertRaises(ClientUiUnavailable):load_main_thread_script(session,"utf('SceneMgr')")
        for script in scripts:
            script.unload.assert_called_once();script.exports_sync.snapshot.assert_not_called()

    def test_non_scene_hook_failure_is_not_retried(self):
        script=self.make_script([]);session=Mock();session.create_script.return_value=script
        with self.assertRaises(ClientUiUnavailable):load_main_thread_script(session,"utf('OverlayUI')")
        session.create_script.assert_called_once()
