import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock

from src.box_recommendations import BoxWatch
from src.game_state.displayed_match import (
    DisplayedMatchReader, MatchSnapshot, MatchSnapshotUnavailable,
)


def log_line(channel, payload):
    return f"D 12:34:56.0000000 {channel}() - {payload}\n"


def game_power(payload):
    return log_line("GameState.DebugPrintPower", payload)


def rendered(payload):
    return log_line("PowerTaskList.DebugPrintPower", payload)


def player_name(player, name):
    return log_line("GameState.DebugPrintGame", f"PlayerID={player}, PlayerName={name}")


def tag(entity, name, value):
    return f"    TAG_CHANGE Entity={entity} tag={name} value={value} "


class DisplayedMatchTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.log = self.root / "Hearthstone_2026_12_04_12_34_56" / "Power.log"
        self.log.parent.mkdir()
        self.reader = DisplayedMatchReader(self.root)

    def append(self, *lines):
        with self.log.open("a", encoding="utf-8") as stream:
            stream.writelines(lines)

    def opening(self, opponent="UNKNOWN HUMAN PLAYER"):
        self.append(
            game_power("CREATE_GAME"),
            game_power("    GameEntity EntityID=1"),
            game_power("    Player EntityID=2 PlayerID=1"),
            game_power("    Player EntityID=3 PlayerID=2"),
            player_name(1, "Local#1234"),
            player_name(2, opponent),
            rendered("    CREATE_GAME"),
            rendered(tag("GameEntity", "STEP", "BEGIN_MULLIGAN")),
            rendered(tag("2", "CURRENT_PLAYER", "1")),
            rendered(tag("Local#1234", "MULLIGAN_STATE", "INPUT")),
        )

    def test_tracks_displayed_phase_and_turn(self):
        self.opening()
        opening = self.reader.snapshot()
        self.assertEqual((opening.phase, opening.turn), ("mulligan", 0))

        self.append(game_power(tag("GameEntity", "STEP", "MAIN_ACTION")))
        self.assertEqual(self.reader.snapshot(), opening)
        self.append(rendered(tag("Local#1234", "MULLIGAN_STATE", "DONE")))
        self.assertEqual(self.reader.snapshot().phase, "waiting")

        self.append(
            rendered(tag("GameEntity", "NUM_TURNS_IN_PLAY", "1")),
            rendered(tag("GameEntity", "STEP", "MAIN_ACTION")),
        )
        first_turn = self.reader.snapshot()
        self.assertEqual((first_turn.phase, first_turn.turn), ("player_turn", 1))
        self.assertGreater(first_turn.revision, opening.revision)

        self.append(rendered(tag("Local#1234", "CURRENT_PLAYER", "0")))
        self.assertEqual(self.reader.snapshot().phase, "waiting")
        self.append(
            rendered(tag("GameEntity", "STEP", "MAIN_READY")),
            rendered(tag("Opponent#5678", "CURRENT_PLAYER", "1")),
            rendered(tag("GameEntity", "NUM_TURNS_IN_PLAY", "2")),
            rendered(tag("GameEntity", "STEP", "MAIN_ACTION")),
        )
        opponent_turn = self.reader.snapshot()
        self.assertEqual((opponent_turn.phase, opponent_turn.turn), ("opponent_turn", 2))
        self.assertEqual(opponent_turn.match_id, opening.match_id)

        self.append(rendered(tag("GameEntity", "STATE", "COMPLETE")))
        self.assertEqual(self.reader.snapshot().phase, "finished")
        self.append(game_power("CREATE_GAME"))
        with self.assertRaisesRegex(MatchSnapshotUnavailable, "displayed_match_unavailable"):
            self.reader.snapshot()

    def test_requires_player_name_when_both_are_known(self):
        self.opening(opponent="Opponent#5678")
        with self.assertRaisesRegex(MatchSnapshotUnavailable, "player_identity_unknown"):
            self.reader.snapshot()
        reader = DisplayedMatchReader(self.root, player_name="Local#1234")
        self.assertEqual(reader.snapshot().phase, "mulligan")

    def test_bound_client_identity_resolves_two_known_names(self):
        from unittest.mock import patch
        self.opening(opponent='Opponent#5678')
        with patch('src.client_session_tools.bound_game_info',return_value=dict(scene='GAMEPLAY',local_player_id=1)):
            self.assertEqual(self.reader.snapshot().phase,'mulligan')

    def test_lobby_identity_cannot_resolve_old_game(self):
        from unittest.mock import patch
        self.opening(opponent='Opponent#5678')
        with patch('src.client_session_tools.bound_game_info',return_value=dict(scene='HUB',local_player_id=1)):
            with self.assertRaisesRegex(MatchSnapshotUnavailable,'player_identity_unknown'):self.reader.snapshot()

    def test_inferred_name_is_not_carried_into_another_game(self):
        from unittest.mock import patch
        self.opening();self.reader.snapshot()
        self.opening(opponent='Opponent#5678')
        with patch('src.client_session_tools.bound_game_info',return_value=None):
            with self.assertRaisesRegex(MatchSnapshotUnavailable,'player_identity_unknown'):self.reader.snapshot()

    def test_collector_can_use_bound_worker_identity_without_game_attachment(self):
        self.opening(opponent='Opponent#5678')
        reader=DisplayedMatchReader(self.root,local_player_provider=lambda:dict(scene='GAMEPLAY',local_player_id=1))
        self.assertEqual(reader.snapshot().phase,'mulligan')

    def test_partial_line_cannot_publish_previous_state(self):
        self.opening()
        old = self.reader.snapshot()
        self.append(rendered(tag("Local#1234", "MULLIGAN_STATE", "DONE")).rstrip("\n"))
        with self.assertRaisesRegex(MatchSnapshotUnavailable, "power_log_update_pending"):
            self.reader.snapshot()
        self.append("\n")
        new = self.reader.snapshot()
        self.assertEqual(new.phase, "waiting")
        self.assertGreater(new.revision, old.revision)

    def test_new_session_does_not_fall_back_to_old_log(self):
        self.opening()
        old = self.reader.snapshot()
        self.log = self.root / "Hearthstone_2026_12_04_12_35_00" / "Power.log"
        self.log.parent.mkdir()
        with self.assertRaisesRegex(MatchSnapshotUnavailable, "power_log_missing"):
            self.reader.snapshot()
        self.opening()
        self.assertNotEqual(self.reader.snapshot().session_id, old.session_id)


