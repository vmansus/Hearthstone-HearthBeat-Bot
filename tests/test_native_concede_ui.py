import unittest
from unittest.mock import Mock
from src.concede_ui import NativeConcedeUi

class NativeConcedeTests(unittest.TestCase):
 def test_open_then_requested_needs_no_coordinates_or_ocr(self):
  step=Mock(side_effect=[dict(menu_opened=True),dict(requested=True)])
  ui=NativeConcedeUi(step,sleep=lambda _:None);click,cancel=Mock(),Mock()
  self.assertTrue(ui.submit(1,click,cancel));click.assert_not_called();cancel.assert_not_called()
 def test_only_owned_warning_is_followed_after_button_submission(self):
  step=Mock(side_effect=[dict(button_submitted=True),dict(confirmation_submitted=True)])
  self.assertTrue(NativeConcedeUi(step,sleep=lambda _:None).submit(1,None,None))
 def test_existing_only_never_requests_menu_open(self):
  step=Mock(return_value=dict(reason='unrelated_dialog'))
  self.assertFalse(NativeConcedeUi(step).submit(1,None,None,allow_open=False));step.assert_called_once_with('existing_only')
 def test_failure_is_bounded_and_not_counted_as_success(self):
  step=Mock(return_value={});ui=NativeConcedeUi(step,sleep=lambda _:None)
  self.assertFalse(ui.submit(1,None,None));self.assertEqual(step.call_count,4)
 def test_ended_match_is_not_marked_as_new_concession(self):
  step=Mock(return_value=dict(game_over=True));self.assertFalse(NativeConcedeUi(step).submit(1,None,None));step.assert_called_once()
 def test_target_selection_is_cancelled_once_before_menu_retry(self):
  step=Mock(side_effect=[dict(reason='cancel_selection_required'),dict(menu_opened=True),dict(requested=True)])
  cancel=Mock();self.assertTrue(NativeConcedeUi(step,sleep=lambda _:None).submit(1,None,cancel))
  cancel.assert_called_once()
 def test_production_isolated_path_does_not_require_ocr(self):
  import click
  from unittest.mock import patch
  from types import SimpleNamespace as NS
  step=Mock(return_value=dict(requested=True))
  with patch.object(click,'message_input',NS(is_isolated=True)),patch.object(click,'get_HS_hwnd',return_value=1),patch.object(click.concede_battle,'_ui',None,create=True),patch('src.client_session_tools.bound_concede_step',step):
   self.assertTrue(click.concede_battle(backend=None))
  step.assert_called_once_with('submit')
