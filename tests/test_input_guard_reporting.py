import unittest
from unittest.mock import Mock, patch
from manual_controller import ManualController, EndTurnAction
from src.log_policy import LogFilter
from src.window_geometry import WindowUnavailable


class InputGuardReportingTests(unittest.TestCase):
    def test_no_input_guard_is_debug_but_persistent_failure_remains_visible(self):
        output=Mock();controller=ManualController(output_func=output)
        error=WindowUnavailable('目标尚未同步');error.input_sent=False
        controller._execute=Mock(side_effect=error)
        action=EndTurnAction()
        with patch('manual_controller.time.monotonic',side_effect=[0,6,7]):
            result=controller.execute(action,None)
            self.assertEqual(result.diagnostic,'input_guard_waiting')
            self.assertFalse(result.executed)
            self.assertFalse(LogFilter('INFO').accepts(output.call_args[0][0]))
            controller.execute(action,None)
            self.assertTrue(LogFilter('INFO').accepts(output.call_args[0][0]))
            self.assertIn('持续未就绪',output.call_args[0][0])
            controller.execute(action,None)
            self.assertFalse(LogFilter('INFO').accepts(output.call_args[0][0]))

    def test_unknown_execution_exception_is_still_reported_as_an_error(self):
        output=Mock();controller=ManualController(output_func=output)
        controller._execute=Mock(side_effect=RuntimeError('unknown failure'))
        result=controller.execute(EndTurnAction(),None)
        self.assertFalse(result.executed);self.assertTrue(result.recovery_needed)
        self.assertEqual(result.diagnostic,'')
        self.assertTrue(LogFilter('ERROR').accepts(output.call_args[0][0]))