class BoxWatchTests(unittest.TestCase):
    def setUp(self):
        self.player_turn = MatchSnapshot("session", "match", 1, 85, "player_turn")
        self.end_turn = {"status": "recommendation", "action": "end_turn",
                         "recommendation": "结束回合", "frame_hash": "hash"}

    def test_tags_recommendation_with_checked_snapshot(self):
        read = Mock(return_value=self.end_turn)
        result = BoxWatch(lambda: self.player_turn).poll(read)
        read.assert_called_once_with(self.player_turn)
        self.assertEqual(result["snapshot"]["revision"], 85)
        self.assertEqual(result["snapshot"]["origin"], "hearthstone_power_log")

    def test_opponent_turn_skips_capture(self):
        read = Mock()
        opponent_turn = replace(self.player_turn, turn=2, phase="opponent_turn")
        result = BoxWatch(lambda: opponent_turn).poll(read)
        read.assert_not_called()
        self.assertEqual(result["reason"], "not_player_turn")

    def test_discards_recommendation_if_position_changes_during_ocr(self):
        next_snapshot = replace(self.player_turn, revision=88)
        snapshots = iter((self.player_turn, next_snapshot))
        result = BoxWatch(lambda: next(snapshots)).poll(lambda _: self.end_turn)
        self.assertEqual(result["reason"], "position_changed_during_capture")
        self.assertEqual(result["snapshot"]["revision"], 88)

    def test_same_panel_is_not_relabelled_after_state_changes(self):
        next_snapshot = replace(self.player_turn, turn=3, revision=92)
        snapshots = iter((self.player_turn, self.player_turn,
                          next_snapshot, next_snapshot, next_snapshot, next_snapshot))
        watch = BoxWatch(lambda: next(snapshots))
        self.assertEqual(watch.poll(lambda _: self.end_turn)["status"], "recommendation")
        self.assertEqual(watch.poll(lambda _: self.end_turn)["reason"], "recommendation_panel_unchanged")
        fresh = {**self.end_turn, "frame_hash": "new-panel"}
        self.assertEqual(watch.poll(lambda _: fresh)["status"], "recommendation")

    def test_wrong_phase_rejects_old_mulligan(self):
        mulligan = {**self.end_turn, "action": "mulligan"}
        result = BoxWatch(lambda: self.player_turn).poll(lambda _: mulligan)
        self.assertEqual(result["reason"], "recommendation_phase_mismatch")
