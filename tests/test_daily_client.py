from datetime import date, datetime
from pathlib import Path
import os
import sys
import unittest
import psutil
from unittest.mock import Mock, patch

from src.client_binding import (BoundClient, bind_pid, canonical_path,
                                clients_for_executable)
from src.daily_schedule import DailyWindow
from src.deck_catalog import Deck, first_named_deck, parse_decks_log
from src.deck_selection import expected_pages, identify_page, tile_centers


class DailyClientTests(unittest.TestCase):
    def test_schedule_crosses_midnight_and_uses_start_date(self):
        window = DailyWindow("22:30", "06:15")
        self.assertIsNone(window.active_key(datetime(2026, 12, 5, 22, 29)))
        self.assertEqual(window.active_key(datetime(2026, 12, 5, 22, 30)),
                         date(2026, 12, 5))
        self.assertEqual(window.active_key(datetime(2026, 12, 6, 6, 14)),
                         date(2026, 12, 5))
        self.assertIsNone(window.active_key(datetime(2026, 12, 6, 6, 15)))

    def test_schedule_same_day_and_invalid_clock(self):
        window = DailyWindow("00:00", "08:00")
        self.assertEqual(window.active_key(datetime(2026, 12, 5, 0, 0)),
                         date(2026, 12, 5))
        self.assertIsNone(window.active_key(datetime(2026, 12, 5, 8, 0)))
        with self.assertRaises(ValueError):
            DailyWindow("24:00", "08:00")
        self.assertIsNotNone(DailyWindow("08:00", "08:00").active_key(
            datetime(2026, 12, 5, 12, 0)))

    def test_duplicate_deck_name_selects_first_log_entry(self):
        log = "\n".join((
            "I 12:00:00.000 ### 海盗战", "I 12:00:00.001 # Deck ID: 11",
            "I 12:00:00.002 ### 海盗战", "I 12:00:00.003 # Deck ID: 22",
            "I 12:00:00.004 ### 海盗战", "I 12:00:00.005 # Deck ID: 11",
        ))
        decks = parse_decks_log(log)
        self.assertEqual(len(decks), 2)
        self.assertEqual(first_named_deck(decks, "海盗战").deck_id, "11")

    def test_deck_page_recognition_and_scaled_centers(self):
        decks = [Deck(f"Deck{n}", str(n)) for n in range(12)]
        pages = expected_pages(decks)
        self.assertEqual(identify_page([deck.name for deck in pages[0]],
                                       pages), 0)
        small = tile_centers(1302, 678)
        large = tile_centers(2604, 1356)
        for (x, y), (big_x, big_y) in zip(small, large):
            self.assertLessEqual(abs(big_x - x * 2), 1)
            self.assertLessEqual(abs(big_y - y * 2), 1)

    def test_binding_requires_exact_executable_path(self):
        actual_executable = psutil.Process(os.getpid()).exe()
        mine = bind_pid(os.getpid(), actual_executable)
        self.assertTrue(mine.is_alive())
        self.assertEqual(mine.executable, canonical_path(actual_executable))
        self.assertTrue(any(client.pid == mine.pid for client in
                            clients_for_executable(actual_executable)))
        wrong = Path(actual_executable).with_name("other.exe")
        with self.assertRaises(ValueError):
            bind_pid(os.getpid(), wrong)
        self.assertFalse(any(client.pid == mine.pid for client in
                             clients_for_executable(wrong)))

    def test_bound_client_only_terminates_same_process_identity(self):
        executable = canonical_path(r"C:\Games\Hearthstone\Hearthstone.exe")
        client = BoundClient(1001, executable, 123.0)
        process = Mock()
        process.create_time.return_value = 124.0
        process.exe.return_value = executable
        with patch("src.client_binding.psutil.Process", return_value=process):
            self.assertFalse(client.terminate())
            process.terminate.assert_not_called()
            process.create_time.return_value = 123.0
            process.exe.return_value = r"C:\Other\Hearthstone.exe"
            self.assertFalse(client.terminate())
            process.terminate.assert_not_called()
            process.exe.return_value = executable
            self.assertTrue(client.terminate())
            process.terminate.assert_called_once_with()

    def test_gui_schedule_starts_and_closes_only_bound_client(self):
        import desktop_app

        app = desktop_app.DesktopApp()
        app.root.withdraw()
        try:
            app.applied_schedule_enabled = True
            app.applied_daily_start = "00:00"
            app.applied_daily_end = "08:00"
            starts = []
            app._start = lambda **kwargs: starts.append(kwargs)
            with patch("desktop_app.datetime") as clock:
                clock.now.return_value = datetime(2026, 12, 5, 0, 0)
                app._tick_schedule()
                self.assertEqual(starts, [{"scheduled": True,
                                           "schedule_key": date(2026, 12, 5)}])
                client = Mock(pid=1001)
                client.terminate.return_value = True
                app.bound_client = client
                app.schedule_running_key = date(2026, 12, 5)
                clock.now.return_value = datetime(2026, 12, 5, 8, 0)
                app._tick_schedule()
                client.terminate.assert_called_once_with()
                self.assertIsNone(app.bound_client)
        finally:
            app.root.destroy()


if __name__ == "__main__":
    unittest.main()
