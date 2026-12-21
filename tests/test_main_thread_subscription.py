import unittest
from unittest.mock import Mock,patch
from src.client_ui_reader import load_main_thread_script,ClientUiUnavailable

class SubscriptionTests(unittest.TestCase):
    def test_ready_subscription_is_loaded_once_without_managed_fallbacks(self):
        script=Mock();script.list_exports_sync.return_value=['snapshot']
        session=Mock();session.create_script.return_value=script
        with patch('src.main_thread_bridge.main_thread_id',return_value=77):
            self.assertIs(load_main_thread_script(session,'// body',44),script)
        session.create_script.assert_called_once()
        self.assertIn('const targetMainThread = 77;',session.create_script.call_args.args[0])
        script.exports_sync.snapshot.assert_not_called();script.unload.assert_not_called()

    def test_failed_initialization_unloads_once_without_another_hook_or_rpc(self):
        script=Mock();script.list_exports_sync.return_value=[]
        session=Mock();session.create_script.return_value=script
        with patch('src.main_thread_bridge.main_thread_id',return_value=77):
            with self.assertRaises(ClientUiUnavailable):load_main_thread_script(session,'// body',44)
        session.create_script.assert_called_once();script.unload.assert_called_once()
        script.exports_sync.snapshot.assert_not_called()

    def test_unknown_main_thread_never_loads_a_script(self):
        session=Mock()
        with patch('src.main_thread_bridge.main_thread_id',side_effect=RuntimeError('no Unity window')):
            with self.assertRaisesRegex(RuntimeError,'no Unity window'):load_main_thread_script(session,'// body',44)
        session.create_script.assert_not_called()
