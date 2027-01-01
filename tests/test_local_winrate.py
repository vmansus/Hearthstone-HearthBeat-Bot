import unittest
from types import SimpleNamespace as NS
from unittest.mock import Mock, patch

from src.auto_concede import AutoConcede
from src.match_options import MatchOptions
from src.native_decision import NativePolicy


class LocalRateTests(unittest.TestCase):
    def setUp(self):
        import FSM_action as fsm

        self.fsm = fsm
        self.flow = AutoConcede()
        self.options = Mock(
            return_value=MatchOptions(
                auto_concede_enabled=True, auto_concede_threshold=8
            )
        )
        self.state = NS(
            game_generation=fsm.log_state.game_generation,
            timeline_generation=0,
            is_end=False,
            is_my_turn=False,
            game_num_turns_in_play=6,
        )
        self.enterContext(
            patch.multiple(
                fsm,
                _auto_concede=self.flow,
                _current_match_options=self.options,
                _local_rate_sample=None,
                winrate_monitor=None,
                winrate_future=None,
                concede_attempted_at=None,
                start_emote_sent=True,
                telegram_enabled=False,
                _concede_receipts=Mock(poll=lambda: NS(match_key="m", complete=False)),
            )
        )

    def sample(self, key, value):
        return self.fsm._on_local_rate(self.state, (key, value))

    def test_cached_once_and_opponent_can_trigger_existing_concession(self):
        self.assertFalse(self.sample("a", 8))
        self.assertFalse(self.sample("a", 8))
        self.assertTrue(self.sample("b", 3.31))
        with (
            patch.object(self.fsm.click, "message_input", Mock()),
            patch.object(
                self.fsm.click, "run_hearthstone_action", return_value=True
            ) as submit,
        ):
            self.fsm._tick_match_features(self.state)
            self.fsm._tick_match_features(self.state)
            submit.assert_called_once()
            self.assertTrue(self.flow.submitted)

    def test_disable_threshold_rewind_and_stale(self):
        self.options.return_value = MatchOptions()
        self.assertFalse(self.sample("a", 0))
        self.assertFalse(self.sample("b", 0))
        self.options.return_value = MatchOptions(
            auto_concede_enabled=True, auto_concede_threshold=8
        )
        self.assertFalse(self.sample("c", 0))
        self.state.timeline_generation += 1
        self.assertFalse(self.sample("d", 0))
        self.options.return_value = MatchOptions(
            auto_concede_enabled=True, auto_concede_threshold=5
        )
        self.assertFalse(self.sample("e", 0))
        self.state.game_generation -= 1
        self.assertFalse(self.sample("f", 0))

    def test_invalid_and_unrounded(self):
        for index, value in enumerate([0, 8.01, 0, None, 0, float("nan"), 0, -1, 0]):
            self.assertFalse(self.sample(index, value))

    def test_engine_rate_opt_in_and_filter(self):
        policy = NativePolicy.__new__(NativePolicy)
        policy.pending = None
        policy.engine = Mock()
        policy.engine.request.return_value = {"diagnostics": {"winRate": 0.0}}
        req = {"matchId": "m", "optionId": "1"}
        policy.request(req)
        self.assertNotIn("includeRate", policy.engine.request.call_args.args[0])
        self.assertIsNone(policy.estimate)
        policy.rate_enabled = lambda: True
        policy.request(req)
        self.assertTrue(policy.engine.request.call_args.args[0]["includeRate"])
        self.assertEqual(policy.estimate[1], 0)
        policy.request(req)
        self.assertEqual(policy.engine.request.call_count, 2)
        policy.engine.request.return_value = {
            "observed": True,
            "winRate": 2,
            "gaps": ["missing"],
        }
        policy.request(dict(req, observe=True))
        self.assertIsNone(policy.estimate[1])
        policy.request(dict(req, mulligan=True))
        self.assertIsNone(policy.estimate)
