from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from src.scheduled_client import launch_game,wait_for_client_ready


class ScheduledClientTests(unittest.TestCase):
    def test_recovery_uses_guarded_authenticated_launcher_without_direct_start(self):
        with TemporaryDirectory() as directory:
            game=Path(directory)/'Hearthstone.exe';launcher=Path(directory)/'Battle.net.exe';game.touch();launcher.touch()
            with patch('src.scheduled_client.authenticated_background_launch',return_value='guard') as guarded,patch('src.scheduled_client.subprocess.Popen') as popen:
                self.assertEqual(launch_game(game,launcher,require_existing_launcher=True,recovery_launch_args=['-launch','-uid','hs_beta']),'guard')
                guarded.assert_called_once_with(game.resolve(),launcher.resolve(),['-launch','-uid','hs_beta']);popen.assert_not_called()
    def test_missing_recovery_arguments_never_falls_back_to_foreground_launcher(self):
        with TemporaryDirectory() as directory:
            game=Path(directory)/'Hearthstone.exe';game.touch()
            with patch('src.scheduled_client._invoke_existing_launcher') as invoke:
                with self.assertRaises(RuntimeError):launch_game(game,require_existing_launcher=True,recovery_launch_args=[])
                invoke.assert_not_called()
    def test_startup_waits_for_scene_after_transient_input_timeouts(self):
        from types import SimpleNamespace as NS
        from unittest.mock import Mock
        client=NS(is_alive=lambda:True);reader=Mock();reader.execute.side_effect=[RuntimeError('ui_main_thread_timeout'),{'scene':'LOGIN'},{'scene':'TOURNAMENT'}]
        with patch('src.scheduled_client.time.sleep'):
            self.assertTrue(wait_for_client_ready(client,reader))
        self.assertEqual(reader.execute.call_count,3)
    def test_recovery_does_not_open_another_launcher_login_window(self):
        with TemporaryDirectory() as directory:
            game=Path(directory)/'Hearthstone.exe';launcher=Path(directory)/'Battle.net.exe'
            game.touch();launcher.touch()
            with patch('src.scheduled_client._launcher_windows',return_value=[]),patch('src.scheduled_client.subprocess.Popen') as popen:
                with self.assertRaises(RuntimeError):launch_game(game,launcher,require_existing_launcher=True)
                popen.assert_not_called()

    def test_existing_launcher_is_reused_without_new_process(self):
        with TemporaryDirectory() as directory:
            game = Path(directory) / "Hearthstone.exe"
            launcher = Path(directory) / "Battle.net.exe"
            game.touch()
            launcher.touch()
            with (patch("src.scheduled_client._launcher_windows",
                        return_value=[123]) as windows,
                  patch("src.scheduled_client._invoke_existing_launcher") as invoke,
                  patch("src.scheduled_client.subprocess.Popen") as popen):
                launch_game(game, launcher, "battlenet")
                windows.assert_called_once_with(launcher.resolve())
                invoke.assert_called_once_with(123)
                popen.assert_not_called()

    def test_ambiguous_launcher_does_not_start_game(self):
        with TemporaryDirectory() as directory:
            game = Path(directory) / "Hearthstone.exe"
            launcher = Path(directory) / "Battle.net.exe"
            game.touch()
            launcher.touch()
            with (patch("src.scheduled_client._launcher_windows",
                        return_value=[123, 456]),
                  patch("src.scheduled_client._invoke_existing_launcher") as invoke,
                  patch("src.scheduled_client.subprocess.Popen") as popen):
                with self.assertRaises(RuntimeError):
                    launch_game(game, launcher, "battlenet")
                invoke.assert_not_called()
                popen.assert_not_called()

    def test_direct_mode_is_rejected_for_authenticated_client(self):
        with TemporaryDirectory() as directory:
            game = Path(directory) / "Hearthstone.exe"
            game.touch()
            with patch("src.scheduled_client.subprocess.Popen") as popen:
                with self.assertRaises(RuntimeError):
                    launch_game(game, mode="direct")
                popen.assert_not_called()


if __name__ == "__main__":
    unittest.main()
